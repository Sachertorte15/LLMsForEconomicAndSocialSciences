import os
import re
import glob
import json
import csv
from collections import defaultdict
from sklearn.metrics import accuracy_score, precision_score, recall_score, f1_score

# --- Configuration ---
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_PATH = os.path.join(BASE_DIR, "data", "items.jsonl")
EXP_RESULTS_ROOT = os.path.join(BASE_DIR, "results", "experiment_results")
ANALYSIS_ROOT = os.path.join(BASE_DIR, "results", "analysis")

POS_LABELS = {"yes", "ja", "oui"}
NEG_LABELS = {"no", "nein", "non"}
VALID_LABELS = POS_LABELS | NEG_LABELS


def load_items_metadata(jsonl_path: str) -> dict:
    """Reads items.jsonl and maps each item ID to its 'blind_detected' flag and 'swap_type'."""
    lookup = {}
    if not os.path.exists(jsonl_path):
        print(f"Warning: {jsonl_path} not found. Falling back to fields inside result JSONs.")
        return lookup

    with open(jsonl_path, "r", encoding="utf-8") as f:
        for line in f:
            if not line.strip():
                continue
            item = json.loads(line)
            item_id = item.get("id")
            if not item_id:
                continue

            blind_val = item.get("blind_detected")
            if blind_val is None:
                blind_val = item.get("Blind_Detected", "")

            swap_val = item.get("swap_type")
            if swap_val is None:
                swap_val = item.get("Swap_Type", "")

            lookup[item_id] = {
                "blind_detected": str(blind_val).strip().lower() in {"yes", "true", "1"},
                "swap_type": str(swap_val).strip() if swap_val else "unspecified",
            }

    detected_count = sum(1 for v in lookup.values() if v["blind_detected"])
    print(f"Loaded {len(lookup)} items from items.jsonl ({detected_count} with blind_detected='yes').\n")
    return lookup


def get_item_meta(pred_entry: dict, lookup: dict) -> tuple[bool, str]:
    """Returns (is_blind_detected, swap_type) using items.jsonl first, then prediction entry."""
    item_id = pred_entry.get("id")
    if item_id in lookup:
        return lookup[item_id]["blind_detected"], lookup[item_id]["swap_type"]

    blind_val = pred_entry.get("blind_detected", pred_entry.get("Blind_Detected", ""))
    is_blind = str(blind_val).strip().lower() in {"yes", "true", "1"}

    swap_val = pred_entry.get("swap_type", pred_entry.get("Swap_Type", ""))
    swap_type = str(swap_val).strip() if swap_val else "unspecified"

    return is_blind, swap_type


def resolve_pred_label(pred_entry: dict, prompt_lang: str) -> tuple[str, bool]:
    """
    Returns (normalized_pred_label, was_recovered).
    Recovers single-token truncated CoT outputs after </scratchpad>:
      - French ('fr'): 'O' -> 'oui'
      - German ('de'): 'Ne' -> 'nein'
    """
    pr = str(pred_entry.get("pred_label", "")).strip().lower()
    if pr in VALID_LABELS:
        return pr, False

    raw = str(pred_entry.get("raw_response", ""))
    if not raw:
        return pr, False

    # Inspect strictly the text generated after </scratchpad>
    after_scratchpad = raw.split("</scratchpad>")[-1].strip() if "</scratchpad>" in raw else raw.strip()
    lang = str(prompt_lang).strip().lower()

    if lang == "fr":
        if re.search(r"\b(oui|o)\b", after_scratchpad, flags=re.IGNORECASE):
            return "oui", True
        if re.search(r"\bnon\b", after_scratchpad, flags=re.IGNORECASE):
            return "non", True
    elif lang == "de":
        if re.search(r"\bja\b", after_scratchpad, flags=re.IGNORECASE):
            return "ja", True
        if re.search(r"\b(nein|ne)\b", after_scratchpad, flags=re.IGNORECASE):
            return "nein", True
    elif lang == "en":
        if re.search(r"\byes\b", after_scratchpad, flags=re.IGNORECASE):
            return "yes", True
        if re.search(r"\bno\b", after_scratchpad, flags=re.IGNORECASE):
            return "no", True

    return pr, False


def is_positive_label(pred_entry: dict) -> bool:
    return str(pred_entry.get("true_label", "")).strip().lower() in POS_LABELS


def is_negative_label(pred_entry: dict) -> bool:
    return str(pred_entry.get("true_label", "")).strip().lower() in NEG_LABELS


def compute_metrics(preds: list) -> dict:
    """Computes standard binary classification metrics + per-class accuracies for a subset."""
    y_true, y_pred = [], []

    for p in preds:
        t = str(p.get("true_label", "")).strip().lower()
        pr = str(p.get("_resolved_pred_label", p.get("pred_label", ""))).strip().lower()
        if t in VALID_LABELS and pr in VALID_LABELS:
            y_true.append(1 if t in POS_LABELS else 0)
            y_pred.append(1 if pr in POS_LABELS else 0)

    if not y_true:
        return {
            "Valid_Pairs": 0,
            "Accuracy": None,
            "Precision": None,
            "Recall": None,
            "F1_Score": None,
            "Pos_Pairs_Total": 0,
            "Pos_Accuracy": None,
            "Neg_Pairs_Total": 0,
            "Neg_Accuracy": None,
        }

    pos_indices = [i for i, t in enumerate(y_true) if t == 1]
    pos_correct = sum(1 for i in pos_indices if y_pred[i] == 1)
    pos_acc = round(pos_correct / len(pos_indices), 4) if pos_indices else None

    neg_indices = [i for i, t in enumerate(y_true) if t == 0]
    neg_correct = sum(1 for i in neg_indices if y_pred[i] == 0)
    neg_acc = round(neg_correct / len(neg_indices), 4) if neg_indices else None

    # Note: For negative-only subsets (all y_true == 0), Precision/Recall/F1 for class 1 are 0.0,
    # while Accuracy equals Specificity (true negative rate).
    return {
        "Valid_Pairs": len(y_true),
        "Accuracy": round(accuracy_score(y_true, y_pred), 4),
        "Precision": round(precision_score(y_true, y_pred, zero_division=0), 4),
        "Recall": round(recall_score(y_true, y_pred, zero_division=0), 4),
        "F1_Score": round(f1_score(y_true, y_pred, zero_division=0), 4),
        "Pos_Pairs_Total": len(pos_indices),
        "Pos_Accuracy": pos_acc,
        "Neg_Pairs_Total": len(neg_indices),
        "Neg_Accuracy": neg_acc,
    }


def analyze_folder(input_dir: str, output_dir: str, items_lookup: dict):
    """Analyzes all experiment JSON files in a single model directory and writes outputs."""
    json_files = sorted(glob.glob(os.path.join(input_dir, "*.json")))
    if not json_files:
        return

    os.makedirs(output_dir, exist_ok=True)
    rel_folder = os.path.relpath(input_dir, EXP_RESULTS_ROOT)
    print(f"=== Analyzing folder: {rel_folder} ({len(json_files)} files) ===")

    summaries = []
    csv_rows = []

    for filepath in json_files:
        filename = os.path.basename(filepath)
        with open(filepath, "r", encoding="utf-8") as f:
            data = json.load(f)

        if not isinstance(data, dict) or "predictions" not in data:
            continue

        preds = data.get("predictions", [])
        if not preds:
            continue

        prompt_lang = data.get("prompt_lang", "unknown")

        # Resolve truncated DE ('Ne' -> 'nein') and FR ('O' -> 'oui') CoT labels
        recovered_count = 0
        for p in preds:
            resolved_lbl, was_recovered = resolve_pred_label(p, prompt_lang)
            p["_resolved_pred_label"] = resolved_lbl
            if was_recovered:
                recovered_count += 1

        base_info = {
            "Quantization_Folder": os.path.basename(os.path.dirname(input_dir)),
            "Model_Folder": os.path.basename(input_dir),
            "File": filename,
            "Model": data.get("model_tag", data.get("model_id", "unknown")),
            "Strategy": data.get("strategy", "unknown"),
            "Prompt_Lang": prompt_lang,
            "Dataset_Lang": data.get("dataset_lang", "unknown"),
            "Label_Mode": data.get("label_mode", "Yes/No"),
            "Recovered_Truncated_Labels": recovered_count,
        }

        # Partition predictions according to the 4 requested setups
        preds_all = preds
        preds_only_blind = []
        preds_without_blind = []
        preds_pos = []
        preds_neg = []
        preds_neg_by_swap = defaultdict(list)

        for p in preds:
            is_blind, swap_type = get_item_meta(p, items_lookup)

            # Setup 2: blind_detected vs. without
            if is_blind:
                preds_only_blind.append(p)
            else:
                preds_without_blind.append(p)

            # Setup 3: Positive vs. Negative label
            if is_positive_label(p):
                preds_pos.append(p)
            elif is_negative_label(p):
                preds_neg.append(p)
                # Setup 4: Per swap strategy (only negative labels)
                preds_neg_by_swap[swap_type].append(p)

        setups = {
            # 1. Complete dataset
            "1_complete_dataset": compute_metrics(preds_all),
            # 2. blind_detected vs. without
            "2_only_blind_detected": compute_metrics(preds_only_blind),
            "2_without_blind_detected": compute_metrics(preds_without_blind),
            # 3. Positive vs. Negative label
            "3_positive_labels_only": compute_metrics(preds_pos),
            "3_negative_labels_only": compute_metrics(preds_neg),
        }

        # 4. Per swap strategy (only negative labels)
        for swap_type in sorted(preds_neg_by_swap.keys()):
            key = f"4_neg_swap_{swap_type}"
            setups[key] = compute_metrics(preds_neg_by_swap[swap_type])

        for setup_name, metrics in setups.items():
            csv_rows.append({
                **base_info,
                "Setup": setup_name,
                **metrics,
            })

        summaries.append({
            **base_info,
            "results": setups,
        })

        m_all = setups["1_complete_dataset"]
        m_blind = setups["2_only_blind_detected"]
        m_noblind = setups["2_without_blind_detected"]
        m_pos = setups["3_positive_labels_only"]
        m_neg = setups["3_negative_labels_only"]
        rec_info = f" | Recovered={recovered_count}" if recovered_count > 0 else ""
        print(
            f"  {filename} [{base_info['Strategy']} | {base_info['Prompt_Lang']}->{base_info['Dataset_Lang']}{rec_info}]:\n"
            f"    1. All ({m_all['Valid_Pairs']}): Acc={m_all['Accuracy']} | F1={m_all['F1_Score']}\n"
            f"    2. Blind ({m_blind['Valid_Pairs']}): Acc={m_blind['Accuracy']} | No-Blind ({m_noblind['Valid_Pairs']}): Acc={m_noblind['Accuracy']}\n"
            f"    3. Pos ({m_pos['Valid_Pairs']}): Acc={m_pos['Accuracy']} | Neg ({m_neg['Valid_Pairs']}): Acc={m_neg['Accuracy']}"
        )

    if summaries:
        summary_json_path = os.path.join(output_dir, "analysis_summary.json")
        with open(summary_json_path, "w", encoding="utf-8") as f:
            json.dump(summaries, f, indent=4, ensure_ascii=False)

    if csv_rows:
        csv_path = os.path.join(output_dir, "analysis_metrics.csv")
        with open(csv_path, "w", newline="", encoding="utf-8-sig") as f:
            writer = csv.DictWriter(f, fieldnames=list(csv_rows[0].keys()), delimiter=";")
            writer.writeheader()
            writer.writerows(csv_rows)

    print(f"  -> Saved results to: {output_dir}\n")


def run_all_analyses():
    if not os.path.exists(EXP_RESULTS_ROOT):
        raise FileNotFoundError(f"Experiment results directory not found: {EXP_RESULTS_ROOT}")

    items_lookup = load_items_metadata(DATA_PATH)

    # Walk through results/experiment_results/<quantization>/<model>
    processed_any = False
    for quant_dir in sorted(os.listdir(EXP_RESULTS_ROOT)):
        quant_path = os.path.join(EXP_RESULTS_ROOT, quant_dir)
        if not os.path.isdir(quant_path):
            continue

        for model_dir in sorted(os.listdir(quant_path)):
            model_input_path = os.path.join(quant_path, model_dir)
            if not os.path.isdir(model_input_path):
                continue

            model_output_path = os.path.join(ANALYSIS_ROOT, quant_dir, model_dir)
            analyze_folder(model_input_path, model_output_path, items_lookup)
            processed_any = True

    if not processed_any:
        print(f"No model subfolders with JSON files found under {EXP_RESULTS_ROOT}.")
    else:
        print("All analyses completed successfully!")


if __name__ == "__main__":
    run_all_analyses()
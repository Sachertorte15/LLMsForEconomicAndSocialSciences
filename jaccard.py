import os
import re
import json
import csv
from statistics import mean, median, stdev

# --- Configuration ---
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_PATH = os.path.join(BASE_DIR, "data", "items.jsonl")
OUTPUT_DIR = os.path.join(BASE_DIR, "results", "analysis")
OUTPUT_ITEM_CSV = os.path.join(OUTPUT_DIR, "jaccard_similarities_per_item.csv")
OUTPUT_SUMMARY_JSON = os.path.join(OUTPUT_DIR, "jaccard_similarities_summary.json")

LANGUAGES = ["en", "de", "fr"]
TOKEN_PATTERN = re.compile(r"\w+", flags=re.UNICODE)


def tokenize_words(text: str) -> set[str]:
    """Tokenizes a sentence into a set of lowercased word tokens (excluding punctuation)."""
    if not text:
        return set()
    return set(TOKEN_PATTERN.findall(text.lower()))


def jaccard_similarity(sent_a: str, sent_b: str) -> float:
    """Computes word-set Jaccard similarity J(A, B) = |A ∩ B| / |A ∪ B|."""
    set_a = tokenize_words(sent_a)
    set_b = tokenize_words(sent_b)
    union = set_a | set_b
    if not union:
        return 0.0
    return len(set_a & set_b) / len(union)


def summarize_values(values: list[float]) -> dict:
    if not values:
        return {"count": 0, "mean": None, "median": None, "std": None, "min": None, "max": None}
    return {
        "count": len(values),
        "mean": round(mean(values), 4),
        "median": round(median(values), 4),
        "std": round(stdev(values), 4) if len(values) > 1 else 0.0,
        "min": round(min(values), 4),
        "max": round(max(values), 4),
    }


def compute_jaccard_similarities():
    if not os.path.exists(DATA_PATH):
        raise FileNotFoundError(f"items.jsonl not found at: {DATA_PATH}")

    os.makedirs(OUTPUT_DIR, exist_ok=True)

    item_rows = []
    agg = {
        lang: {"pos_orig_para": [], "neg_swap_para": []}
        for lang in LANGUAGES
    }

    with open(DATA_PATH, "r", encoding="utf-8") as f:
        for line in f:
            if not line.strip():
                continue
            item = json.loads(line)
            row = {
                "id": item.get("id", ""),
                "swap_type": item.get("swap_type", ""),
                "blind_detected": item.get("blind_detected", ""),
            }

            for lang in LANGUAGES:
                orig = item.get(lang, "")
                swap = item.get(f"{lang}_swapped", "")
                para = item.get(f"{lang}_para", "")

                sim_pos = jaccard_similarity(orig, para)
                sim_neg = jaccard_similarity(swap, para)

                row[f"{lang}_sim_pos_orig_para"] = round(sim_pos, 4)
                row[f"{lang}_sim_neg_swap_para"] = round(sim_neg, 4)

                agg[lang]["pos_orig_para"].append(sim_pos)
                agg[lang]["neg_swap_para"].append(sim_neg)

            item_rows.append(row)

    # 1. Save per-item CSV
    if item_rows:
        with open(OUTPUT_ITEM_CSV, "w", newline="", encoding="utf-8-sig") as f:
            writer = csv.DictWriter(f, fieldnames=list(item_rows[0].keys()), delimiter=";")
            writer.writeheader()
            writer.writerows(item_rows)

    # 2. Compute and save aggregated summary
    summary = {"total_items": len(item_rows), "languages": {}}
    print(f"=== Jaccard Similarity Summary ({len(item_rows)} items from {DATA_PATH}) ===\n")

    for lang in LANGUAGES:
        summary["languages"][lang] = {
            pair_type: summarize_values(vals)
            for pair_type, vals in agg[lang].items()
        }
        s_pos = summary["languages"][lang]["pos_orig_para"]
        s_neg = summary["languages"][lang]["neg_swap_para"]
        diff = round(abs(s_pos["mean"] - s_neg["mean"]), 4)

        print(f"[{lang.upper()}]")
        print(f"  Positive (Original vs. Paraphrase): Mean={s_pos['mean']} ({s_pos['mean']*100:.1f}%) | Median={s_pos['median']} | SD={s_pos['std']}")
        print(f"  Negative (Swapped  vs. Paraphrase): Mean={s_neg['mean']} ({s_neg['mean']*100:.1f}%) | Median={s_neg['median']} | SD={s_neg['std']}")
        print(f"  Abs. Mean Difference (Δ)          : {diff}\n")

    with open(OUTPUT_SUMMARY_JSON, "w", encoding="utf-8") as f:
        json.dump(summary, f, indent=4, ensure_ascii=False)

    print(f"Saved:\n  -> {OUTPUT_ITEM_CSV}\n  -> {OUTPUT_SUMMARY_JSON}")


if __name__ == "__main__":
    compute_jaccard_similarities()
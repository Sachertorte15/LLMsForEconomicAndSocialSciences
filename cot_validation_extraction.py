import os
import re
import json
import csv
import random

# --- Konfiguration ---
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_PATH = os.path.join(BASE_DIR, "data", "items.jsonl")
NON_QUANT_DIR = os.path.join(BASE_DIR, "results", "experiment_results", "non_quantized")
OUTPUT_DIR = os.path.join(BASE_DIR, "results")

# Zuordnung: Ordnername -> Dateipräfix im jeweiligen Modell-Ordner
MODELS = {
    "gemma": "gemma-2-9b-it",
    "mistral": "Mistral-Nemo-Instruct-2407",
    "qwen": "Qwen2.5-7B-Instruct",
}

# Gewünschte Settings: ENxEN, DExDE, FRxFR
SETTINGS = [
    ("en", "en"),
    ("de", "de"),
    ("fr", "fr"),
]

SAMPLES_PER_MODEL_AND_SETTING = 50
RANDOM_SEED = 42  # Für Reproduzierbarkeit

POS_LABELS = {"yes", "ja", "oui"}
NEG_LABELS = {"no", "nein", "non"}
VALID_LABELS = POS_LABELS | NEG_LABELS


def load_items_by_id(filepath: str) -> dict:
    """Lädt data/items.jsonl, um Satz 1 und Satz 2 zur Validierung mit in die CSV aufzunehmen."""
    items_map = {}
    if not os.path.exists(filepath):
        print(f"Warnung: {filepath} nicht gefunden. CSVs werden ohne Originalsätze erstellt.")
        return items_map

    with open(filepath, "r", encoding="utf-8") as f:
        for line in f:
            if line.strip():
                obj = json.loads(line)
                items_map[obj["id"]] = obj
    return items_map


def resolve_pred_label(entry: dict, prompt_lang: str) -> str:
    """
    Normalisiert das vorhergesagte Label und stellt abgeschnittene CoT-Outputs
    nach </scratchpad> wieder her (z.B. 'O' -> 'oui' bei FR, 'Ne' -> 'nein' bei DE).
    """
    pr = str(entry.get("pred_label", "")).strip().lower()
    if pr in VALID_LABELS:
        return pr

    raw = str(entry.get("raw_response", ""))
    after_scratchpad = raw.split("</scratchpad>")[-1].strip() if "</scratchpad>" in raw else raw.strip()
    lang = str(prompt_lang).strip().lower()

    if lang == "fr":
        if re.search(r"\b(oui|o)\b", after_scratchpad, flags=re.IGNORECASE):
            return "oui"
        if re.search(r"\bnon\b", after_scratchpad, flags=re.IGNORECASE):
            return "non"
    elif lang == "de":
        if re.search(r"\bja\b", after_scratchpad, flags=re.IGNORECASE):
            return "ja"
        if re.search(r"\b(nein|ne)\b", after_scratchpad, flags=re.IGNORECASE):
            return "nein"
    elif lang == "en":
        if re.search(r"\byes\b", after_scratchpad, flags=re.IGNORECASE):
            return "yes"
        if re.search(r"\bno\b", after_scratchpad, flags=re.IGNORECASE):
            return "no"

    return pr


def reconstruct_sentences(item: dict, dataset_lang: str, true_label: str) -> tuple[str, str]:
    """Rekonstruiert Satz 1 und Satz 2 anhand des true_label."""
    if not item:
        return "", ""
    if str(true_label).strip().lower() in POS_LABELS:
        s1 = item.get(dataset_lang, "")
    else:
        s1 = item.get(f"{dataset_lang}_swapped", "")
    s2 = item.get(f"{dataset_lang}_para", "")
    return s1, s2


def extract_cot_error_samples_per_setting():
    items_by_id = load_items_by_id(DATA_PATH)
    rng = random.Random(RANDOM_SEED)
    os.makedirs(OUTPUT_DIR, exist_ok=True)

    # Äußere Schleife über die 3 Sprachsettings -> erzeugt 3 separate CSV-Dateien
    for prompt_lang, dataset_lang in SETTINGS:
        setting_name = f"{prompt_lang.upper()}x{dataset_lang.upper()}"
        setting_slug = f"{prompt_lang}_{dataset_lang}"
        output_csv_path = os.path.join(
            OUTPUT_DIR,
            f"validation_cot_unquantized_50_errors_{setting_slug}.csv"
        )

        rows = []
        print(f"\n=== Verarbeite Setting: {setting_name} ===")

        for model_folder, model_prefix in MODELS.items():
            model_dir = os.path.join(NON_QUANT_DIR, model_folder)
            filename = f"{model_prefix}_cot_{prompt_lang}_{dataset_lang}.json"
            filepath = os.path.join(model_dir, filename)

            if not os.path.exists(filepath):
                print(f"[Warnung] Datei nicht gefunden: {filepath}")
                continue

            with open(filepath, "r", encoding="utf-8") as f:
                data = json.load(f)

            predictions = data.get("predictions", [])

            # Nur gültige Vorhersagen herausfiltern, bei denen das Modell FALSCH lag
            error_preds = []
            for p in predictions:
                true_lbl = str(p.get("true_label", "")).strip().lower()
                resolved_pred = resolve_pred_label(p, prompt_lang)

                if true_lbl in VALID_LABELS and resolved_pred in VALID_LABELS:
                    true_is_pos = true_lbl in POS_LABELS
                    pred_is_pos = resolved_pred in POS_LABELS

                    if true_is_pos != pred_is_pos:
                        p_copy = dict(p)
                        p_copy["_resolved_pred"] = resolved_pred
                        p_copy["_error_type"] = "False Positive" if pred_is_pos else "False Negative"
                        error_preds.append(p_copy)

            sample_size = min(SAMPLES_PER_MODEL_AND_SETTING, len(error_preds))
            sampled_entries = rng.sample(error_preds, sample_size)

            print(
                f"  [OK] {model_folder}/{filename}: "
                f"{sample_size} von {len(error_preds)} Fehlern zufällig extrahiert."
            )

            for idx, entry in enumerate(sampled_entries, start=1):
                item_id = entry.get("id")
                true_label = str(entry.get("true_label", "")).strip()
                pred_label = entry["_resolved_pred"].capitalize()
                raw_response = entry.get("raw_response", "")

                # <scratchpad>-Begründung sauber extrahieren
                if "</scratchpad>" in raw_response:
                    reasoning = raw_response.split("</scratchpad>")[0].replace("<scratchpad>", "").strip()
                else:
                    reasoning = raw_response.strip()

                s1, s2 = reconstruct_sentences(items_by_id.get(item_id), dataset_lang, true_label)

                rows.append({
                    "sample_nr": idx,
                    "item_id": item_id,
                    "sentence_1": s1,
                    "sentence_2": s2,
                    "true_label": true_label,
                    "pred_label": pred_label,
                    "is_correct": False,
                    "cot_reasoning": reasoning,
                    "raw_response": raw_response,
                    "source_file": f"{model_folder}/{filename}",
                    # Leere Spalten für eure manuelle Validierung / Fehleranalyse:
                    "validation_error_category": "",
                    "validation_notes": "",
                })

        if not rows:
            print(f"[Warnung] Keine fehlerhaften CoT-Antworten für {setting_name} gefunden.")
            continue

        fieldnames = list(rows[0].keys())
        # utf-8-sig + Semikolon als Trennzeichen für saubere Darstellung in Excel
        with open(output_csv_path, "w", newline="", encoding="utf-8-sig") as f:
            writer = csv.DictWriter(f, fieldnames=fieldnames, delimiter=";")
            writer.writeheader()
            writer.writerows(rows)

        print(f"-> Gespeichert ({len(rows)} Zeilen = 3 Modelle × {SAMPLES_PER_MODEL_AND_SETTING} Fehler): {output_csv_path}")


if __name__ == "__main__":
    extract_cot_error_samples_per_setting()
import os
import json
import shutil
from datetime import datetime
from sklearn.metrics import accuracy_score, precision_score, recall_score, f1_score

# --- Konfiguration ---
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_PATH = os.path.join(BASE_DIR, "data", "items.jsonl")
EXP_RESULTS_ROOT = os.path.join(BASE_DIR, "results", "experiment_results")

# Sicherheits-Backup vor dem Überschreiben anlegen (True empfohlen)
CREATE_BACKUP = True

# Die 18 einzigartigen IDs, die gestrichen werden sollen
IDS_TO_REMOVE = {
    "PX26-025", "PX26-062", "PX26-076", "PX26-079", "PX26-091", "PX26-096",
    "PX26-1006", "PX26-1043", "PX26-120", "PX26-1235", "PX26-1262", "PX26-1290",
    "PX26-324", "PX26-348", "PX26-410", "PX26-549", "PX26-618", "PX26-621",
}

POS_LABELS = {"yes", "ja", "oui"}
NEG_LABELS = {"no", "nein", "non"}
VALID_LABELS = POS_LABELS | NEG_LABELS


def _win_long_path(path: str) -> str:
    """Umgeht das 260-Zeichen-Limit unter Windows."""
    abs_path = os.path.abspath(path)
    if os.name == "nt" and not abs_path.startswith("\\\\?\\"):
        return "\\\\?\\" + abs_path
    return abs_path


def backup_file(filepath: str, backup_root: str):
    """Kopiert eine Datei unter Beibehaltung der Ordnerstruktur in den Backup-Ordner."""
    rel_path = os.path.relpath(filepath, BASE_DIR)
    dest_path = os.path.join(backup_root, rel_path)
    os.makedirs(_win_long_path(os.path.dirname(dest_path)), exist_ok=True)
    shutil.copy2(_win_long_path(filepath), _win_long_path(dest_path))


def clean_items_jsonl(jsonl_path: str, backup_root: str | None):
    """Entfernt alle Zeilen mit einer ID aus IDS_TO_REMOVE aus data/items.jsonl."""
    if not os.path.exists(jsonl_path):
        print(f"[Warnung] Datei nicht gefunden: {jsonl_path}")
        return

    if backup_root:
        backup_file(jsonl_path, backup_root)

    kept_lines = []
    removed_ids = []

    with open(jsonl_path, "r", encoding="utf-8") as f:
        for line in f:
            stripped = line.strip()
            if not stripped:
                continue
            item = json.loads(stripped)
            item_id = item.get("id") or item.get("sentence_id")
            if item_id in IDS_TO_REMOVE:
                removed_ids.append(item_id)
            else:
                kept_lines.append(stripped)

    with open(jsonl_path, "w", encoding="utf-8") as f:
        for line in kept_lines:
            f.write(line + "\n")

    print(f"[items.jsonl] {len(removed_ids)} Items entfernt, {len(kept_lines)} Items verbleiben.")
    missing_in_jsonl = sorted(IDS_TO_REMOVE - set(removed_ids))
    if missing_in_jsonl:
        print(f"  Hinweis: Folgende IDs waren nicht (mehr) in items.jsonl vorhanden: {missing_in_jsonl}")


def recompute_file_metrics(preds: list, existing_metrics: dict) -> dict:
    """Berechnet die Basis-Metriken im JSON-Header nach dem Filtern neu."""
    y_true, y_pred = [], []
    for p in preds:
        t = str(p.get("true_label", "")).strip().lower()
        pr = str(p.get("pred_label", "")).strip().lower()
        if t in VALID_LABELS and pr in VALID_LABELS:
            y_true.append(1 if t in POS_LABELS else 0)
            y_pred.append(1 if pr in POS_LABELS else 0)

    updated = dict(existing_metrics) if isinstance(existing_metrics, dict) else {}
    if y_true:
        updated["Valid_Predictions"] = len(y_true)
        if "Remaining_Unknowns" in updated:
            updated["Remaining_Unknowns"] = len(preds) - len(y_true)
        updated["Accuracy"] = round(accuracy_score(y_true, y_pred), 4)
        updated["Precision"] = round(precision_score(y_true, y_pred, zero_division=0), 4)
        updated["Recall"] = round(recall_score(y_true, y_pred, zero_division=0), 4)
        updated["F1_Score"] = round(f1_score(y_true, y_pred, zero_division=0), 4)
    return updated


def clean_experiment_results(results_root: str, backup_root: str | None):
    """Durchläuft alle Unterordner von results/experiment_results und bereinigt alle JSON-Dateien."""
    if not os.path.exists(results_root):
        print(f"[Warnung] Ergebnis-Ordner nicht gefunden: {results_root}")
        return

    files_processed = 0
    total_preds_removed = 0

    for root, _, files in os.walk(results_root):
        for filename in sorted(files):
            if not filename.endswith(".json"):
                continue

            filepath = os.path.join(root, filename)
            with open(filepath, "r", encoding="utf-8") as f:
                data = json.load(f)

            if not isinstance(data, dict) or "predictions" not in data:
                continue

            orig_preds = data["predictions"]
            filtered_preds = [
                p for p in orig_preds
                if p.get("id") not in IDS_TO_REMOVE
            ]
            removed_count = len(orig_preds) - len(filtered_preds)

            if removed_count > 0:
                if backup_root:
                    backup_file(filepath, backup_root)

                data["predictions"] = filtered_preds

                # Metriken im JSON-Objekt aktualisieren (falls Dict-Format)
                if isinstance(data.get("metrics"), dict) and data["metrics"]:
                    data["metrics"] = recompute_file_metrics(filtered_preds, data["metrics"])

                with open(filepath, "w", encoding="utf-8") as f:
                    json.dump(data, f, indent=4, ensure_ascii=False)

            files_processed += 1
            total_preds_removed += removed_count
            rel_path = os.path.relpath(filepath, results_root)
            print(f"  [OK] {rel_path}: {removed_count} Paare entfernt ({len(filtered_preds)} verbleiben)")

    print(
        f"\n[Ergebnisdateien] {files_processed} JSON-Dateien geprüft, "
        f"insgesamt {total_preds_removed} Vorhersage-Paare entfernt."
    )


def main():
    print(f"Anzahl einzigartiger zu streichender IDs: {len(IDS_TO_REMOVE)}")
    print(f"IDs: {sorted(IDS_TO_REMOVE)}\n")

    backup_root = None
    if CREATE_BACKUP:
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        backup_root = os.path.join(BASE_DIR, f"backup_before_id_removal_{timestamp}")
        print(f"Backup-Ordner wird angelegt unter: {backup_root}\n")

    clean_items_jsonl(DATA_PATH, backup_root)
    print("\nBereinige alle Experiment-Ergebnisdateien...")
    clean_experiment_results(EXP_RESULTS_ROOT, backup_root)
    print("\nFertig! Du kannst danach 'python analysis.py' erneut ausführen, um alle Auswertungen zu aktualisieren.")


if __name__ == "__main__":
    main()
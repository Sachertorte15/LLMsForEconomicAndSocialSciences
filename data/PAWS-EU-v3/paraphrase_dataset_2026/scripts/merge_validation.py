"""Merge the filled-in validation workbooks back into the dataset.

Usage (from the dataset folder):
    pip install openpyxl defusedxml
    python3 scripts/merge_validation.py items.csv validation/validation_EN.xlsx validation/validation_DE.xlsx validation/validation_FR.xlsx

(The workbooks come back over WhatsApp; with defusedxml installed, openpyxl parses them with
protection against malicious XML.)

Writes:
- items_validated.csv: items.csv plus each validator's answers. Corrections typed in the
  "Corrected swapped sentence" / "Corrected paraphrase" columns replace the generated sentence
  (the old one is kept in <col>_before_fix). `validation` is "valid" (OK in every language),
  "rejected" (Reject in at least one language) or "not validated".
- pairs_validated.csv: the pairs rebuilt from the corrected items, without rejected items.
- a short report: rejection rate per language, to put in the report.
"""
import csv
import sys
from pathlib import Path

from openpyxl import load_workbook

sys.path.insert(0, str(Path(__file__).parent))
from build_v2 import LANGS, write_pairs  # noqa: E402

FIELDS = {"Q1 same as English?": "q1", "Q2 swapped grammatical?": "q2", "Q3 meaning different?": "q3",
          "Q4 paraphrase correct?": "q4", "Verdict": "verdict",
          "Corrected swapped sentence": "fix_swapped", "Corrected paraphrase": "fix_para",
          "Comment": "comment"}


def read_book(path):
    wb = load_workbook(path)
    ws = next(ws for ws in wb if ws.title.lower() in LANGS)
    lang = ws.title.lower()
    head = [c.value for c in ws[1]]
    answers = {}
    for row in ws.iter_rows(min_row=2, values_only=True):
        if row[0]:
            answers[row[0]] = {FIELDS[h]: str(v or "").strip() for h, v in zip(head, row) if h in FIELDS}
    return lang, answers


def main(items_csv, *books):
    items = list(csv.DictReader(open(items_csv, encoding="utf-8")))
    filled = dict(read_book(b) for b in books)
    stats = {l: {"rows": 0, "OK": 0, "Reject": 0} for l in filled}
    for it in items:
        verdicts = []
        for lang in LANGS:
            a = filled.get(lang, {}).get(it["id"])
            if a is None:
                verdicts.append(None)
                continue
            for k, v in a.items():
                it[f"val_{lang}_{k}"] = v
            if a.get("fix_swapped"):
                it[f"{lang}_swapped_before_fix"] = it[f"{lang}_swapped"]
                it[f"{lang}_swapped"] = a["fix_swapped"]
            if a.get("fix_para"):
                it[f"{lang}_para_before_fix"] = it[f"{lang}_para"]
                it[f"{lang}_para"] = a["fix_para"]
            v = a.get("verdict", "")
            verdicts.append(v or None)
            if v:
                stats[lang]["rows"] += 1
                stats[lang][v] = stats[lang].get(v, 0) + 1
        if "Reject" in verdicts:
            it["validation"] = "rejected"
        elif verdicts and all(v == "OK" for v in verdicts):
            it["validation"] = "valid"
        else:
            it["validation"] = "not validated"
    out = Path(items_csv).parent
    fields = list(dict.fromkeys(k for it in items for k in it))
    with open(out / "items_validated.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        w.writerows(items)
    usable = [it for it in items if it["validation"] != "rejected"]
    tmp = out / "_pairs_tmp"          # write_pairs writes pairs.csv: keep the original one intact
    tmp.mkdir(exist_ok=True)
    n = write_pairs(usable, tmp, 2026)
    (tmp / "pairs.csv").replace(out / "pairs_validated.csv")
    tmp.rmdir()
    print(f"items_validated.csv: {sum(i['validation'] == 'valid' for i in items)} valid, "
          f"{sum(i['validation'] == 'rejected' for i in items)} rejected, "
          f"{sum(i['validation'] == 'not validated' for i in items)} not validated")
    print(f"pairs_validated.csv: {n} pairs from {len(usable)} items")
    for l, s in stats.items():
        if s["rows"]:
            print(f"{l}: {s['rows']} rows validated, {s['Reject']} rejected ({100 * s['Reject'] / s['rows']:.1f}%)")


if __name__ == "__main__":
    main(*sys.argv[1:])

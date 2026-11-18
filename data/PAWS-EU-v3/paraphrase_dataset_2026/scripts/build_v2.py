"""Build the release folder: items with paraphrases, ready-to-use pairs, validation workbooks.

Usage: python build_v2.py config.json        (needs openpyxl)
config: {"items": ["items_base.jsonl", ...],          # final items (all fields), in order
         "paraphrases": ["para_out_*.jsonl", ...],     # {"id", "en_para", "de_para", "fr_para"}
         "checks": ["pcheck_out_*.jsonl", ...],        # independent paraphrase check verdicts
         "out_dir": "...", "validation_sample": 150, "seed": 2026,
         "exclude": {"PX26-370": "reason"}}            # optional: items removed after the fact
"""
import csv
import json
import random
import re
import sys
from pathlib import Path

from openpyxl import Workbook
from openpyxl.formatting.rule import FormulaRule
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.worksheet.datavalidation import DataValidation

LANGS = ["en", "de", "fr"]
NAMES = {"en": "English", "de": "German", "fr": "French"}


def read_jsonl(paths):
    out = []
    for p in paths:
        out += [json.loads(l) for l in Path(p).read_text().splitlines() if l.strip()]
    return out


def source_type(ref):
    """Document type from the reference (CELEX sector and document-type letters)."""
    if not ref.startswith("celex_"):            # ip_, qanda_, statement_, ac_ …
        return "Commission press corner"
    celex = ref[len("celex_"):]
    m = re.match(r"(\d)\d{4}([A-Z]+)", celex)
    if not m:                                   # CELLAR work without CELEX: Commission notices
        return "Commission communication"
    sector, kind = m.groups()
    if sector == "3":
        return "EU recommendation" if kind == "H" else "EU legal act"
    if sector == "6":
        return {"CJ": "Court of Justice judgment", "TJ": "General Court judgment",
                "CC": "Advocate General opinion"}.get(kind, "Court of Justice document")
    return {"DC": "Commission communication/report", "JC": "Commission communication/report",
            "PC": "Commission proposal", "AE": "EESC opinion", "IE": "EESC opinion",
            "AR": "Committee of the Regions opinion", "IR": "Committee of the Regions opinion",
            "IP": "European Parliament resolution", "BP": "European Parliament resolution",
            "XP": "European Parliament report", "AB": "ECB opinion"}.get(kind, "EU document")


def attach_paraphrases(items, paras, checks):
    para = {p["id"]: p for p in paras}
    check = {c["id"]: c for c in checks}
    kept, dropped = [], []
    for it in items:
        p, c = para.get(it["id"]), check.get(it["id"])
        if p is None or c is None:
            dropped.append((it["id"], "no paraphrase or no check"))
            continue
        ok = True
        for l in LANGS:
            v = c.get(l, {})
            if v.get("verdict") == "keep":
                it[f"{l}_para"] = p[f"{l}_para"]
            elif v.get("verdict") == "fix" and v.get("fixed"):
                it[f"{l}_para"] = v["fixed"]
            else:
                ok = False
        # Keep items parallel: an item needs a valid paraphrase in all three languages.
        if not ok:
            dropped.append((it["id"], "paraphrase rejected"))
            continue
        it["para_review"] = "; ".join(f"{l}: {c[l].get('issue', '')}" for l in LANGS if c[l].get("issue"))
        kept.append(it)
    return kept, dropped


COLUMNS = ["id", "release", "source_type", "date", "title_en", "url_en", "url_de", "url_fr",
           "swap_type", "implausible_flag",
           "en", "de", "fr", "en_swapped", "de_swapped", "fr_swapped",
           "en_para", "de_para", "fr_para", "swap_en", "swap_de", "swap_fr",
           "en_par", "de_par", "fr_par", "ai_review", "ai_review_notes", "para_review", "qa_warnings"]


def write_items(items, out):
    with open(out / "items.jsonl", "w") as f:
        for it in items:
            f.write(json.dumps({k: it.get(k, "") for k in COLUMNS}, ensure_ascii=False) + "\n")
    with open(out / "items.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=COLUMNS, extrasaction="ignore")
        w.writeheader()
        w.writerows(items)


def write_pairs(items, out, seed):
    """Two pairs per item and language, sharing the paraphrase: (original, paraphrase) = 1,
    (swapped, paraphrase) = 0. Sentence order inside each pair is shuffled (seeded)."""
    rng = random.Random(seed)
    rows = []
    for it in items:
        for l in LANGS:
            for label, first in ((1, it[l]), (0, it[f"{l}_swapped"])):
                a, b = first, it[f"{l}_para"]
                if rng.random() < 0.5:
                    a, b = b, a
                rows.append({"pair_id": f"{it['id']}-{l}-{label}", "item_id": it["id"], "lang": l,
                             "sentence1": a, "sentence2": b, "label": label,
                             "swap_type": it["swap_type"], "implausible_flag": it["implausible_flag"],
                             "source_type": it["source_type"], "date": it["date"]})
    with open(out / "pairs.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    return len(rows)


HEAD_FILL, HEAD_FONT = PatternFill("solid", fgColor="1F4E79"), Font(bold=True, color="FFFFFF")
TO_FILL = PatternFill("solid", fgColor="FFF4CC")
WRAP = Alignment(wrap_text=True, vertical="top")
GUIDE = [
    ("How to validate", ""),
    ("Your sheet", "One row = one item, about 30 seconds per row. Fill in the yellow columns only, "
     "save, and send the file back as it is."),
    ("What you see", "The original sentence is verbatim official EU text: never edit it. The swapped "
     "sentence exchanges two words or phrases so that the meaning changes. The paraphrase was "
     "written by a model and should mean exactly the same as the original."),
    ("Q1 (DE/FR only)", "Does the original say exactly the same as the English reference? Added or "
     "missing information (a date, 'today', 'possible', a different tense or modality) means no."),
    ("Q2", "Is the swapped sentence grammatical and natural?"),
    ("Q3", "Does the swapped sentence clearly mean something different from the original?"),
    ("Q4", "Does the paraphrase mean exactly the same as the original, and is it natural?"),
    ("Verdict", "OK when every answer is yes. Otherwise Reject, or write a corrected swapped "
     "sentence or paraphrase in its column. When in doubt, reject."),
]


def validation_book(rows, lang, path):
    wb = Workbook()
    g = wb.active
    g.title = "Guide"
    g.column_dimensions["A"].width, g.column_dimensions["B"].width = 22, 110
    for i, (a, b) in enumerate(GUIDE, 1):
        g.cell(i, 1, a).font = Font(bold=True, size=13 if i == 1 else 11)
        g.cell(i, 2, b).alignment = WRAP
    ws = wb.create_sheet(lang.upper())
    ref = lang != "en"
    cols = (["id"] + (["English reference"] if ref else []) +
            [f"Original ({NAMES[lang]})", f"Swapped ({NAMES[lang]})", f"Paraphrase ({NAMES[lang]})",
             "AI notes"] + (["Q1 same as English?"] if ref else []) +
            ["Q2 swapped grammatical?", "Q3 meaning different?", "Q4 paraphrase correct?", "Verdict",
             "Corrected swapped sentence", "Corrected paraphrase", "Comment"])
    widths = [12] + ([45] if ref else []) + [45, 45, 45, 24] + ([12] if ref else []) + [13, 13, 13, 10, 35, 35, 25]
    ws.append(cols)
    for c, wdt in zip(ws[1], widths):
        c.fill, c.font, c.alignment = HEAD_FILL, HEAD_FONT, WRAP
        ws.column_dimensions[c.column_letter].width = wdt
    ws.freeze_panes = "B2"
    first_q = cols.index("Q1 same as English?" if ref else "Q2 swapped grammatical?") + 1
    for r in rows:
        notes = "; ".join(x for x in (r.get("ai_review_notes", ""), r.get("para_review", "")) if x)
        ws.append([r["id"]] + ([r["en"]] if ref else []) +
                  [r[lang], r[f"{lang}_swapped"], r[f"{lang}_para"], notes] +
                  [""] * (len(cols) - first_q + 1))
    n = len(rows) + 1
    yn = DataValidation(type="list", formula1='"yes,no"', allow_blank=True)
    verdict = DataValidation(type="list", formula1='"OK,Reject"', allow_blank=True)
    ws.add_data_validation(yn)
    ws.add_data_validation(verdict)
    vcol = cols.index("Verdict") + 1
    for c in range(first_q, vcol):
        letter = ws.cell(1, c).column_letter
        yn.add(f"{letter}2:{letter}{n}")
    vl = ws.cell(1, vcol).column_letter
    verdict.add(f"{vl}2:{vl}{n}")
    last = ws.cell(1, len(cols)).column_letter
    for value, color in (("OK", "D9EAD3"), ("Reject", "F4CCCC")):
        ws.conditional_formatting.add(f"A2:{last}{n}", FormulaRule(
            formula=[f'${vl}2="{value}"'], fill=PatternFill("solid", fgColor=color)))
    for row in ws.iter_rows(min_row=2):
        for c in row:
            c.alignment = WRAP
            if c.column >= first_q:
                c.fill = TO_FILL
    wb.save(path)


def main(cfg_path):
    cfg = json.loads(Path(cfg_path).read_text())
    out = Path(cfg["out_dir"])
    items = read_jsonl(cfg["items"])
    for it in items:
        it["source_type"] = source_type(it["release"])
        it.setdefault("implausible_flag",
                      "yes" if "implausible" in it.get("ai_review_notes", "").lower() else "no")
    # Items removed after the fact, e.g. by check_earlier.py ({"PX26-370": "reason", ...}).
    exclude = cfg.get("exclude", {})
    excluded = [(it["id"], exclude[it["id"]]) for it in items if it["id"] in exclude]
    items = [it for it in items if it["id"] not in exclude]
    items, dropped = attach_paraphrases(items, read_jsonl(cfg["paraphrases"]), read_jsonl(cfg["checks"]))
    dropped = excluded + dropped
    write_items(items, out)
    n_pairs = write_pairs(items, out, cfg.get("seed", 2026))
    (out / "validation").mkdir(exist_ok=True)
    for old in (out / "validation").glob("*.xlsx"):
        old.unlink()
    k = cfg.get("validation_sample") or len(items)
    sample = sorted(random.Random(cfg.get("seed", 2026)).sample(items, min(k, len(items))),
                    key=lambda r: r["id"])
    for l in LANGS:
        validation_book(sample, l, out / "validation" / f"validation_{l.upper()}.xlsx")
    stats = {"items": len(items), "pairs": n_pairs, "pairs_per_language": n_pairs // 3,
             "dropped": dropped, "validation_rows": len(sample),
             "implausible_flag_yes": sum(i["implausible_flag"] == "yes" for i in items),
             "by_source": {}, "by_swap_type": {},
             "date_range": [min(i["date"] for i in items), max(i["date"] for i in items)]}
    for i in items:
        stats["by_source"][i["source_type"]] = stats["by_source"].get(i["source_type"], 0) + 1
        stats["by_swap_type"][i["swap_type"]] = stats["by_swap_type"].get(i["swap_type"], 0) + 1
    (out / "build_stats.json").write_text(json.dumps(stats, indent=1, ensure_ascii=False))
    print(json.dumps({k: v for k, v in stats.items() if k != "dropped"}, indent=1), "\ndropped:", dropped)


if __name__ == "__main__":
    main(sys.argv[1])

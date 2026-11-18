"""Merge QA'd items with independent reviews, select the final set and write the deliverables.

Usage: venv/bin/python build_deliverables.py config.json
config: {"qa": [...jsonl], "reviews": [...jsonl], "summaries": [...json],
         "release_dirs": [...], "out_dir": "...", "max_per_release": 4}
"""
import csv
import json
import re
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from check_items import check, load_releases, tokens  # noqa: E402

from openpyxl import Workbook  # noqa: E402
from openpyxl.cell.rich_text import CellRichText, TextBlock  # noqa: E402
from openpyxl.cell.text import InlineFont  # noqa: E402
from openpyxl.formatting.rule import FormulaRule  # noqa: E402
from openpyxl.styles import Alignment, Font, PatternFill  # noqa: E402
from openpyxl.worksheet.datavalidation import DataValidation  # noqa: E402

LANGS = ["en", "de", "fr"]
NAMES = {"en": "English", "de": "German", "fr": "French"}


def read_jsonl(paths):
    out = []
    for p in paths:
        out += [json.loads(l) for l in Path(p).read_text().splitlines() if l.strip()]
    return out


def load(cfg):
    items = read_jsonl(cfg["qa"])
    reviews = {r["id"]: r for r in read_jsonl(cfg["reviews"])}
    meta = {}
    for s in cfg["summaries"]:
        for r in json.loads(Path(s).read_text()):
            meta[r["ref"]] = r
    rel = {}
    for d in cfg["release_dirs"]:
        rel.update(load_releases(d))
    return items, reviews, meta, rel


def apply_reviews(items, reviews, rel):
    kept, log = [], {"keep": 0, "fix": 0, "reject": 0, "unreviewed": 0, "qa_error": 0}
    for it in items:
        rv = reviews.get(it["id"])
        if it["qa_errors"]:
            log["qa_error"] += 1
            continue
        if rv is None:
            log["unreviewed"] += 1
            continue
        log[rv["verdict"]] += 1
        if rv["verdict"] == "reject":
            continue
        it["review"] = rv["verdict"]
        it["review_notes"] = rv.get("issues", "")
        if rv["verdict"] == "fix":
            for lang in LANGS:
                fixed = rv.get(f"fixed_{lang}_swapped")
                if fixed:
                    it[f"{lang}_swapped"] = fixed
            err, warn = check(it, rel)          # the fix must still pass every hard check
            if err:
                log["fix"] -= 1
                log["reject"] += 1
                continue
            it["qa_warnings"] = warn
        kept.append(it)
    return kept, log


def select(items, max_per_release):
    chosen, per_rel = [], {}
    # Clean items first, so a near-duplicate pair keeps its cleaner member.
    for it in sorted(items, key=lambda x: (len(x["qa_warnings"]), x["review"] != "keep")):
        toks = set(tokens(it["en"]))
        if any(len(toks & set(tokens(c["en"]))) / len(toks | set(tokens(c["en"]))) > 0.7
               for c in chosen):
            continue
        if per_rel.get(it["release"], 0) >= max_per_release:
            continue
        per_rel[it["release"]] = per_rel.get(it["release"], 0) + 1
        chosen.append(it)
    return chosen


def finalise(items, meta):
    def order(it):
        return (meta[it["release"]]["date"], it["release"], int(it["en_par"].split("-")[1]))
    rows = []
    for n, it in enumerate(sorted(items, key=order), 1):
        m = meta[it["release"]]
        row = {"id": f"PX26-{n:03d}", "release": it["release"], "date": m["date"],
               "title_en": m["title_rss"],
               **{f"url_{l}": f"https://ec.europa.eu/commission/presscorner/detail/{l}/{it['release']}"
                  for l in LANGS},
               "swap_type": it["swap_type"]}
        for l in LANGS:
            row[l] = it[l]
        for l in LANGS:
            row[f"{l}_swapped"] = it[f"{l}_swapped"]
        for l in LANGS:
            row[f"swap_{l}"] = " ↔ ".join(it[f"swap_{l}"])
        for l in LANGS:
            row[f"{l}_par"] = it[f"{l}_par"]
        row["ai_review"] = "verified" if it["review"] == "keep" else "fixed by reviewer"
        row["ai_review_notes"] = it.get("review_notes", "")
        # Lets the analysis run with and without swaps a model might spot by plausibility alone.
        row["implausible_flag"] = "yes" if "implausible" in row["ai_review_notes"].lower() else "no"
        row["qa_warnings"] = "; ".join(it["qa_warnings"])
        row["source_item"] = it["id"]
        for l in LANGS:
            row[f"{l}_mt"] = ""                 # filled by the MT step (see README)
        rows.append(row)
    return rows


def rich(sentence, phrases):
    """Bold the swapped phrases so validators see at a glance what moved."""
    spans = []
    for p in phrases:
        for m in re.finditer(re.escape(p), sentence):
            spans.append((m.start(), m.end()))
    spans = sorted(set(spans))
    if not spans:
        return sentence
    out, pos = CellRichText(), 0
    for a, b in spans:
        if a < pos:
            continue
        if a > pos:
            out.append(sentence[pos:a])
        out.append(TextBlock(InlineFont(b=True, color="1F4E79"), sentence[a:b]))
        pos = b
    if pos < len(sentence):
        out.append(sentence[pos:])
    return out


HEAD_FILL = PatternFill("solid", fgColor="1F4E79")
HEAD_FONT = Font(bold=True, color="FFFFFF")
WRAP = Alignment(wrap_text=True, vertical="top")

GUIDE = [
    ("How to validate", None),
    ("Open the sheet of your language (EN, DE or FR). One row = one item, about 20 seconds per "
     "row. Fill in the coloured columns only, save, and send the file back as it is (keep the "
     "file name).", None),
    ("The original sentence is verbatim official text from a European Commission press release. "
     "Never edit it. The swapped sentence exchanges two words or phrases (shown in bold) so that "
     "the meaning changes, like in PAWS.", None),
    ("Q1 — DE and FR sheets only", "Does the original sentence say exactly the same as the English "
     "reference? Different wording is fine. Added or missing information is not: a date, 'today', "
     "'possible', 'around', a different tense or modality (will / may / should)."),
    ("Q2 — every sheet", "Is the swapped sentence grammatical and natural, as a native speaker would "
     "write it? Check articles, case, gender and number agreement, contractions (zum, du, au)."),
    ("Q3 — every sheet", "Does the swapped sentence clearly mean something different from the "
     "original? If both sentences could truthfully describe the same event, answer no."),
    ("Verdict", "OK when every answer is yes. Fix when a small correction of the swapped sentence "
     "makes it OK: write the full corrected sentence in the last column. Reject otherwise."),
    ("When in doubt, reject.", "We built more items than we need on purpose."),
    ("AI review column", "Every item was built by one model and checked by a second, independent "
     "model. 'fixed by reviewer' means the reviewer corrected a swapped sentence; please look at "
     "those rows carefully."),
]


def header(ws, cols, widths):
    ws.append(cols)
    for c, w in zip(ws[1], widths):
        c.fill, c.font, c.alignment = HEAD_FILL, HEAD_FONT, WRAP
        ws.column_dimensions[c.column_letter].width = w
    ws.freeze_panes = "B2"
    ws.row_dimensions[1].height = 45


def lang_sheet(wb, lang, rows):
    ws = wb.create_sheet(lang.upper())
    ref = lang != "en"
    cols = ["id", "swap type"] + (["English reference"] if ref else []) + [
        f"Original ({NAMES[lang]})", f"Swapped ({NAMES[lang]})", "Swapped words (A ↔ B)",
        "AI review"] + (["Q1 same meaning as English?"] if ref else []) + [
        "Q2 swapped sentence grammatical & natural?", "Q3 meaning clearly different?",
        "Verdict", "Correction / comment"]
    widths = [11, 13] + ([48] if ref else []) + [48, 48, 26, 30] + ([14] if ref else []) + [16, 14, 11, 40]
    header(ws, cols, widths)
    for r in rows:
        phrases = r[f"swap_{lang}"].split(" ↔ ")
        note = r["ai_review"] + (f" — {r['ai_review_notes']}" if r["ai_review_notes"] else "")
        vals = [r["id"], r["swap_type"]] + ([r["en"]] if ref else []) + [
            rich(r[lang], phrases), rich(r[f"{lang}_swapped"], phrases), r[f"swap_{lang}"],
            note] + ([""] if ref else []) + ["", "", "", ""]
        ws.append(vals)
    n = len(rows) + 1
    first_q = 8 if ref else 7
    yn = DataValidation(type="list", formula1='"yes,no"', allow_blank=True)
    verdict = DataValidation(type="list", formula1='"OK,Fix,Reject"', allow_blank=True)
    ws.add_data_validation(yn)
    ws.add_data_validation(verdict)
    q_cols = [ws.cell(1, c).column_letter for c in range(first_q, first_q + (3 if ref else 2))]
    v_col = ws.cell(1, first_q + (3 if ref else 2)).column_letter
    for c in q_cols:
        yn.add(f"{c}2:{c}{n}")
    verdict.add(f"{v_col}2:{v_col}{n}")
    for value, color in (("OK", "D9EAD3"), ("Fix", "FCE5CD"), ("Reject", "F4CCCC")):
        ws.conditional_formatting.add(
            f"A2:{ws.cell(1, ws.max_column).column_letter}{n}",
            FormulaRule(formula=[f'${v_col}2="{value}"'], fill=PatternFill("solid", fgColor=color)))
    to_fill = PatternFill("solid", fgColor="FFF4CC")     # the columns validators fill in
    for row in ws.iter_rows(min_row=2):
        for c in row:
            c.alignment = WRAP
            if c.column >= first_q:
                c.fill = to_fill


def write_xlsx(rows, meta_rows, path, langs):
    wb = Workbook()
    g = wb.active
    g.title = "Guide"
    g.column_dimensions["A"].width = 34
    g.column_dimensions["B"].width = 110
    for i, (a, b) in enumerate(GUIDE, 1):
        g.cell(i, 1, a).font = Font(bold=True, size=13 if i == 1 else 11)
        g.cell(i, 1).alignment = WRAP
        if b:
            g.cell(i, 2, b).alignment = WRAP
        else:
            g.merge_cells(start_row=i, start_column=1, end_row=i, end_column=2)
    for lang in langs:
        lang_sheet(wb, lang, rows)
    s = wb.create_sheet("Sources")
    header(s, ["release", "date", "title (EN)", "items", "url (EN)"], [13, 11, 80, 7, 70])
    for m in meta_rows:
        s.append(m)
    wb.save(path)


def main(cfg_path):
    cfg = json.loads(Path(cfg_path).read_text())
    items, reviews, meta, rel = load(cfg)
    kept, log = apply_reviews(items, reviews, rel)
    chosen = select(kept, cfg.get("max_per_release", 4))
    rows = finalise(chosen, meta)
    out = Path(cfg["out_dir"])
    (out / "sources").mkdir(parents=True, exist_ok=True)
    (out / "scripts").mkdir(exist_ok=True)
    with open(out / "items.jsonl", "w") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    with open(out / "items.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    used = sorted({r["release"] for r in rows}, key=lambda x: meta[x]["date"])
    meta_rows = [[x, meta[x]["date"], meta[x]["title_rss"], sum(r["release"] == x for r in rows),
                  f"https://ec.europa.eu/commission/presscorner/detail/en/{x}"] for x in used]
    # One workbook per language: each validator fills theirs and sends it back
    # (merge with scripts/merge_validation.py).
    (out / "validation").mkdir(exist_ok=True)
    for lang in LANGS:
        write_xlsx(rows, meta_rows, out / "validation" / f"validation_{lang.upper()}.xlsx", [lang])
    for d in cfg["release_dirs"]:
        for f in Path(d).glob("*.txt"):
            if f.stem in used:
                shutil.copy(f, out / "sources" / f.name)
    for f in cfg.get("copy_scripts", []):
        shutil.copy(f, out / "scripts" / Path(f).name)
    stats = {"candidates": len(items), **log, "after_dedup_and_cap": len(rows),
             "releases": len(used), "swap_types": {}, "ai_review": {}}
    for r in rows:
        stats["swap_types"][r["swap_type"]] = stats["swap_types"].get(r["swap_type"], 0) + 1
        stats["ai_review"][r["ai_review"]] = stats["ai_review"].get(r["ai_review"], 0) + 1
    stats["date_range"] = [rows and min(r["date"] for r in rows), rows and max(r["date"] for r in rows)]
    (out / "build_stats.json").write_text(json.dumps(stats, indent=1))
    print(json.dumps(stats, indent=1))


if __name__ == "__main__":
    main(sys.argv[1])

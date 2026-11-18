"""Turn reviewed extraction batches into final items (before paraphrasing).

Keeps items the independent review marked keep/fix (fixes applied), drops near-duplicates of
earlier items (also across documents, e.g. a proposal and the act adopted from it), keeps at
most CAP items per document, adds source metadata and numbers the items.

Usage: python3 -I aggregate_review.py config.json
config: {"batches_dir": "_build/v2",          # qa_XX.jsonl + review_XX.jsonl
         "previous": ["items_base_v1.jsonl"],  # earlier items: duplicates of these are dropped
         "meta_dirs": [...],                   # download dirs with summary*.json / progress*.jsonl
         "first_id": 136, "cap": 4, "out": "_build/items_new_v2.jsonl",
         "prefix": ""}                           # optional: only batches whose name starts with it
"""
import difflib
import glob
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from build_v2 import source_type  # noqa: E402

LANGS = ["en", "de", "fr"]


def read_jsonl(p):
    return [json.loads(l) for l in Path(p).read_text().splitlines() if l.strip()]


def norm(s):
    return " ".join(re.findall(r"\w+", s.lower()))


def near_duplicate(a, b):
    a, b = norm(a), norm(b)
    if a == b:
        return True
    ta, tb = set(a.split()), set(b.split())
    if len(ta & tb) / max(len(ta | tb), 1) < 0.5:     # cheap pre-check before difflib
        return False
    return difflib.SequenceMatcher(None, a, b).ratio() >= 0.8


def metadata(dirs):
    meta = {}
    for d in dirs:
        for p in glob.glob(f"{d}/summary*.json"):
            for r in json.loads(Path(p).read_text()):
                meta[r["ref"]] = r
        for p in glob.glob(f"{d}/progress*.jsonl"):
            for r in read_jsonl(p):
                meta.setdefault(r["ref"], r)
    return meta


def urls(ref, rec):
    if ref.startswith("ip_"):
        return {l: f"https://ec.europa.eu/commission/presscorner/detail/{l}/{ref}" for l in LANGS}
    celex = ref[len("celex_"):]
    if re.fullmatch(r"[0-9a-f-]{36}", celex):         # no CELEX number: CELLAR work URI
        return {l: rec.get("work", f"http://publications.europa.eu/resource/cellar/{celex}")
                for l in LANGS}
    celex = re.sub(r"_(\d+)$", r"(\1)", celex)      # file names use _01 for the suffix (01)
    return {l: f"https://eur-lex.europa.eu/legal-content/{l.upper()}/TXT/?uri=CELEX:{celex}"
            for l in LANGS}


def main(cfg_path):
    cfg = json.loads(Path(cfg_path).read_text())
    bd = Path(cfg["batches_dir"])
    items = {}
    wave = cfg.get("prefix", "")                      # e.g. "B": only qa_B*.jsonl / review_B*.jsonl
    for p in sorted(bd.glob(f"qa_{wave}*.jsonl")):
        for it in read_jsonl(p):
            items[it["id"]] = it
    reviews = [r for p in sorted(bd.glob(f"review_{wave}*.jsonl")) for r in read_jsonl(p)]
    meta = metadata(cfg["meta_dirs"])
    previous = [it for p in cfg.get("previous", []) for it in read_jsonl(p)]
    kept, log = [], {"reviewed": len(reviews), "rejected": 0, "qa_error": 0, "duplicate": [],
                     "over_cap": [], "no_metadata": []}
    for r in reviews:
        if r["verdict"] not in ("keep", "fix"):
            log["rejected"] += 1
            continue
        it = dict(items[r["id"]])
        if it.get("qa_errors"):
            log["qa_error"] += 1
            continue
        for l in LANGS:
            if r["verdict"] == "fix" and r.get(f"fixed_{l}_swapped"):
                it[f"{l}_swapped_before_review"] = it[f"{l}_swapped"]
                it[f"{l}_swapped"] = r[f"fixed_{l}_swapped"]
        notes = r.get("issues", "")
        it["ai_review"], it["ai_review_notes"] = r["verdict"], notes
        implausible = (r.get("plausible") is False or "implausible" in notes.lower()
                       or it.get("swap_notes", "").lower().startswith("mildly implausible"))
        it["implausible_flag"] = "yes" if implausible else "no"
        it["qa_warnings"] = "; ".join(it.get("qa_warnings") or [])
        it["source_item"] = r["id"]
        kept.append(it)
    # Prefer plausible, unfixed items when a document has more than CAP of them.
    kept.sort(key=lambda it: (it["implausible_flag"] == "yes", it["ai_review"] == "fix", it["id"]))
    final, per_doc = [], {}
    for it in kept:
        dup = next((o for o in previous + final if near_duplicate(it["en"], o["en"])), None)
        if dup:
            log["duplicate"].append((it["source_item"], dup.get("id") or dup.get("source_item")))
            continue
        if per_doc.get(it["release"], 0) >= cfg.get("cap", 4):
            log["over_cap"].append(it["source_item"])
            continue
        rec = meta.get(it["release"])
        if rec is None:
            log["no_metadata"].append(it["source_item"])
            continue
        per_doc[it["release"]] = per_doc.get(it["release"], 0) + 1
        u = urls(it["release"], rec)
        it.update({"date": rec["date"][:10], "title_en": rec.get("title_rss", ""),
                   "url_en": u["en"], "url_de": u["de"], "url_fr": u["fr"],
                   "source_type": source_type(it["release"])})
        final.append(it)
    final.sort(key=lambda it: (it["date"], it["release"], int(it["en_par"].split("-")[1])))
    for k, it in enumerate(final, cfg["first_id"]):
        it["id"] = f"PX26-{k:03d}"
    Path(cfg["out"]).write_text("".join(json.dumps(it, ensure_ascii=False) + "\n" for it in final))
    log["final"] = len(final)
    log["implausible"] = sum(it["implausible_flag"] == "yes" for it in final)
    log["by_source"] = {}
    for it in final:
        log["by_source"][it["source_type"]] = log["by_source"].get(it["source_type"], 0) + 1
    print(json.dumps(log, indent=1, ensure_ascii=False))


if __name__ == "__main__":
    main(sys.argv[1])

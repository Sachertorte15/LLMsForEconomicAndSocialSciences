"""Contamination check: does an item's English sentence already occur, numbers aside, in an
earlier EU document? Yearly report series often reuse last year's sentences with new figures
("In 2023, 57 measures were adopted …" → "In 2024, 61 measures were adopted …").

Compares every item with every English sentence of a reference corpus (documents of 2023-2024
downloaded with `fetch_cellar.py … reference`), after lower-casing and replacing every number
with '#'. Candidate sentences sharing word 4-grams with the item are compared with difflib.

Usage: python3 -I check_earlier.py out.jsonl ref_dir items.jsonl [items.jsonl ...]
Writes one line per item: id, best similarity, the reference document and sentence.
"""
import collections
import difflib
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from align_ec import paragraphs, sentences  # noqa: E402

COPY, SIMILAR = 0.85, 0.70


def masked_tokens(s):
    return re.findall(r"#|[^\W\d]+", re.sub(r"\d+([.,  ]\d+)*", "#", s.lower()))


def grams(tokens, n=4):
    return {tuple(tokens[i:i + n]) for i in range(len(tokens) - n + 1)}


def main(out, ref_dir, *item_files):
    items = [json.loads(l) for f in item_files for l in Path(f).read_text().splitlines() if l.strip()]
    toks = {it["id"]: masked_tokens(it["en"]) for it in items}
    index = collections.defaultdict(set)              # 4-gram -> item ids
    for iid, t in toks.items():
        for g in grams(t):
            index[g].add(iid)
    best = {iid: (0.0, "", "") for iid in toks}
    n_sent = 0
    for f in sorted(Path(ref_dir).glob("*.txt")):
        text = f.read_text()
        for pid, par in paragraphs(text, "en"):
            for _, s in sentences(pid, par):
                n_sent += 1
                t = masked_tokens(s)
                hits = collections.Counter(iid for g in grams(t) for iid in index.get(g, ()))
                for iid, k in hits.items():
                    if k < max(2, 0.3 * max(len(toks[iid]) - 3, 1)):
                        continue
                    r = difflib.SequenceMatcher(None, " ".join(toks[iid]), " ".join(t)).ratio()
                    if r > best[iid][0]:
                        best[iid] = (r, f.stem, s)
    with open(out, "w") as fh:
        for it in items:
            r, ref, s = best[it["id"]]
            verdict = "earlier_copy" if r >= COPY else "similar" if r >= SIMILAR else ""
            fh.write(json.dumps({"id": it["id"], "release": it["release"], "similarity": round(r, 3),
                                 "verdict": verdict, "ref_doc": ref, "ref_sentence": s},
                                ensure_ascii=False) + "\n")
    c = collections.Counter("earlier_copy" if b[0] >= COPY else "similar" if b[0] >= SIMILAR else "none"
                            for b in best.values())
    print(f"{len(items)} items vs {n_sent} reference sentences: {dict(c)}")


if __name__ == "__main__":
    main(*sys.argv[1:])

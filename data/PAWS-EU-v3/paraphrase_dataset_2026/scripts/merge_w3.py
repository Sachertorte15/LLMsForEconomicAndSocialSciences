"""Attach the verbatim originals from the candidate file to the swaps chosen by the agents.

Usage: python3 -I merge_w3.py cands.jsonl out.jsonl w3_out_1.jsonl [w3_out_2.jsonl ...]
"""
import json
import sys
from pathlib import Path

KEEP = ["release", "en_par", "de_par", "fr_par", "en", "de", "fr"]
FROM_AGENT = ["swap_type", "swap_en", "swap_de", "swap_fr", "en_swapped", "de_swapped",
              "fr_swapped", "alignment_notes", "swap_notes"]


def main(cands, out, *outs):
    cand = {}
    for l in Path(cands).read_text().splitlines():
        if l.strip():
            d = json.loads(l)
            cand[d["cand_id"]] = d
    items, problems = [], 0
    for f in outs:
        for n, l in enumerate(Path(f).read_text().splitlines(), 1):
            if not l.strip():
                continue
            try:
                a = json.loads(l)
            except json.JSONDecodeError:
                print(f"{f}:{n}: invalid JSON")
                problems += 1
                continue
            c = cand.get(a.get("cand_id"))
            if c is None or any(k not in a for k in FROM_AGENT[:7]):
                print(f"{f}:{n}: unknown candidate or missing field")
                problems += 1
                continue
            items.append({**{k: c[k] for k in KEEP}, **{k: a.get(k, "") for k in FROM_AGENT},
                          "cand_id": a["cand_id"]})
    Path(out).write_text("\n".join(json.dumps(i, ensure_ascii=False) for i in items) + "\n")
    print(f"{len(items)} items merged, {problems} problems")


if __name__ == "__main__":
    main(*sys.argv[1:])

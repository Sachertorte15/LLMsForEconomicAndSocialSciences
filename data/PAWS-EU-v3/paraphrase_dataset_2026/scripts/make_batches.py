"""Turn aligner output into candidate batches for the model passes.

Keeps at most CAP candidates per document (preferring sentences whose numbers agree across
languages, of medium length, without parenthesised abbreviations, which translators often
render differently), numbers them, and writes batches as readable text + exact JSONL.

Usage: python3 -I make_batches.py align.jsonl out_dir prefix cap batch_size
"""
import collections
import json
import re
import sys
from pathlib import Path


CONNECTOR = re.compile(
    r"^(Also|In addition|Furthermore|Moreover|Therefore|However|Thus|Consequently|Accordingly|"
    r"Similarly|Likewise|Finally|Lastly|First|Second|Third|Hence|Indeed|Nevertheless|Such|That|"
    r"Those|This|These|It|They|Its|Their|Having regard|Whereas|Done at|In particular)\b")
PRONOUN = {"de": re.compile(r"^(Sie|Er|Es|Diese[rsmn]?|Dies|Damit|Dabei|Daher|Außerdem|Ferner)\b"),
           "fr": re.compile(r"^(Il|Elle|Ils|Elles|Ce|Cette|Ces|Cela|En outre|Par ailleurs|De plus)\b")}
STRAY = re.compile(r"\s[,.]|\s{2}|\*")
ACTORS = re.compile(r"\b(Commission|Council|Parliament|Member States?|Union|Court|Agency|Authority|"
                    r"Board|Bank|Office|Committee|Ukraine|Russia|China|United States)\b")


def prefilter(d):
    """Cheap checks that drop candidates the model passes would reject anyway."""
    if CONNECTOR.match(d["en"]) or PRONOUN["de"].match(d["de"]) or PRONOUN["fr"].match(d["fr"]):
        return "connector/pronoun"
    if any(STRAY.search(d[l]) for l in ("en", "de", "fr")) or re.search(r"\s[;:]", d["en"] + d["de"]):
        return "stray space or marker"
    nums = set(re.findall(r"\d[\d.,]*\d|\d", d["en"]))
    actors = set(ACTORS.findall(d["en"]))
    caps = set(re.findall(r"(?<!^)(?<![.:] )\b[A-Z][a-zA-Z]+", d["en"]))
    if len(nums) < 2 and len(actors) < 2 and len(caps) < 3:
        return "nothing to swap"
    return ""


def score(d):
    n = len(d["en"].split())
    return (not d["numbers_match"], "(" in d["en"], abs(n - 24))


def main(align, out_dir, prefix, cap, size, use_prefilter="1"):
    cap, size = int(cap), int(size)
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    by, dropped = collections.defaultdict(list), collections.Counter()
    for l in Path(align).read_text().splitlines():
        if l.strip():
            d = json.loads(l)
            why = prefilter(d) if use_prefilter == "1" else ""
            if why:
                dropped[why] += 1
                continue
            by[d["release"]].append(d)
    print("prefilter dropped:", dict(dropped))
    cands = []
    for ref in sorted(by):
        best = sorted(by[ref], key=score)[:cap]
        cands += sorted(best, key=lambda d: d["k"])
    for i, d in enumerate(cands, 1):
        d["cand_id"] = f"{prefix}{i:05d}"
    (out / "candidates.jsonl").write_text("\n".join(json.dumps(d, ensure_ascii=False) for d in cands) + "\n")
    batches = [cands[i:i + size] for i in range(0, len(cands), size)]
    for k, b in enumerate(batches, 1):
        (out / f"batch_{k}.jsonl").write_text("\n".join(json.dumps(d, ensure_ascii=False) for d in b) + "\n")
        lines, cur = [], None
        for d in b:
            if d["release"] != cur:
                cur = d["release"]
                lines.append(f"\n### {cur}")
            flag = "" if d["numbers_match"] else "  (numbers differ: check)"
            lines += [f"[{d['cand_id']}] {d['en_par']} / {d['de_par']} / {d['fr_par']}{flag}",
                      f"  prev EN: {d['prev_en'][:200]}", f"  EN: {d['en']}", f"  DE: {d['de']}",
                      f"  FR: {d['fr']}"]
        (out / f"batch_{k}.txt").write_text("\n".join(lines) + "\n")
    print(f"{len(by)} documents, {len(cands)} candidates, {len(batches)} batches of <= {size}")


if __name__ == "__main__":
    main(*sys.argv[1:])

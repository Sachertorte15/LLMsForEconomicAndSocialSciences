"""Automatic QA for candidate items (see work/GUIDELINES.md).

Hard errors make an item unusable as is; warnings go to reviewers.
Usage: python3 -I check_items.py releases_dir out.jsonl [--prefix=C] cand_1.jsonl [cand_2.jsonl ...]
"""
import collections
import json
import re
import sys
from pathlib import Path

LANGS = ["en", "de", "fr"]
PAR = re.compile(r"^\[(EN|DE|FR)-(\d+)\]( \(heading\))? (.*)$", re.M)
END = re.compile(r"[.!?][\"”»’)]*$")
ANAPHORA = {
    "en": r"^(This|These|It|They|Such|The latter|Those)\b",
    "de": r"^(Dies|Diese[rsmn]?|Damit|Sie|Er|Es|Dabei|Dazu)\b",
    "fr": r"^(Ce|Cette|Ces|Cela|Il|Elle|Ils|Elles)\b",
}
CONJ = {"en": "and", "de": "und", "fr": "et"}


def load_releases(d):
    rel = {}
    for f in Path(d).glob("*.txt"):
        pars = {}
        for lang, num, heading, text in PAR.findall(f.read_text()):
            pars[f"{lang}-{num}"] = {"text": text, "heading": bool(heading)}
        rel[f.stem] = pars
    return rel


def tokens(s):
    return re.findall(r"\w+", s.lower())


def numbers(s):
    # Normalise 6.1 / 6,1 / 6 100 / 6,100 to digit strings without separators.
    return sorted(re.sub(r"[.,\s ]", "", m) for m in re.findall(r"\d[\d.,  ]*\d|\d", s))


def at_sentence_boundaries(par, sent):
    i = par.find(sent)
    while i != -1:
        before_ok = i == 0 or re.search(r"[.!?:][\"”»’)]* $", par[:i])
        after = par[i + len(sent):]
        if before_ok and (after == "" or after.startswith(" ")):
            return True
        i = par.find(sent, i + 1)
    return False


def check(item, rel):
    err, warn = [], []
    pars = rel.get(item.get("release"))
    if pars is None:
        return ["unknown release"], warn
    for lang in LANGS:
        s, pid = item.get(lang, ""), item.get(f"{lang}_par", "")
        par = pars.get(pid)
        if par and s in par["text"]:
            if par["heading"]:
                err.append(f"{lang}: cited paragraph is a heading")
            elif not at_sentence_boundaries(par["text"], s):
                err.append(f"{lang}: not at sentence boundaries")
        else:
            hit = [k for k, p in pars.items() if k.startswith(lang.upper()) and s in p["text"]]
            if hit:
                warn.append(f"{lang}: paragraph id {pid} wrong, found in {hit[0]}")
                item[f"{lang}_par"] = hit[0]
                if not at_sentence_boundaries(pars[hit[0]]["text"], s):
                    err.append(f"{lang}: not at sentence boundaries")
            else:
                err.append(f"{lang}: not a verbatim substring of the release")
        if not END.search(s):
            err.append(f"{lang}: does not end with sentence punctuation")
        sw = item.get(f"{lang}_swapped", "")
        a, b = (item.get(f"swap_{lang}") or ["", ""])[:2]
        if not sw or sw == s:
            err.append(f"{lang}: swapped sentence missing or identical")
            continue
        if a not in s or b not in s:
            warn.append(f"{lang}: swap phrase not found verbatim in original")
        to, ts = collections.Counter(tokens(s)), collections.Counter(tokens(sw))
        changed = sum(((to - ts) + (ts - to)).values())
        if changed > (2 if lang == "en" else 6):
            warn.append(f"{lang}: {changed} tokens differ beyond a pure swap")
        if re.search(rf"{re.escape(a)},? {CONJ[lang]} {re.escape(b)}|{re.escape(b)},? {CONJ[lang]} {re.escape(a)}", s):
            warn.append(f"{lang}: A and B are coordinated ('A {CONJ[lang]} B'): list-order swap?")
        if re.search(ANAPHORA[lang], s):
            warn.append(f"{lang}: starts with an anaphoric word")
        if re.search(r"https?://|www\.|@|\(\*\)|\(\d\)", s):
            err.append(f"{lang}: URL, e-mail or footnote marker")
        if re.search(r"[“”„«»\"]", s):
            warn.append(f"{lang}: contains quotation marks (check it is not a quote)")
    n = len(item.get("en", "").split())
    if not 12 <= n <= 45:
        err.append(f"en: {n} words (must be 12-45)")
    nums = {l: numbers(item.get(l, "")) for l in LANGS}
    if not (nums["en"] == nums["de"] == nums["fr"]):
        warn.append(f"numbers differ across languages: {nums}")
    return err, warn


def main(rel_dir, out, *cands, prefix="C"):
    if cands and cands[0].startswith("--prefix="):
        prefix, cands = cands[0].split("=", 1)[1], cands[1:]
    rel = load_releases(rel_dir)
    items = []
    for c in cands:
        for k, line in enumerate(Path(c).read_text().splitlines()):
            if line.strip():
                try:
                    it = json.loads(line)
                except json.JSONDecodeError as e:
                    print(f"{c}:{k + 1}: invalid JSON ({e})")
                    continue
                it["batch"] = Path(c).stem
                items.append(it)
    seen = {}
    for i, it in enumerate(items, 1):
        it["id"] = f"{prefix}{i:03d}"
        err, warn = check(it, rel)
        key = it.get("en", "")
        for other_id, other in seen.items():
            a, b = set(tokens(key)), set(tokens(other))
            if a and len(a & b) / len(a | b) > 0.7:
                warn.append(f"near-duplicate of {other_id}")
        seen[it["id"]] = key
        it["qa_errors"], it["qa_warnings"] = err, warn
    Path(out).write_text("\n".join(json.dumps(it, ensure_ascii=False) for it in items) + "\n")
    ok = [it for it in items if not it["qa_errors"]]
    print(f"{len(items)} items, {len(ok)} without hard errors, "
          f"{sum(1 for it in ok if not it['qa_warnings'])} fully clean")
    errs = collections.Counter(re.sub(r"\d+", "N", e) for it in items for e in it["qa_errors"])
    warns = collections.Counter(re.sub(r"\{.*", "", re.sub(r"\d+", "N", w)) for it in items for w in it["qa_warnings"])
    print("errors:", dict(errs.most_common()))
    print("warnings:", dict(warns.most_common()))
    print("swap types:", dict(collections.Counter(it.get("swap_type") for it in ok)))
    print("items per release:", sorted(collections.Counter(it["release"] for it in ok).values()))


if __name__ == "__main__":
    main(*sys.argv[1:])

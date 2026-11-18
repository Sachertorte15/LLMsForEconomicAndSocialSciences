"""Propose EN/DE/FR sentence triples from cleaned release files (output of clean_ec.py).

Sentences are split inside paragraphs, aligned EN-DE and EN-FR with a Gale-Church
length-based dynamic programme over the whole document, and only sentences aligned 1-1 in
both directions are kept. Boilerplate (an EN sentence that also occurs in another document,
numbers masked) and obviously unusable sentences are dropped. Every proposed sentence is an
exact substring of its paragraph.

Usage: python3 -I align_ec.py out.jsonl releases_dir [releases_dir ...] [--ref=processed_dir ...]
"""
import collections
import json
import math
import re
import sys
from pathlib import Path

LANGS = ["en", "de", "fr"]
PAR = re.compile(r"^\[(EN|DE|FR)-(\d+)\]( \(heading\))? (.*)$", re.M)
ABBREV = re.compile(
    r"(\b(e\.g|i\.e|etc|vs|No|Nos|Art|Mr|Mrs|Ms|Dr|Prof|St|z\. B|d\. h|u\. a|v\. a|bzw|ca|Nr|"
    r"Abs|Mio|Mrd|Bd|ggf|evtl|inkl|zzgl|p\. ex|art|n°|M|Mme|cf|env|resp)\.|\b[A-Z]\.|\d\.)$")
SPLIT = re.compile(r"(?<=[.!?])([\"”»’)]*)\s+(?=[\"„“«(]?[A-ZÀ-ÖØ-Þ0-9])")
ANAPHORA = re.compile(r"^(This|These|It|They|Such|Those|He|She|The latter|Its|Their)\b")
# Gale & Church (1993) priors and length variance.
PRIORS = {(1, 1): 0.89, (1, 0): 0.0099, (0, 1): 0.0099, (2, 1): 0.089, (1, 2): 0.089, (2, 2): 0.011}
S2 = 6.8


def paragraphs(text, lang):
    return [(f"{lang.upper()}-{n}", body) for l, n, h, body in PAR.findall(text)
            if l == lang.upper() and not h]


def sentences(par_id, text):
    out, start = [], 0
    for m in SPLIT.finditer(text):
        end = m.start() + len(m.group(1))
        if ABBREV.search(text[start:m.start()]):
            continue
        out.append((par_id, text[start:end].strip()))
        start = m.end()
    out.append((par_id, text[start:].strip()))
    return [s for s in out if s[1]]


def norm_cdf(x):
    return 0.5 * (1 + math.erf(x / math.sqrt(2)))


def cost(l1, l2, c, prior):
    if l1 == 0 and l2 == 0:
        return 0.0
    mean = (l1 + l2 / c) / 2
    delta = (l2 - l1 * c) / math.sqrt(max(mean, 1) * S2)
    p = 2 * (1 - norm_cdf(abs(delta)))
    return -math.log(prior) - math.log(max(p, 1e-12))


def align(src, tgt):
    """Return {src_index: tgt_index} for 1-1 beads of the best Gale-Church alignment."""
    ls, lt = [len(s) for s in src], [len(t) for t in tgt]
    c = (sum(lt) / sum(ls)) if sum(ls) else 1.0
    n, m = len(src), len(tgt)
    inf = float("inf")
    D = [[inf] * (m + 1) for _ in range(n + 1)]
    back = [[None] * (m + 1) for _ in range(n + 1)]
    D[0][0] = 0.0
    for i in range(n + 1):
        for j in range(m + 1):
            if D[i][j] == inf:
                continue
            for (a, b), prior in PRIORS.items():
                if i + a > n or j + b > m:
                    continue
                v = D[i][j] + cost(sum(ls[i:i + a]), sum(lt[j:j + b]), c, prior)
                if v < D[i + a][j + b]:
                    D[i + a][j + b], back[i + a][j + b] = v, (a, b)
    pairs, i, j = {}, n, m
    while i or j:
        a, b = back[i][j]
        if (a, b) == (1, 1):
            pairs[i - 1] = j - 1
        i, j = i - a, j - b
    return pairs


def align_doc(src, tgt):
    """Align sentence lists [(par_id, sentence)]. When both sides have the same paragraph
    numbering (documents from CELLAR keep an identical structure across languages), align
    paragraph by paragraph, which is more precise; otherwise align the whole document."""
    def groups(sents):
        g = collections.OrderedDict()
        for k, (pid, _) in enumerate(sents):
            g.setdefault(pid.split("-")[1], []).append(k)
        return g
    gs, gt = groups(src), groups(tgt)
    if list(gs) != list(gt):
        if len(src) * len(tgt) > 250_000:    # whole-document DP would take far too long
            return {}
        return align([s for _, s in src], [s for _, s in tgt])
    pairs = {}
    for key, si in gs.items():
        ti = gt[key]
        local = align([src[k][1] for k in si], [tgt[k][1] for k in ti])
        pairs.update({si[a]: ti[b] for a, b in local.items()})
    return pairs


def numbers(s):
    return sorted(re.sub(r"[.,\s ]", "", x) for x in re.findall(r"\d[\d.,  ]*\d|\d", s))


def mask(s):
    return re.sub(r"\d+", "#", s.lower())


def main(out, *dirs):
    """Directories given as --ref=DIR (documents already processed in an earlier round) only
    count for boilerplate detection; no candidates are proposed from them."""
    docs, ref_only = {}, set()
    for d in dirs:
        is_ref = d.startswith("--ref=")
        for f in sorted(Path(d[len("--ref="):] if is_ref else d).glob("*.txt")):
            docs[f.stem] = f.read_text()
            if is_ref:
                ref_only.add(f.stem)
    # Boilerplate: masked EN sentences seen in more than one document.
    seen = collections.Counter()
    per_doc = {}
    for ref, text in docs.items():
        sents = {l: [s for pid, p in paragraphs(text, l) for s in sentences(pid, p)] for l in LANGS}
        per_doc[ref] = sents
        for k in {mask(s) for _, s in sents["en"]}:
            seen[k] += 1
    rows, stats = [], collections.Counter()
    for ref, sents in per_doc.items():
        en = sents["en"]
        if ref in ref_only or not en or not sents["de"] or not sents["fr"]:
            continue
        a_de = align_doc(en, sents["de"])
        a_fr = align_doc(en, sents["fr"])
        for i, (pid, s) in enumerate(en):
            stats["en_sentences"] += 1
            if i not in a_de or i not in a_fr:
                stats["not_1to1"] += 1
                continue
            de, fr = sents["de"][a_de[i]], sents["fr"][a_fr[i]]
            words = len(s.split())
            reason = (
                "length" if not 12 <= words <= 45 else
                "boilerplate" if seen[mask(s)] > 1 else
                "anaphora" if ANAPHORA.match(s) else
                "quote" if s[:1] in "\"“'‘«" or re.search(r"\b(said|says|added)\b", s) else
                "no_final_punct" if not all(re.search(r"[.!?][\"”»’)]*$", x) for x in (s, de[1], fr[1])) else
                "url" if re.search(r"https?://|www\.|@", s) else ""
            )
            if reason:
                stats[reason] += 1
                continue
            rows.append({
                "release": ref, "k": i,
                "en_par": pid, "de_par": de[0], "fr_par": fr[0],
                "en": s, "de": de[1], "fr": fr[1],
                "prev_en": en[i - 1][1] if i else "",
                "numbers_match": numbers(s) == numbers(de[1]) == numbers(fr[1]),
            })
            stats["proposed"] += 1
    Path(out).write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n")
    print(dict(stats), "| documents:", len(per_doc))


if __name__ == "__main__":
    main(*sys.argv[1:])

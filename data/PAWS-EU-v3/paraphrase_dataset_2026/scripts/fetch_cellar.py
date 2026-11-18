"""Download EU documents (e.g. Commission communications) in EN/DE/FR from CELLAR, the
Publications Office's official API behind EUR-Lex, and write paragraph-numbered text files in
the same format as clean_ec.py.

Usage: python3 -I fetch_cellar.py RESOURCE_TYPE FROM_DATE TO_DATE out_dir [limit]
  e.g. python3 -I fetch_cellar.py COMMUNIC 2025-01-01 2026-11-01 cellar_txt 400
  Reference corpus (English only, 2023-2024): add [shard] reference, e.g.
  python3 -I fetch_cellar.py REPORT 2023-01-01 2025-01-01 ref_txt 5000 0/1 reference
"""
import json
import re
import subprocess
import sys
import time
from html.parser import HTMLParser
from pathlib import Path

SPARQL = "https://publications.europa.eu/webapi/rdf/sparql"
LANGS = {"en": "eng", "de": "deu", "fr": "fra"}
BODY = re.compile(r"^(Normal|Text\d|NumPar\d|li Text\d|Point\d|Bullet\d|li Point\d|ManualNumPar\d|oj-normal|coj-normal)$")
HEAD = re.compile(r"Heading|Titre|Title|oj-ti-|oj-doc-ti|coj-subtitle|coj-sum-title|coj-title")
# Court judgments: the "Legal context" section quotes earlier legislation verbatim, i.e. text
# from before 2025, so it is skipped up to the next top-level heading.
LEGAL_CONTEXT = re.compile(r"(Legal (context|framework|background)|Rechtlicher Rahmen|Rechtsrahmen|"
                           r"cadre juridique)", re.I)
STOP = {"en": {"the", "and", "of", "to", "is"}, "de": {"der", "die", "und", "das", "den"},
        "fr": {"le", "la", "les", "et", "des"}}


def curl(args):
    return subprocess.run(["curl", "-s", "-L", "-m", "90", "--retry", "3", "--retry-delay", "5"]
                          + args, capture_output=True, check=True).stdout.decode("utf-8", "replace")


def list_works(rtype, start, end, limit):
    # The arguments go into a SPARQL query: accept only the expected shapes.
    if not (re.fullmatch(r"[A-Z_]+", rtype) and re.fullmatch(r"\d{4}-\d{2}-\d{2}", start)
            and re.fullmatch(r"\d{4}-\d{2}-\d{2}", end)):
        sys.exit("expected RESOURCE_TYPE like COMMUNIC and dates like 2025-01-01")
    q = f"""PREFIX cdm: <http://publications.europa.eu/ontology/cdm#>
SELECT DISTINCT ?work ?date ?celex ?title WHERE {{
 ?work cdm:work_has_resource-type <http://publications.europa.eu/resource/authority/resource-type/{rtype}> .
 ?work cdm:work_date_document ?date .
 OPTIONAL {{ ?work cdm:resource_legal_id_celex ?celex }}
 OPTIONAL {{ ?e cdm:expression_belongs_to_work ?work ; cdm:expression_title ?title ;
            cdm:expression_uses_language <http://publications.europa.eu/resource/authority/language/ENG> }}
 FILTER(?date >= "{start}"^^xsd:date && ?date < "{end}"^^xsd:date) }} ORDER BY ?date LIMIT {limit}"""
    res = json.loads(curl(["-G", "--data-urlencode", f"query={q}", "--data-urlencode",
                           "format=application/sparql-results+json", SPARQL]))
    works = {}
    for b in res["results"]["bindings"]:
        w = b["work"]["value"]
        works.setdefault(w, {"work": w, "date": b["date"]["value"],
                             "celex": b.get("celex", {}).get("value", ""),
                             "title": b.get("title", {}).get("value", "")})
    return list(works.values())


VOID = {"br", "img", "hr", "meta", "link", "input", "col", "wbr"}


class Paras(HTMLParser):
    """Body paragraphs with their CSS class; footnote markers, notes and scripts are dropped."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.items, self._cls, self._buf = [], None, None
        self._depth = 0           # current element depth
        self._skip_at = None      # depth at which a skipped element started

    def handle_starttag(self, tag, attrs):
        if tag in VOID:
            if tag == "br" and self._buf is not None and self._skip_at is None:
                self._buf.append(" ")
            return
        self._depth += 1
        cls = dict(attrs).get("class", "") or ""
        if self._skip_at is None and (tag in ("script", "style") or "ootnote" in cls):
            self._skip_at = self._depth
            return
        if tag == "p" and self._buf is None and self._skip_at is None:
            self._cls, self._buf, self._p_at = cls, [], self._depth

    def handle_endtag(self, tag):
        if tag in VOID:
            return
        if self._skip_at is not None and self._depth == self._skip_at:
            self._skip_at = None
        elif tag == "p" and self._buf is not None and self._depth == self._p_at:
            text = re.sub(r"\s+", " ", "".join(self._buf).replace("\xa0", " ")).strip()
            if text:
                self.items.append((self._cls, text))
            self._buf = None
        self._depth -= 1

    def handle_data(self, data):
        if self._buf is not None and self._skip_at is None:
            self._buf.append(data)


def document_parts(work, code, max_parts=6):
    """All HTML parts (DOC_1, DOC_2, ...) of a work's expression in one language.

    Content negotiation redirects to one part; the others share its URL up to /DOC_n.
    Commission documents come as HTML, Official Journal acts only as XHTML."""
    m = None
    for accept in ("text/html", "application/xhtml+xml"):
        res = subprocess.run(["curl", "-s", "-L", "-m", "90", "--retry", "3", "--retry-delay", "5",
                              "-o", "/dev/null", "-w", "%{url_effective}", "-H", f"Accept: {accept}",
                              "-H", f"Accept-Language: {code}", work], capture_output=True, check=True)
        m = re.match(r"(.*/)DOC_\d+$", res.stdout.decode())
        if m:
            break
    if not m:
        return []
    parts = []
    for n in range(1, max_parts + 1):
        out = subprocess.run(["curl", "-s", "-m", "90", "--retry", "3", "--retry-delay", "5",
                              "-w", "\n%{http_code}", f"{m.group(1)}DOC_{n}"],
                             capture_output=True, check=True).stdout.decode("utf-8", "replace")
        body, _, code_ = out.rpartition("\n")
        if code_ != "200":
            break
        parts.append(body)
        time.sleep(0.2)
    return parts


def paragraphs(html):
    p = Paras()
    p.feed(html)
    out, skip = [], False
    for cls, text in p.items:
        if cls == "coj-sum-title-1":
            skip = bool(LEGAL_CONTEXT.search(text))
        if skip:
            continue
        if BODY.match(cls):
            out.append(("body", text))
        elif HEAD.search(cls):
            out.append(("heading", text))
    return out


def in_language(paras, lang):
    words = re.findall(r"[a-zäöüßéèêàâçîïôûù]+", " ".join(t for _, t in paras).lower())
    own = sum(w in STOP[lang] for w in words)
    eng = sum(w in STOP["en"] for w in words)
    return lang == "en" or own > eng


def write_doc(out, ref, work, title, parsed):
    """Write the paragraph-numbered text file read by align_ec.py and check_items.py."""
    blocks = [f"# RELEASE {ref}"]
    for lang in parsed:
        blocks.append(f"\n## {lang.upper()}  {work}\nTITLE: {title if lang == 'en' else ''}")
        for k, (kind, text) in enumerate(parsed[lang]):
            blocks.append(f"[{lang.upper()}-{k:02d}]{' (heading)' if kind == 'heading' else ''} {text}")
    (out / f"{ref}.txt").write_text("\n".join(blocks) + "\n")


def main(rtype, start, end, out_dir, limit="400", shard="0/1", mode="dataset"):
    """shard "i/n" processes every n-th work starting at i, so n processes can run in parallel.

    mode "reference": English only, documents of 2023-2024, to check later that dataset
    sentences do not already occur (numbers aside) in earlier editions of the same series."""
    ref_mode = mode == "reference"
    langs = {"en": "eng"} if ref_mode else LANGS
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    i, n = (int(x) for x in shard.split("/"))
    works = list_works(rtype, start, end, int(limit))[i::n]
    summary = []
    progress = out / f"progress_{rtype}_{i}.jsonl"
    done = {}
    if progress.exists():
        for l in progress.read_text().splitlines():
            r = json.loads(l)
            done[r["ref"]] = r
    for w in works:
        ref = (w["celex"] or w["work"].rsplit("/", 1)[1]).replace("(", "_").replace(")", "")
        if not re.fullmatch(r"[0-9A-Za-z_.-]+", ref):      # keeps file names safe
            continue
        # Only acts and documents adopted in 2025-2026 (CELEX 32025…, 52026…); corrigenda
        # (…R_01) and re-publications of older acts would bring back pre-2025 text. Court of
        # Justice judgments (CELEX 6<case year>CJ…) carry the year the case was lodged; the
        # SPARQL date filter already keeps only those delivered in 2025-2026. General Court
        # judgments and Advocate General opinions are rarely in all three languages: not fetched.
        allowed = r"[35]202[34]" if ref_mode else r"[35]202[56]|6\d{4}CJ\d"
        if not re.match(allowed, ref) or re.search(r"R_\d+$", ref):
            continue
        if re.match(r"52\d{3}AT", ref):                    # Advisory Committee opinions: boilerplate
            continue
        rec = {"ref": f"celex_{ref}", "date": w["date"], "title_rss": w["title"], "work": w["work"]}
        if rec["ref"] in done:                              # resume an interrupted run
            summary.append(done[rec["ref"]])
            continue
        parsed = {}
        try:
            for lang, code in langs.items():
                parsed[lang] = []
                for html in document_parts(w["work"], code):
                    parsed[lang] += paragraphs(html)
        except subprocess.CalledProcessError as e:
            print(rec["ref"], "SKIPPED after retries:", e.returncode, flush=True)
            continue
        rec["paragraphs"] = {l: len(p) for l, p in parsed.items()}
        rec["parallel"] = len({len(p) for p in parsed.values()}) == 1
        rec["human_trilingual"] = all(parsed[l] and in_language(parsed[l], l) for l in langs)
        summary.append(rec)
        if rec["human_trilingual"]:
            write_doc(out, rec["ref"], w["work"], w["title"], parsed)
        with open(progress, "a") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
        print(rec["ref"], rec["date"], rec["human_trilingual"], rec["parallel"], rec["paragraphs"],
              rec["title_rss"][:60], sep="\t", flush=True)
    (out / f"summary_{rtype}_{i}.json").write_text(json.dumps(summary, ensure_ascii=False, indent=1))
    print(f"\n{sum(r['human_trilingual'] for r in summary)}/{len(summary)} trilingual, "
          f"{sum(r['parallel'] for r in summary)} with identical paragraph structure")


if __name__ == "__main__":
    main(*sys.argv[1:])

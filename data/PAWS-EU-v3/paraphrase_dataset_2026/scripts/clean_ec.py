"""Turn Commission press-release PDFs into clean, paragraph-indexed text files.

Usage: python3 -I clean_ec.py raw_ec_dir out_dir ref [ref ...]
"""
import re
import subprocess
import sys
from pathlib import Path

LANGS = ["en", "de", "fr"]
DATE_LINE = re.compile(r"^(Brussels|Brüssel|Bruxelles|Luxembourg|Luxemburg|Strasbourg|Straßburg|[A-ZÀ-Ü][\w\- ]+),? (le )?\d{1,2}(er)?\.? ")
# Where the body ends: further-information blocks, quotes boxes are kept.
STOP = re.compile(r"^(For [Mm]ore [Ii]nformation|Weitere Informationen|Pour en savoir plus|"
                  r"Pour plus d'informations|Pour de plus amples informations|"
                  r"IP/\d\d/\d+|Press contacts|Pressekontakte|Contacts presse|"
                  r"Quote\(s\)|Zitat\(e\)|Citation\(s\))")
END_PUNCT = re.compile(r"[.!?:;\"”»“)]$")
BULLET = re.compile(r"^(•|–|-|\d+\.|[a-z]\))\s")


HEADER = re.compile(r"(Press\s*$|^release$|Pressemitteilung|Communiqué de presse|"
                    r"European Commission|Europäische Kommission|Commission européenne)")
CONJ = {"und", "oder", "sowie", "bzw.", "and", "or", "et", "ou", "ni"}


def lines_of(pdf):
    # -layout keeps end-of-line hyphens; the default mode silently merges "Online-|Plattform".
    text = subprocess.run(["pdftotext", "-layout", str(pdf), "-"],
                          capture_output=True).stdout.decode("utf-8")
    text = text.replace("\f", "\n").replace("\xa0", " ")
    return [l.strip() for l in text.split("\n")]


def join(lines):
    out = ""
    for l in lines:
        if not out:
            out = l
        elif out.endswith("-") and out[-2:-1].isalpha():
            # "Reservierungs-| und" keeps the space, "Online-|Plattform" does not.
            out += (" " if l.split()[0] in CONJ else "") + l
        else:
            out += " " + l
    return re.sub(r"\s+", " ", out).strip()


TRAILING_FUNCTION_WORD = re.compile(
    r"\b(de|du|des|d'|of|the|and|für|von|der|die|das|und|et|à|la|le|les|en|in|on|for|to|"
    r"with|mit|zu|zur|zum|über|sur|aux|au)$")


def merge_page_breaks(paras):
    """Re-join paragraphs (and headings) that a page or line break cut in two."""
    out = []
    for p in paras:
        prev = out[-1] if out else None
        if (prev and prev["kind"] == "body" and p["kind"] == "body"
                and not END_PUNCT.search(prev["text"]) and not BULLET.match(p["text"])):
            prev["text"] = join([prev["text"], p["text"]])
        elif (prev and prev["kind"] == "heading" and p["kind"] == "heading"
              and TRAILING_FUNCTION_WORD.search(prev["text"])):
            prev["text"] = join([prev["text"], p["text"]])
        else:
            out.append(p)
    return out


def clean(pdf):
    lines = lines_of(pdf)
    start = next(i for i, l in enumerate(lines) if DATE_LINE.match(l))
    title = join([l for l in lines[:start] if l and not HEADER.search(l)])
    body = []
    for l in lines[start + 1:]:
        if STOP.match(l.strip()):
            break
        if re.fullmatch(r"\s*\d+\s*", l):          # page numbers
            continue
        body.append(l.strip())
    width = sorted(len(l) for l in body if l)[int(0.9 * len([l for l in body if l]))] if body else 100
    paras, cur = [], []

    def flush(kind="body"):
        if cur:
            paras.append({"kind": kind, "text": join(cur)})
            cur.clear()

    for i, l in enumerate(body):
        nxt = next((x for x in body[i + 1:] if x), "")
        if not l:
            flush()
            continue
        if BULLET.match(l) and cur:
            flush()
        cur.append(l)
        short = len(l) < width - 15
        if END_PUNCT.search(l) and short:
            flush()
        elif (short and not END_PUNCT.search(l) and nxt[:1].isupper()
              and len(cur) <= 2 and len(join(cur)) < 130):
            flush("heading")
    flush()
    return title, merge_page_breaks(paras)


def main(raw_dir, out_dir, refs):
    raw, out = Path(raw_dir), Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    for ref in refs:
        blocks = [f"# RELEASE {ref}"]
        try:
            parsed = {lang: clean(raw / f"{ref}_{lang}.pdf") for lang in LANGS}
        except StopIteration:
            print(ref, "SKIPPED: no dateline found")
            continue
        for lang in LANGS:
            title, paras = parsed[lang]
            url = (f"https://ec.europa.eu/commission/presscorner/detail/{lang}/{ref}")
            blocks.append(f"\n## {lang.upper()}  {url}\nTITLE: {title}")
            for i, p in enumerate(paras):
                tag = " (heading)" if p["kind"] == "heading" else ""
                blocks.append(f"[{lang.upper()}-{i:02d}]{tag} {p['text']}")
        (out / f"{ref}.txt").write_text("\n".join(blocks) + "\n")
        print(ref, "written")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2], sys.argv[3:])

"""Download given source documents again, by reference, in the same text format as
fetch_cellar.py / clean_ec.py (e.g. to rebuild sources/ for the items of a release).

Usage: python3 -I fetch_refs.py items.jsonl out_dir
  Every distinct `release` of the items is fetched: celex_<CELEX> and celex_<CELLAR id> from
  CELLAR, ip_YY_N press releases as print PDFs from the Commission press corner (then cleaned
  with clean_ec.py). Documents already in out_dir are skipped.
"""
import json
import re
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import fetch_cellar as fc  # noqa: E402
from fetch_ec import LANGS as EC_LANGS, PDF  # noqa: E402


def main(items_file, out_dir):
    out = Path(out_dir)
    raw = out / "raw_pdf"
    raw.mkdir(parents=True, exist_ok=True)
    titles = {}
    for l in Path(items_file).read_text().splitlines():
        if l.strip():
            it = json.loads(l)
            titles.setdefault(it["release"], it.get("title_en", ""))
    press = []
    for ref, title in sorted(titles.items()):
        if not re.fullmatch(r"celex_[0-9A-Za-z_.-]+|ip_\d{2}_\d+", ref):   # keeps paths safe
            print("skipping unexpected reference", repr(ref))
            continue
        if (out / f"{ref}.txt").exists():
            continue
        if ref.startswith("ip_"):
            for lang in EC_LANGS:
                pdf = raw / f"{ref}_{lang}.pdf"
                if pdf.exists():
                    continue
                tmp = pdf.with_suffix(".part")
                url = PDF.format(lang=lang, ref=ref, REF=ref.upper(), LANG=lang.upper())
                if subprocess.run(["curl", "-s", "-L", "-m", "60", "--retry", "3", "--retry-delay", "5",
                                   "-o", str(tmp), url]).returncode == 0:
                    tmp.rename(pdf)
                else:
                    tmp.unlink(missing_ok=True)
                time.sleep(0.4)
            press.append(ref)
            continue
        ident = ref[len("celex_"):]
        kind = "cellar" if re.fullmatch(r"[0-9a-f-]{36}", ident) else "celex"
        if kind == "celex":                 # file names use _01 for the CELEX suffix (01)
            ident = re.sub(r"_(\d+)$", r"%28\1%29", ident)
        work = f"http://publications.europa.eu/resource/{kind}/{ident}"
        try:
            parsed = {l: [p for html in fc.document_parts(work, code) for p in fc.paragraphs(html)]
                      for l, code in fc.LANGS.items()}
        except subprocess.CalledProcessError as e:
            print(ref, "failed:", e.returncode, flush=True)
            continue
        fc.write_doc(out, ref, work, title, parsed)
        print(ref, {l: len(p) for l, p in parsed.items()}, flush=True)
    if press:
        subprocess.run([sys.executable, "-I", str(Path(__file__).parent / "clean_ec.py"),
                        str(raw), str(out), *press], check=True)


if __name__ == "__main__":
    main(*sys.argv[1:3])

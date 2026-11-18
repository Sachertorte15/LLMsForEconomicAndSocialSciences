"""Download European Commission press releases (IP) as print PDFs in EN/DE/FR,
convert them to text, and flag machine-translated (eTranslation) versions.

Usage: python3 -I fetch_ec.py rss_ip.xml out_dir
"""
import json
import re
import subprocess
import sys
import time
import xml.etree.ElementTree as ET
from email.utils import parsedate_to_datetime
from pathlib import Path

LANGS = ["en", "de", "fr"]
PDF = ("https://ec.europa.eu/commission/presscorner/api/files/document/print/"
       "{lang}/{ref}/{REF}_{LANG}.pdf")
# Disclaimers the Commission prints on eTranslation output.
MT_MARKERS = {
    "de": "maschinelle Übersetzung",
    "fr": "traduction automatique",
    "en": "machine translation",
}


STOP = {
    "en": {"the", "and", "of", "to", "is", "will", "on", "for", "with", "that"},
    "de": {"der", "die", "und", "das", "den", "von", "mit", "für", "ist", "wird"},
    "fr": {"le", "la", "les", "et", "des", "du", "est", "pour", "une", "dans"},
}


def stop_ratio(text, lang):
    words = re.findall(r"[a-zäöüßéèêàâçîïôûù]+", text.lower())
    return sum(w in STOP[lang] for w in words) / max(len(words), 1)


def main(rss_file, out_dir):
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    items = ET.parse(rss_file).getroot().findall("./channel/item")
    summary = []
    for it in items:
        ref = it.findtext("link").rsplit("/", 1)[-1]          # e.g. ip_26_2303
        if not re.fullmatch(r"[a-z]+_\d{2}_\d+", ref):        # also keeps file names safe
            print("skipping unexpected reference", repr(ref))
            continue
        rec = {"ref": ref, "title_rss": it.findtext("title"),
               "date": parsedate_to_datetime(it.findtext("pubDate")).date().isoformat()}
        for lang in LANGS:
            pdf = out / f"{ref}_{lang}.pdf"
            url = PDF.format(lang=lang, ref=ref, REF=ref.upper(), LANG=lang.upper())
            if not pdf.exists():
                tmp = pdf.with_suffix(".part")          # never leave a truncated PDF behind
                res = subprocess.run(["curl", "-s", "-L", "-m", "60", "--retry", "3",
                                      "--retry-delay", "5", "-o", str(tmp), url])
                if res.returncode == 0:
                    tmp.rename(pdf)
                else:
                    tmp.unlink(missing_ok=True)
                    print(ref, lang, "download failed, curl exit", res.returncode, flush=True)
                time.sleep(0.4)
            if not pdf.exists():
                rec[lang] = {"url": url, "chars": 0, "machine_translated": False, "in_language": False}
                continue
            text = subprocess.run(["pdftotext", "-layout", str(pdf), "-"],
                                  capture_output=True).stdout.decode("utf-8", "replace")
            (out / f"{ref}_{lang}.txt").write_text(text)
            head = re.sub(r"\s+", " ", text[:1500])
            rec[lang] = {"url": url, "chars": len(text),
                         "machine_translated": MT_MARKERS[lang] in head,
                         # Untranslated versions are served as the English text, without notice.
                         "in_language": stop_ratio(text, lang) > stop_ratio(text, "en") or lang == "en"}
        rec["human_trilingual"] = all(rec[l]["chars"] > 500 and not rec[l]["machine_translated"]
                                      and rec[l]["in_language"] for l in LANGS)
        summary.append(rec)
        print(ref, rec["date"], rec["human_trilingual"],
              *[("MT" if rec[l]["machine_translated"] else "HT") for l in LANGS],
              rec["title_rss"][:70], sep="\t", flush=True)
    (out / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=1))
    n = sum(r["human_trilingual"] for r in summary)
    print(f"\n{n}/{len(summary)} releases with human EN/DE/FR versions")


if __name__ == "__main__":
    main(*sys.argv[1:3])

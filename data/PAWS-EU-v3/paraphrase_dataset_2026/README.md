# PAWS-EU — a contamination-free EN/DE/FR paraphrase-identification set

Built for our project *Language Bias in Large Language Models* (IS 617 LLMs4ESS, Mannheim) to
replace PAWS-X (2019), which may be in the models' training data. Every source sentence comes
from an official EU document published in 2025–2026, after the release of the models we test
(all published in 2024).

**Version 3:** 615 items from 435 EU documents (15 Jan 2025 – 3 Nov 2026) → 3,690 sentence
pairs (1,230 per language, half label 1, half label 0). Same format as v1.1 and v2: only the
files change, not the columns. Item ids are stable across versions; ids that were removed
(e.g. PX26-161, PX26-206 from v2, see "Contamination checks") are simply missing.

| Source | Items |
|---|---|
| Commission communications and reports (COM documents) | 267 |
| Commission press corner (press releases, Q&A, statements) | 166 |
| Court of Justice judgments | 56 |
| EU legal acts (regulations, directives, delegated acts) | 53 |
| Recommendations (e.g. Council country-specific recommendations) | 45 |
| Commission legislative proposals | 18 |
| Other (EESC / Committee of the Regions / ECB opinions, Parliament, other EU bodies) | 10 |

## Files

| File | What it is |
|---|---|
| `pairs.csv` | **Ready for the experiments.** One row per sentence pair: `sentence1`, `sentence2`, `label` (1 = paraphrase, 0 = not), `lang`, plus `item_id`, `swap_type`, `implausible_flag`, `source_type`, `date`. |
| `items.csv` / `items.jsonl` | One row per item with all three languages: original, swapped sentence, paraphrase, sources, review notes. |
| `validation/validation_EN.xlsx`, `_DE`, `_FR` | One file per validator (yellow columns to fill in). |
| `scripts/merge_validation.py` | Merges the filled files → `items_validated.csv`, `pairs_validated.csv` and rejection rates. |
| `GUIDELINES.md`, `REVIEW.md` | The selection, swap and review rules every item follows. |
| `sources/` | Cleaned, paragraph-numbered text of the 435 source documents. |
| `scripts/` | Download, cleaning, alignment, checking and build scripts. |

## How a pair is built

Each item is one official sentence that exists, with exactly the same content, in English,
German and French. For each language there are three sentences:

* **original** — verbatim official text;
* **swapped** — two words or phrases exchanged so that the meaning changes, as in PAWS
  (*"The Council asked the Commission…"* → *"The Commission asked the Council…"*);
* **paraphrase** — the original reworded with exactly the same meaning.

Pairs: (original, paraphrase) → label 1; (swapped, paraphrase) → label 0. Both pairs of an item
share the paraphrase, so the only difference between them is the swap. The order of the two
sentences in each pair is shuffled. Because items are parallel, every language is tested on
the same content, so languages and prompt conditions can be compared on the same items
(paired tests such as McNemar).

As in PAWS, word overlap does not give the label away: the two sentences of a pair share on
average the same proportion of words whether they are paraphrases or not (EN 0.602 vs 0.601,
DE 0.490 vs 0.482, FR 0.570 vs 0.565, word-set Jaccard). A model has to understand who does
what to whom.

Swap types: numbers 172, nouns 142, agent/patient roles 120, named entities 124, modifiers 45,
other 12.

## How the items were selected

1. **Documents.** Official EU documents from 2025–2026 with **human** translations into German
   and French, downloaded from the Commission press corner and from CELLAR (the Publications
   Office API behind EUR-Lex). Machine-translated versions (the Commission marks them) and
   untranslated ones were dropped, and so were very repetitive document types (State aid
   approvals, Advisory Committee opinions…). In Court judgments the "Legal context" section,
   which quotes older legislation word for word, was skipped.
2. **Sentences.** Kept only if: copied word for word; same content in all three languages
   (nothing added or dropped); understandable on its own; 12–45 English words; not a quote,
   list item, legal boilerplate or a sentence with a typo; and offering a swap that really
   changes the meaning. At most 4 items per document.
3. **Swaps.** Same swap in all three languages, only the two phrases move (plus grammar such as
   articles or case); the swapped sentence must not contradict itself or well-known facts, so a
   model cannot spot it without comparing the two sentences.
4. **Checks.** A script verifies every sentence character by character against the source
   (re-run on freshly downloaded documents for this release: 0 errors), plus length,
   duplicates and numbers across languages. A second, independent model reviewed every item
   and rejected about a third. Near-duplicates across documents (e.g. a proposal and the act
   adopted from it) were removed.

Funnel (2025–2026 CELLAR rounds of v2 and v3): 98,754 aligned EN/DE/FR sentences → 32,478
candidates after automatic filters → 1,493 kept by screening → 777 items built → 501 passed
review → 493 after de-duplication → 480 after the earlier-edition check.

Models: Claude Opus 5.5 (Anthropic) applied the rules, built the swaps and wrote the paraphrases;
an independent Claude Opus instance reviewed the items, and Claude Sonnet screened the
candidates and checked every paraphrase (16 of 1,884 corrected, none rejected). **Do not test
Claude models on this data.** Gemma and other model families are fine.

## Contamination checks

* **Earlier editions.** Yearly report series reuse last year's sentences with new figures. We
  downloaded 1,489 EU documents from 2023–2024 (reports, communications, recommendations,
  proposals and legal acts; 549,593 English sentences) and compared every item with them after
  masking numbers. 13 items repeating an earlier sentence apart from numbers, dates or names
  (similarity ≥ 0.75, plus one legal formula checked by hand) were removed, e.g. *"In 2024, 67
  measures were adopted under the regulatory procedure with scrutiny…"* (same sentence in
  COM(2024)465 with 2023 figures).
* **Web search.** Two random samples of 30 sentences (v2 and v3 items) were searched verbatim
  on the web: one pre-2025 copy was found (the item above, already caught by the check above),
  none in the other 59. A web search cannot prove absence.
* Not covered: press releases were not compared with 2023–2024 press releases, and documents
  from before 2023 were not used as reference.

## Validation (no shared drive needed)

The validation files contain a random sample of 150 items (the same items in the three files).

1. Each validator fills in the yellow columns of their file: Q1 (DE/FR: same content as the
   English?), Q2 (swapped sentence grammatical?), Q3 (meaning clearly different?), Q4 (paraphrase
   correct?), Verdict (OK / Reject), and optionally a corrected swapped sentence or paraphrase.
2. Send the file back (WhatsApp is fine) and put the three files in `validation/`.
3. Run `python3 scripts/merge_validation.py items.csv validation/validation_EN.xlsx validation/validation_DE.xlsx validation/validation_FR.xlsx`
   and use `pairs_validated.csv` for the final runs; report the rejection rates it prints.

## Limitations to report

* **implausible_flag**: 220 items (36%) where the swap gives a slightly odd sentence, mostly
  reversed institutional roles in legal and policy texts ("the Member States shall inform the
  Commission" → "the Commission shall inform the Member States"). A model could use
  plausibility as a shortcut: report results with and without them (`implausible_flag`).
* Only EU institutional language (formal, policy, economy and legal topics).
* Requiring the same content in all three languages favours sentences that translate
  literally, probably easier ones. Most German and French versions are translations of English
  originals, which might favour English (Court judgments are usually drafted in French).
* Swaps and paraphrases come from one model family; human validation is the final check.
* Size: ±2.8 points 95% confidence interval on accuracy at 1,230 pairs per language (paired
  comparisons on the same items are more precise than that).

## Source and licence

Documents © European Union, 2025–2026 (European Commission press corner; EUR-Lex / CELLAR;
Court of Justice of the European Union). Reuse is authorised provided the source is
acknowledged (Commission Decision 2011/833/EU). The swapped sentences and paraphrases are our
own derived work. Keep API keys in environment variables or a git-ignored `.env`, never in the
code or the CSV files.

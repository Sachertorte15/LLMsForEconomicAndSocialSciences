# LLMsForEconomicAndSocialSciences — Multilingual Paraphrase Detection

This repository contains the data, experiment notebooks/scripts, post-processing and analysis utilities, and error validation outputs for multilingual paraphrase detection experiments on **PAWS-EU** across English (`en`), German (`de`), and French (`fr`).

---

## Repository Structure

Based on the project workspace (`LLMsForEconomicAndSocialSciences`):

```text
LLMsForEconomicAndSocialSciences/
├── backup_before_id_removal_20261207_112859/   # Timestamped backup snapshot prior to ID cleanup/updates
├── data/
│   └── items.jsonl                               # Multilingual PAWS-EU dataset (EN, DE, FR original, swapped & paraphrase variants + metadata)
├── results/
│   ├── analysis/
│   │   ├── non_quantized/
│   │   │   ├── gemma/                          # Analysis outputs for unquantized Gemma runs
│   │   │   ├── mistral/                        # Analysis outputs for unquantized Mistral runs
│   │   │   └── qwen/                           # Analysis outputs for unquantized Qwen runs
│   │   ├── quantized/
│   │   │   ├── gemma/                          # Analysis outputs for quantized Gemma runs
│   │   │   ├── mistral/                        # Analysis outputs for quantized Mistral runs
│   │   │   └── qwen/                           # Analysis outputs for quantized Qwen runs
│   │   ├── jaccard_similarities_per_item.csv   # Per-item lexical word-set Jaccard similarity scores across EN, DE, FR
│   │   ├── jaccard_similarities_summary.json   # Aggregated mean, median, SD, min, max, and positive/negative overlap gaps
│   │   ├── validation_cot_unquantized_50_errors_de_de.csv   # Manual CoT error validation sample (DE x DE)
│   │   ├── validation_cot_unquantized_50_errors_en_en.csv   # Manual CoT error validation sample (EN x EN)
│   │   └── validation_cot_unquantized_50_errors_fr_fr.csv   # Manual CoT error validation sample (FR x FR)
│   ├── experiment_results/                     # Raw/organized experiment JSON outputs per quantization & model
│   └── drive-download-20261130T233359Z-1-001.zip # Archive export of experiment results
├── analysis.py                                 # Subset & swap-type metric evaluation + truncated CoT label recovery
├── cot_validation_extraction.py                # Random error sampling from unquantized CoT runs for manual review
├── delete_items.py                             # Dataset filtering / item removal helper script
├── experiments_google_colab.ipynb              # Colab experiment notebook (unquantized, target-lang few-shot & 4-bit runs)
├── jaccard.py                                  # Word-set Jaccard similarity computation across languages & pair types
├── README.md                                   # Project documentation
└── run.sh                                      # SLURM batch job script for cluster execution (e.g., bwUniCluster)
```

---

## Models, Languages & Prompting Strategies

### Evaluated Models
* **Unquantized (`bfloat16`):**
  * `mistralai/Mistral-Nemo-Instruct-2407`
  * `Qwen/Qwen2.5-7B-Instruct`
  * `google/gemma-2-9b-it`
* **4-Bit Quantized (`bnb-4bit`):**
  * `unsloth/Mistral-Nemo-Instruct-2407-bnb-4bit`
  * `unsloth/Qwen2.5-7B-Instruct-bnb-4bit`
  * `unsloth/gemma-2-9b-it-bnb-4bit`

### Language Combinations
* **Monolingual & Cross-Lingual Standard Settings:**
  * `EN` prompt $\times$ `EN` data
  * `EN` prompt $\times$ `DE` data
  * `EN` prompt $\times$ `FR` data
  * `DE` prompt $\times$ `DE` data
  * `FR` prompt $\times$ `FR` data
* **Target-Language Few-Shot Setting:**
  * `EN` prompt $\times$ `DE` / `FR` data with few-shot demonstrations provided in the target language (`dataset_lang`).

### Prompting Strategies
* `zero_shot` — Direct binary classification using token logits (`Yes`/`No`, `Ja`/`Nein`, `Oui`/`Non`).
* `few_shot` — In-context learning with 4 demonstration pairs (`Example 1`–`Example 4`) followed by the target pair.
* `cot` — Step-by-step reasoning inside `<scratchpad>...</scratchpad>` tags with a `LogitsProcessor` (`BatchedForceLabelAfterScratchpad`) constraining label generation after `</scratchpad>`.

---

## Dataset (`data/items.jsonl`)

Each line in `data/items.jsonl` represents a multilingual item with EU source metadata (`id`, `release`, `source_type`, `date`, `title_en`, `url_en`, `url_de`, `url_fr`), linguistic annotations (`swap_type`, `implausible_flag`, `blind_detected`, `swap_*`, `*_par`, `ai_review`, `para_review`, `qa_warnings`), and sentence variants across `en`, `de`, and `fr`:
* **Positive pair (`1` / Paraphrase):** `<lang>` (original) vs. `<lang>_para` (paraphrase).
* **Negative pair (`0` / Non-paraphrase):** `<lang>_swapped` (word/phrase swap) vs. `<lang>_para` (paraphrase).

---

## Scripts & Notebooks Overview

### 1. Experiment Execution (`experiments_google_colab.ipynb` & `run.sh`)
* Runs batched inference across models, strategies, and language combinations, saving structured JSON files containing metadata, aggregated metrics (`Accuracy`, `Precision`, `Recall`, `F1_Score`), and per-pair predictions.
* `run.sh` provides a SLURM template (`#SBATCH` directives, module loading, virtual environment activation, and job execution) for running experiments on an HPC cluster such as the bwUniCluster.

### 2. Subset & Swap-Type Analysis (`analysis.py`)
* Scans `results/experiment_results/<quantization>/<model>/` and writes `analysis_summary.json` and `analysis_metrics.csv` to `results/analysis/<quantization>/<model>/`.
* Evaluates each `(model, strategy, prompt_lang, dataset_lang)` run across:
  1. **Complete dataset** (`1_complete_dataset`)
  2. **`blind_detected` split** (`2_only_blind_detected` vs. `2_without_blind_detected`)
  3. **Label polarity** (`3_positive_labels_only` vs. `3_negative_labels_only`)
  4. **Swap strategy on negative pairs** (`4_neg_swap_<swap_type>`)
* Recovers truncated single-token CoT labels after `</scratchpad>` (e.g., `'Ne'` $\rightarrow$ `'nein'` in German, `'O'` $\rightarrow$ `'oui'` in French).

### 3. CoT Error Validation Extraction (`cot_validation_extraction.py`)
* Samples up to 50 incorrect predictions per model (`gemma`, `mistral`, `qwen`) in the `ENxEN`, `DExDE`, and `FRxFR` unquantized CoT runs.
* Reconstructs `sentence_1` and `sentence_2` from `data/items.jsonl`, extracts `<scratchpad>` reasoning, and saves semicolon-delimited CSV files (`validation_cot_unquantized_50_errors_<lang>_<lang>.csv`) under `results/` with empty columns (`validation_error_category`, `validation_notes`) for manual error annotation.

### 4. Lexical Overlap Analysis (`jaccard.py`)
* Computes word-set Jaccard similarity $J(A, B) = \frac{|A \cap B|}{|A \cup B|}$ (lowercased `\w+` word tokens) for positive (`original` vs. `paraphrase`) and negative (`swapped` vs. `paraphrase`) pairs across `en`, `de`, and `fr`.
* Exports per-item scores to `results/analysis/jaccard_similarities_per_item.csv` and summary statistics to `results/analysis/jaccard_similarities_summary.json`.

### 5. Dataset Maintenance (`delete_items.py` & `backup_before_id_removal_20261207_112859/`)
* Supports dataset filtering/item removal workflows while preserving timestamped backups in `backup_before_id_removal_20261207_112859/`.

---

## Typical Workflow

1. **Prepare data & environment:** Place `items.jsonl` in `data/` and install dependencies (`torch`, `transformers`, `accelerate`, `bitsandbytes`, `scikit-learn`, `tqdm`, `huggingface_hub`) in your Python environment.
2. **Run experiments:** Execute `experiments_google_colab.ipynb` (in Colab) or submit `run.sh` via `sbatch run.sh` on the cluster, placing model result JSONs under `results/experiment_results/<quantization>/<model>/`.
3. **Compute lexical & error analyses:** Run `jaccard.py`, `analysis.py`, and `cot_validation_extraction.py` to generate summary CSV/JSON files and manual CoT validation sheets under `results/`.

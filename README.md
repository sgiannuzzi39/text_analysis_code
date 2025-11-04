# Text Analysis Paper Coding Pipeline

This project compares two sets of articles — **AI-Assisted** and **Regular** — and generates a complete local website with visualizations for word frequencies, part-of-speech (POS) distributions, punctuation, sentence lengths, **perplexity**, and **Moving-Average Type-Token Ratio (MATTR)**.

---

## How to Run the Pipeline

### 1. Process New AI-Assisted HTMLs

If you’ve saved new HTML articles that mention AI assistance, run:

```bash
python /Users/sofiagiannuzzi/Desktop/text_analysis_code/convert_saved_ai_htmls_to_index_with_byline.py \
  --in /Users/sofiagiannuzzi/Desktop/text_analysis_code/AI_assisted_HTML \
  --out /Users/sofiagiannuzzi/Desktop/text_analysis_code/output
```
This converts HTML files into .txt files and updates ai_articles_index.csv.

### 2. Generate Core Analysis CSVs
From the analysis folder:

```bash
cd /Users/sofiagiannuzzi/Desktop/text_analysis_code/analysis
python3 generate_all_csvs.py
```
This script:

- Reads all .txt files in output/AI-Assisted/ and output/regular_articles/

- Produces the following CSVs:

| File | Description |
|------|--------------|
| `ai_freqs.csv` | Word frequencies for AI corpus |
| `reg_freqs.csv` | Word frequencies for Regular corpus |
| `corpora_word_comparison.csv` | Combined token frequency comparison |
| `pos_compare.csv` | POS tag comparison (counts & proportions) |
| `punctuation_compare.csv` | Punctuation usage comparison |
| `sentence_length_stats.csv` | Mean/median sentence lengths |
| `sentence_length_distribution.csv` | Sentence-length histogram bins |

### 3. Compute Perplexity and MATTR Metrics

To calculate document-level lexical diversity and perplexity, run:

```bash
python3 /Users/sofiagiannuzzi/Desktop/text_analysis_code/analysis/generate_metrics.py
```
This script:

- Computes per-document Moving-Average Type-Token Ratio (MATTR) and perplexity

- Averages results across documents (reducing corpus-size bias)

- Produces:

| File | Description |
|------|--------------|
| `perplexity_ttr_perdoc.csv` | Per-document perplexity and diversity (MATTR) metrics |
| `perplexity_ttr_summary.csv` | Summary metrics for both corpora |


### 4. Compute Full Per-Document MATTR and Examples
For richer statistics (sentence length, punctuation density, and MATTR examples):

```bash
python3 /Users/sofiagiannuzzi/Desktop/text_analysis_code/analysis/analyze_all_with_index.py
```
This script:

- Recursively scans both corpora (including subfolders)

- Builds perdoc_tokens.csv (tokenized text per document)

- Computes MATTR (window size = 50 by default)

- Computes per-document punctuation and average sentence length

- Merges perplexity, MATTR, and stats into perdoc_summary.csv

- Exports representative examples (perdoc_examples.md) showing low/high/median MATTR & perplexity

### 5. Launch the Visualization Site

From the analysis folder, start a local web server:

```bash
python3 -m http.server 8000
```
Then open your browser to:

 http://localhost:8000/

You’ll see interactive visualizations for:

- Corpus summaries (files, tokens, vocab, publications, avg MATTR & perplexity)

- Word frequencies (top tokens, filtered for readability)

- POS distributions

- Punctuation usage (e.g., em dash rates per 1,000 tokens)

- Sentence length distributions

- Per-document perplexity & MATTR histograms

### 6. Regenerate Data When Files Change

If you add or edit .txt files, re-run:

```bash
python3 generate_all_csvs.py
python3 generate_metrics.py
```
Then refresh the website (Shift + Refresh) to update the visuals.

About MATTR:
- MATTR (Moving-Average Type-Token Ratio) measures lexical diversity in a way that corrects for text length.

- Instead of computing unique words ÷ total words (TTR), MATTR slides a window (default = 50 tokens) through the text calculating average TTR across all windows.

- This makes comparisons between corpora of unequal size (like AI vs. Regular) much more reliable.

Dependencies
Install all required packages:

```bash
pip install beautifulsoup4 python-dateutil nltk plotly papaparse pandas langdetect
```
NLTK will automatically download required models for POS tagging if needed.

## Output Overview

| File | Purpose |
|------|----------|
| `ai_freqs.csv` | Word frequencies (AI corpus) |
| `reg_freqs.csv` | Word frequencies (Regular corpus) |
| `corpora_word_comparison.csv` | Combined token frequency comparison |
| `pos_compare.csv` | POS tag comparison |
| `punctuation_compare.csv` | Punctuation usage comparison |
| `sentence_length_stats.csv` | Mean & median sentence lengths |
| `sentence_length_distribution.csv` | Sentence-length bins |
| `perdoc_tokens.csv` | Tokenized text used for MATTR calculation |
| `perdoc_mattr.csv` | Per-document MATTR values |
| `perplexity_ttr_perdoc.csv` | Per-document perplexity (legacy) |
| `perplexity_ttr_summary.csv` | Summary of perplexity & diversity |
| `perdoc_summary.csv` | Combined MATTR, perplexity, and sentence stats |
| `perdoc_examples.md` | Sample excerpts showing extreme and median cases |


Author: Sofia Giannuzzi
Last updated: November 2025
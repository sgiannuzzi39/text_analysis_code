# Text Analysis Pipeline

This project processes two corpora — **AI-Assisted** and **Regular** articles — and produces
a complete local website with visualizations for frequencies, POS, punctuation, sentence lengths,
perplexity, and TTR.

---

## Folder structure
text_analysis_code/
│
├── AI_assisted_HTML/ # Saved HTML files to process
├── output/
│ ├── AI-Assisted/ # Generated AI-assisted text files
│ ├── regular_articles/ # Generated regular-article text files
│ ├── ai_articles_index.csv # Index for AI-assisted files
│ └── regular_articles_index_cleaned.csv
│
└── analysis/
├── generate_all_csvs.py # Creates frequency, POS, punctuation, sentence-length CSVs
├── generate_metrics.py # Creates TTR & perplexity metrics + corpus summaries
├── index.html # Interactive visualization site
└── README.md # ← you are here

yaml
Copy code

---

## How to run everything

### 1. Process new AI-assisted HTMLs (optional)
If you have new manually-saved HTMLs that mention AI assistance:

```bash
python /Users/sofiagiannuzzi/Desktop/text_analysis_code/convert_saved_ai_htmls_to_index_with_byline.py \
  --in /Users/sofiagiannuzzi/Desktop/text_analysis_code/AI_assisted_HTML \
  --out /Users/sofiagiannuzzi/Desktop/text_analysis_code/output
This converts HTML files to .txt and updates ai_articles_index.csv.

2. Generate analysis CSVs
From the analysis folder:

bash
Copy code
cd /Users/sofiagiannuzzi/Desktop/text_analysis_code/analysis
python3 generate_all_csvs.py
This script:

Reads all .txt files in output/AI-Assisted and output/regular_articles

Produces:

ai_freqs.csv

reg_freqs.csv

corpora_word_comparison.csv

pos_compare.csv

punctuation_compare.csv

sentence_length_stats.csv

sentence_length_distribution.csv

3. Compute Perplexity and TTR metrics
Run:

bash
Copy code
python3 /Users/sofiagiannuzzi/Desktop/text_analysis_code/analysis/generate_metrics.py
This script:

Computes per-document Type-Token Ratio (TTR) and perplexity

Averages results across documents (so corpora sizes don’t bias results)

Produces:

perplexity_ttr_perdoc.csv

perplexity_ttr_summary.csv

4. Launch the visualization site
Still inside the analysis folder, start a simple local server:

bash
Copy code
python3 -m http.server 8000
Then open your browser to:

http://localhost:8000/

You’ll see:

Clean corpora overview cards (files, tokens, vocab, publications, avg TTR & perplexity)

Word frequency clouds and bar charts (excludes noise words)

POS distributions

Punctuation usage (focus on em dashes)

Sentence-length charts

Perplexity & TTR histograms

5. Regenerating data
Whenever you add or change text files:

Re-run:

bash
Copy code
python3 generate_all_csvs.py
Then:

bash
Copy code
python3 generate_metrics.py
Reload your browser (Shift + Refresh).

🧩 Dependencies
Make sure your virtual environment includes:

bash
Copy code
pip install beautifulsoup4 python-dateutil nltk plotly papaparse
For POS tagging, NLTK will auto-download models as needed.

🗂 Output overview
File	Purpose
ai_freqs.csv	Word frequencies for AI corpus
reg_freqs.csv	Word frequencies for Regular corpus
corpora_word_comparison.csv	Combined token frequency comparison
pos_compare.csv	POS tag comparison (counts and proportions)
punctuation_compare.csv	Punctuation usage comparison
sentence_length_stats.csv	Mean/median sentence lengths
sentence_length_distribution.csv	Sentence length histogram bins
perplexity_ttr_perdoc.csv	Per-document perplexity & TTR
perplexity_ttr_summary.csv	Summary metrics for both corpora

Author: Sofia Giannuzzi
Last updated: November 2025
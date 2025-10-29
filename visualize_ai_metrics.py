#!/usr/bin/env python3
"""
visualize_ai_metrics.py

Load ai_text_metrics.csv (created by collect_ai_metrics.py) and produce visual comparisons
between "AI-Assisted" and "regular" publications.

Outputs (saved in OUTPUT_BASE/visualizations):
 - hist_log_perplexity_regular.png
 - hist_log_perplexity_ai.png
 - box_ttr.png
 - box_avg_sentence_len.png
 - scatter_avg_sent_vs_ttr.png
 - box_repeated_bigram_ratio.png
 - grouped_summary.csv

Also prints a small grouped summary to stdout.

Usage:
    python visualize_ai_metrics.py
"""

import os
import math
import pandas as pd
import matplotlib.pyplot as plt

# ---------- Configuration ----------
OUTPUT_BASE = os.path.join(os.path.expanduser("~"), "Desktop", "text_analysis_code", "output")
CSV_PATH = os.path.join(OUTPUT_BASE, "ai_text_metrics.csv")
VIS_DIR = os.path.join(OUTPUT_BASE, "visualizations")
os.makedirs(VIS_DIR, exist_ok=True)

# ---------- Helpers ----------
def safe_read_csv(path):
    if not os.path.exists(path):
        raise FileNotFoundError(f"CSV not found at: {path}\nRun collect_ai_metrics.py first to create it.")
    return pd.read_csv(path)

def ensure_publication_column(df):
    if "publication" not in df.columns:
        # infer from path
        if "path" in df.columns:
            df["publication"] = df["path"].apply(
                lambda p: "AI-Assisted" if "AI-Assisted" in str(p) else "regular"
            )
        else:
            df["publication"] = "regular"
    df["publication"] = df["publication"].fillna("regular").astype(str)
    return df

# ---------- Load data ----------
df = safe_read_csv(CSV_PATH)

# convert numeric columns
numeric_cols = [
    "word_count", "token_count", "avg_sentence_len", "ttr",
    "repeated_bigram_ratio", "token_repetition_rate",
    "punctuation_excess", "hedge_ratio", "perplexity"
]
for c in numeric_cols:
    if c in df.columns:
        df[c] = pd.to_numeric(df[c], errors="coerce")

df = ensure_publication_column(df)

# derive log perplexity (safe)
df["log_perplexity"] = df["perplexity"].apply(lambda x: math.log(x) if pd.notnull(x) and x>0 else float("nan"))

ai_df = df[df["publication"] == "AI-Assisted"]
reg_df = df[df["publication"] != "AI-Assisted"]

# ---------- Plot 1: Histogram - log(perplexity) for regular ----------
plt.figure(figsize=(8,5))
data = reg_df["log_perplexity"].dropna()
if len(data) == 0:
    print("No regular log(perplexity) values found to plot.")
else:
    plt.hist(data, bins=30)
    plt.title("Regular texts — log(perplexity) distribution")
    plt.xlabel("log(perplexity)")
    plt.ylabel("Count")
    out = os.path.join(VIS_DIR, "hist_log_perplexity_regular.png")
    plt.tight_layout()
    plt.savefig(out)
    print("Saved:", out)
plt.close()

# ---------- Plot 2: Histogram - log(perplexity) for AI-Assisted ----------
plt.figure(figsize=(8,5))
data = ai_df["log_perplexity"].dropna()
if len(data) == 0:
    print("No AI-Assisted log(perplexity) values found to plot.")
else:
    plt.hist(data, bins=30)
    plt.title("AI-Assisted texts — log(perplexity) distribution")
    plt.xlabel("log(perplexity)")
    plt.ylabel("Count")
    out = os.path.join(VIS_DIR, "hist_log_perplexity_ai.png")
    plt.tight_layout()
    plt.savefig(out)
    print("Saved:", out)
plt.close()

# ---------- Plot 3: Boxplot - TTR ----------
plt.figure(figsize=(6,5))
ttr_reg = reg_df["ttr"].dropna()
ttr_ai = ai_df["ttr"].dropna()
if len(ttr_reg) + len(ttr_ai) == 0:
    print("No TTR values available for boxplot.")
else:
    plt.boxplot([ttr_reg, ttr_ai], labels=["regular","AI-Assisted"])
    plt.title("Type-Token Ratio (TTR) by group")
    plt.ylabel("TTR")
    out = os.path.join(VIS_DIR, "box_ttr.png")
    plt.tight_layout()
    plt.savefig(out)
    print("Saved:", out)
plt.close()

# ---------- Plot 4: Boxplot - Average sentence length ----------
plt.figure(figsize=(6,5))
asl_reg = reg_df["avg_sentence_len"].dropna()
asl_ai = ai_df["avg_sentence_len"].dropna()
if len(asl_reg) + len(asl_ai) == 0:
    print("No avg_sentence_len values available for boxplot.")
else:
    plt.boxplot([asl_reg, asl_ai], labels=["regular","AI-Assisted"])
    plt.title("Average sentence length by group")
    plt.ylabel("Words per sentence")
    out = os.path.join(VIS_DIR, "box_avg_sentence_len.png")
    plt.tight_layout()
    plt.savefig(out)
    print("Saved:", out)
plt.close()

# ---------- Plot 5: Scatter - avg_sentence_len vs ttr ----------
plt.figure(figsize=(7,6))
x1 = reg_df["avg_sentence_len"]
y1 = reg_df["ttr"]
x2 = ai_df["avg_sentence_len"]
y2 = ai_df["ttr"]
if (x1.dropna().empty and x2.dropna().empty) or (y1.dropna().empty and y2.dropna().empty):
    print("Not enough data for scatter plot avg_sentence_len vs ttr.")
else:
    plt.scatter(x1, y1, alpha=0.6, label="regular", marker='o')
    plt.scatter(x2, y2, alpha=0.6, label="AI-Assisted", marker='x')
    plt.xlabel("Average sentence length (words)")
    plt.ylabel("Type-Token Ratio (TTR)")
    plt.title("Avg sentence length vs TTR")
    plt.legend()
    plt.grid(True)
    out = os.path.join(VIS_DIR, "scatter_avg_sent_vs_ttr.png")
    plt.tight_layout()
    plt.savefig(out)
    print("Saved:", out)
plt.close()

# ---------- Plot 6: Boxplot - repeated bigram ratio ----------
plt.figure(figsize=(6,5))
rb_reg = reg_df["repeated_bigram_ratio"].dropna()
rb_ai = ai_df["repeated_bigram_ratio"].dropna()
if len(rb_reg) + len(rb_ai) == 0:
    print("No repeated_bigram_ratio values available for boxplot.")
else:
    plt.boxplot([rb_reg, rb_ai], labels=["regular","AI-Assisted"])
    plt.title("Repeated bigram ratio by group")
    plt.ylabel("Proportion of repeated bigrams")
    out = os.path.join(VIS_DIR, "box_repeated_bigram_ratio.png")
    plt.tight_layout()
    plt.savefig(out)
    print("Saved:", out)
plt.close()

# ---------- Grouped summary to CSV ----------
group_cols = ["word_count","avg_sentence_len","ttr","repeated_bigram_ratio","token_repetition_rate","hedge_ratio","perplexity"]
available = [c for c in group_cols if c in df.columns]
if available:
    summary = df.groupby("publication")[available].agg(["count","mean","median","std"])
    summary_csv = os.path.join(VIS_DIR, "grouped_summary.csv")
    # save flattened CSV
    summary.to_csv(summary_csv)
    print("Saved grouped summary CSV to:", summary_csv)
    print("\nGrouped summary (printed):\n")
    print(summary)
else:
    print("No numeric columns available to summarize.")

print("\nAll visualizations saved to:", VIS_DIR)

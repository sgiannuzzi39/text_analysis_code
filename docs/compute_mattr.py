#!/usr/bin/env python3
"""
compute_mattr.py

Usage:
  python3 compute_mattr.py /path/to/perdoc_tokens.csv

The perdoc_tokens.csv must have columns:
  filename, corpus, tokens (where tokens is a whitespace-joined token string)

Outputs:
  - prints summary diagnostics
  - writes perdoc_mattr.csv next to input CSV
"""
import sys
import csv
from pathlib import Path
from statistics import mean, median
from collections import defaultdict

# Config
WINDOW = 50  # recommended starting value; try 30, 50, 100 to test sensitivity
INPUT = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("perdoc_tokens.csv")
OUTPUT = INPUT.with_name("perdoc_mattr.csv")

def compute_mattr_from_tokens_list(tokens, window=50):
    n = len(tokens)
    if n == 0:
        return float("nan")
    # If doc shorter than window: return unique/n (one-window fallback)
    if n < window:
        return len(set(tokens)) / n
    s = 0.0
    count = 0
    # sliding windows
    for i in range(0, n - window + 1):
        win = tokens[i:i+window]
        s += len(set(win)) / window
        count += 1
    return s / count if count else float("nan")

def safe_float(x):
    try:
        return float(x)
    except Exception:
        return float("nan")

def load_and_compute(input_path, window=50):
    rows = []
    with input_path.open("r", encoding="utf-8") as fh:
        reader = csv.DictReader(fh)
        if "tokens" not in reader.fieldnames:
            raise ValueError("Input CSV must have a 'tokens' column (whitespace-joined tokens).")
        for r in reader:
            toks = r.get("tokens","").strip().split()
            token_count = len(toks)
            type_count = len(set(toks))
            mattr = compute_mattr_from_tokens_list(toks, window=window)
            rows.append({
                "filename": r.get("filename",""),
                "corpus": r.get("corpus",""),
                "token_count": token_count,
                "type_count": type_count,
                "mattr": mattr
            })
    return rows

def summarize(rows):
    by_corpus = defaultdict(list)
    for r in rows:
        by_corpus[r["corpus"]].append(r)
    print(f"Computed MATTR for {len(rows)} docs (window={WINDOW}).")
    for corpus, docs in by_corpus.items():
        mattrs = [d["mattr"] for d in docs if d["mattr"] == d["mattr"]]  # filter NaN
        tokens = [d["token_count"] for d in docs]
        types = [d["type_count"] for d in docs]
        print(f"\nCorpus: {corpus}   docs={len(docs)}")
        if mattrs:
            print(f"  MATTR  — mean: {mean(mattrs):.4f}, median: {median(mattrs):.4f}, min: {min(mattrs):.4f}, max: {max(mattrs):.4f}")
        else:
            print("  MATTR  — none (all NaN)")
        print(f"  Tokens — mean: {mean(tokens):.1f}, median: {median(tokens):.1f}, min: {min(tokens)}, max: {max(tokens)}")
        print(f"  Types  — mean: {mean(types):.1f}, median: {median(types):.1f}, min: {min(types)}, max: {max(types)}")
        # show top few docs with lowest MATTR for quick inspection
        low = sorted(docs, key=lambda x: (x["mattr"] if x["mattr"]==x["mattr"] else 9999))[:5]
        print("  example lowest-mattr docs (filename, token_count, type_count, mattr):")
        for d in low:
            print(f"    {d['filename']}, tokens={d['token_count']}, types={d['type_count']}, mattr={d['mattr']:.4f}")

def write_output(rows, outpath):
    fieldnames = ["filename", "corpus", "token_count", "type_count", "mattr"]
    with outpath.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=fieldnames)
        writer.writeheader()
        for r in rows:
            writer.writerow(r)
    print(f"\nWrote per-doc MATTR to: {outpath}")

if __name__ == "__main__":
    if not INPUT.exists():
        print(f"ERROR: Input file not found: {INPUT}")
        sys.exit(1)
    rows = load_and_compute(INPUT, window=WINDOW)
    summarize(rows)
    write_output(rows, OUTPUT)
    print("\nTip: re-run with different WINDOW values (30,50,100) to test sensitivity.")

#!/usr/bin/env python3
"""
generate_all_csvs.py (with sentence-length analysis)

Generates:
 - ai_freqs.csv
 - reg_freqs.csv
 - corpora_word_comparison.csv
 - pos_compare.csv
 - punctuation_compare.csv
 - sentence_length_stats.csv         <-- NEW
 - sentence_length_distribution.csv  <-- NEW

Usage:
    python3 generate_all_csvs.py
"""
from pathlib import Path
from collections import Counter
import re
import csv
import argparse
import sys
import math

# NLTK for sentence tokenization and POS tagging
import nltk
from nltk import word_tokenize, pos_tag, sent_tokenize
from nltk.tag import map_tag

# --------------------
# Defaults / config
# --------------------
DEFAULT_AI_DIR = Path("/Users/sofiagiannuzzi/Desktop/text_analysis_code/output/AI-Assisted")
DEFAULT_REG_DIR = Path("/Users/sofiagiannuzzi/Desktop/text_analysis_code/output/regular_articles")
DEFAULT_OUT_DIR = Path("/Users/sofiagiannuzzi/Desktop/text_analysis_code/analysis")

STOPWORDS = {
    "the","and","to","of","a","in","for","is","on","that","it","with","as","was",
    "at","by","an","be","are","from","this","have","has","or","not","they","their",
    "its","he","she","but","we","you","i","will","who","which","about","were","been",
    "would","could","should","may","might","also","one","two","three"
}

TOKEN_RE = re.compile(r"[A-Za-z']{2,}", re.UNICODE)

# punctuation patterns (as before)
PUNCT_PATTERNS = {
    "period": r"\.",
    "comma": r",",
    "semicolon": r";",
    "colon": r":",
    "emdash": r"\u2014",
    "endash": r"\u2013",
    "hyphen": r"(?<!\u2014)(?<!\u2013)-",
    "ellipses_char": r"\u2026",
    "ellipsis_dots": r"\.\.\.",
    "left_paren": r"\(",
    "right_paren": r"\)",
    "quotation_mark": r'["“”]',
    "single_quote": r"[‘’']",
    "question": r"\?",
    "exclamation": r"!"
}

# --------------------
# Helpers
# --------------------
def ensure_nltk_resources():
    need = []
    try:
        nltk.data.find("tokenizers/punkt")
    except LookupError:
        need.append("punkt")
    try:
        nltk.data.find("taggers/averaged_perceptron_tagger")
    except LookupError:
        need.append("averaged_perceptron_tagger")
    try:
        nltk.data.find("taggers/universal_tagset")
    except LookupError:
        need.append("universal_tagset")
    if need:
        print("Downloading NLTK resources:", need)
        for r in need:
            nltk.download(r)

def read_all_txts(folder: Path):
    texts = []
    if not folder.exists():
        print(f"Warning: folder not found: {folder}", file=sys.stderr)
        return texts
    for p in sorted(folder.rglob("*.txt")):
        try:
            txt = p.read_text(encoding="utf-8", errors="ignore")
            texts.append(txt)
        except Exception as e:
            print(f"Failed reading {p}: {e}", file=sys.stderr)
    return texts

def tokenize(text):
    if not text:
        return []
    text = text.lower()
    toks = TOKEN_RE.findall(text)
    out = []
    for t in toks:
        t = t.strip("'")
        if not t or t.isdigit():
            continue
        if t in STOPWORDS:
            continue
        out.append(t)
    return out

def build_counter_from_texts(texts):
    c = Counter()
    total = 0
    for txt in texts:
        toks = tokenize(txt)
        c.update(toks)
        total += len(toks)
    return c, total

# POS helpers
def tag_text_universal(text):
    if not text:
        return []
    try:
        toks = word_tokenize(text)
    except Exception:
        toks = TOKEN_RE.findall(text.lower())
    if not toks:
        return []
    try:
        ptb = pos_tag(toks)
    except Exception:
        return []
    univ = [ map_tag('en-ptb', 'universal', tag) for (_, tag) in ptb ]
    return univ

def count_pos_in_texts(texts):
    c = Counter()
    total = 0
    for txt in texts:
        tags = tag_text_universal(txt)
        c.update(tags)
        total += len(tags)
    return c, total

# Punctuation counting
def count_punctuation_in_texts(texts, patterns):
    compiled = {k: re.compile(v) for k, v in patterns.items()}
    c = Counter()
    for txt in texts:
        if not txt:
            continue
        for label, cre in compiled.items():
            matches = cre.findall(txt)
            cnt = len(matches)
            if cnt:
                c[label] += cnt
    total_punct = sum(c.values())
    return c, total_punct

# Sentence-length helpers (NEW)
def sentences_from_text(text):
    """Return list of sentence strings using nltk.sent_tokenize (fallback to simple split)."""
    if not text:
        return []
    try:
        sents = sent_tokenize(text)
    except Exception:
        # fallback heuristic split on punctuation marks
        sents = re.split(r'(?<=[.!?])\s+', text)
    return [s.strip() for s in sents if s and s.strip()]

def sentence_lengths_in_tokens(text):
    """Return list of sentence lengths (token counts) for a single text."""
    sents = sentences_from_text(text)
    lengths = []
    for s in sents:
        toks = TOKEN_RE.findall(s.lower())
        toks = [t.strip("'") for t in toks if t and not t.isdigit()]
        lengths.append(len(toks))
    return lengths

def collect_sentence_lengths(texts):
    """Collect sentence lengths across all texts; return list of ints."""
    all_lengths = []
    for t in texts:
        ls = sentence_lengths_in_tokens(t)
        all_lengths.extend(ls)
    return all_lengths

def summarize_lengths(lengths):
    """Return dict of summary stats (mean, median, std, pct25, pct75, min, max)."""
    import statistics
    if not lengths:
        return {"mean":0,"median":0,"std":0,"p25":0,"p75":0,"min":0,"max":0,"count":0}
    mean = statistics.mean(lengths)
    median = statistics.median(lengths)
    std = statistics.pstdev(lengths) if len(lengths) > 1 else 0.0
    lengths_sorted = sorted(lengths)
    n = len(lengths_sorted)
    def pct(p):
        # simple percentile idx
        if n == 0:
            return 0
        k = int(math.floor((p/100.0) * (n - 1)))
        return lengths_sorted[k]
    p25 = pct(25)
    p75 = pct(75)
    return {"mean":mean,"median":median,"std":std,"p25":p25,"p75":p75,"min":lengths_sorted[0],"max":lengths_sorted[-1],"count":n}

def bin_lengths(lengths, bin_edges):
    """Return histogram counts for given bin_edges. bin_edges is list of edges [0,5,10,...]."""
    counts = [0] * (len(bin_edges)-1)
    for L in lengths:
        # find bin index
        for i in range(len(bin_edges)-1):
            if bin_edges[i] <= L <= bin_edges[i+1]:
                counts[i] += 1
                break
            # if last bin is open-ended
            if i == len(bin_edges)-2 and L > bin_edges[i+1]:
                counts[i] += 1
                break
    return counts

# CSV writers (reuse previous functions)
def write_token_csv(counter: Counter, outpath: Path):
    with outpath.open("w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(["token","count"])
        for tok, cnt in counter.most_common():
            w.writerow([tok, cnt])

def write_compare_csv(ai_counter: Counter, ai_total: int, reg_counter: Counter, reg_total: int, outpath: Path):
    all_tokens = set(ai_counter.keys()) | set(reg_counter.keys())
    rows = []
    for tok in all_tokens:
        a = ai_counter.get(tok, 0)
        r = reg_counter.get(tok, 0)
        a_rel = (a / ai_total) if ai_total else 0.0
        r_rel = (r / reg_total) if reg_total else 0.0
        diff = a_rel - r_rel
        rows.append((tok, a, r, a_rel, r_rel, diff))
    rows.sort(key=lambda x: abs(x[5]), reverse=True)
    with outpath.open("w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(["token","ai_count","reg_count","ai_rel","reg_rel","ai_minus_reg_rel"])
        for tok, a, r, ar, rr, diff in rows:
            w.writerow([tok, a, r, f"{ar:.8f}", f"{rr:.8f}", f"{diff:.8f}"])

def write_pos_csv(ai_pos: Counter, ai_total: int, reg_pos: Counter, reg_total: int, outpath: Path):
    all_pos = sorted(set(list(ai_pos.keys()) + list(reg_pos.keys())))
    with outpath.open("w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(["pos","ai_count","ai_prop","reg_count","reg_prop","ai_minus_reg_prop"])
        for pos in all_pos:
            a = ai_pos.get(pos, 0)
            r = reg_pos.get(pos, 0)
            a_prop = (a / ai_total) if ai_total else 0.0
            r_prop = (r / reg_total) if reg_total else 0.0
            w.writerow([pos, a, f"{a_prop:.6f}", r, f"{r_prop:.6f}", f"{(a_prop - r_prop):.6f}"])

def write_punctuation_csv(ai_punct: Counter, ai_total_tokens: int, reg_punct: Counter, reg_total_tokens: int, outpath: Path):
    all_punct = sorted(set(list(ai_punct.keys()) + list(reg_punct.keys())))
    rows = []
    for p in all_punct:
        a = ai_punct.get(p, 0)
        r = reg_punct.get(p, 0)
        a_per1k = (a / ai_total_tokens * 1000) if ai_total_tokens else 0.0
        r_per1k = (r / reg_total_tokens * 1000) if reg_total_tokens else 0.0
        diff = a_per1k - r_per1k
        rows.append((p, a, a_per1k, r, r_per1k, diff))
    rows.sort(key=lambda x: abs(x[5]), reverse=True)
    with outpath.open("w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(["punct","ai_count","ai_per_1k","reg_count","reg_per_1k","ai_minus_reg_per_1k"])
        for p, a, a1k, r, r1k, diff in rows:
            w.writerow([p, a, f"{a1k:.6f}", r, f"{r1k:.6f}", f"{diff:.6f}"])

# NEW: sentence-length CSV writers
def write_sentence_stats_csv(ai_stats: dict, reg_stats: dict, outpath: Path):
    """Write summary metrics (metric, ai, reg)"""
    metrics = ["count","mean","median","std","p25","p75","min","max"]
    with outpath.open("w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(["metric","ai","reg"])
        for m in metrics:
            w.writerow([m, f"{ai_stats.get(m,0):.6f}", f"{reg_stats.get(m,0):.6f}"])

def write_sentence_distribution_csv(ai_lengths: list, reg_lengths: list, outpath: Path, bin_edges=None):
    """
    Create distribution CSV with columns:
     bin_label, bin_start, bin_end, ai_count, reg_count, ai_per_1k_sentences, reg_per_1k_sentences
    """
    if bin_edges is None:
        # default: 0-5,6-10,...,46-50, 51-100, 101-200, 201+
        bin_edges = [0,5,10,15,20,25,30,35,40,45,50,60,80,100,200,1000]
    ai_counts = [0]*(len(bin_edges)-1)
    reg_counts = [0]*(len(bin_edges)-1)
    # bin
    for L in ai_lengths:
        placed = False
        for i in range(len(bin_edges)-1):
            start = bin_edges[i]
            end = bin_edges[i+1]
            if start <= L <= end:
                ai_counts[i] += 1
                placed = True
                break
            if i == len(bin_edges)-2 and L > end:
                ai_counts[i] += 1
                placed = True
                break
        if not placed and L > bin_edges[-1]:
            ai_counts[-1] += 1
    for L in reg_lengths:
        placed = False
        for i in range(len(bin_edges)-1):
            start = bin_edges[i]
            end = bin_edges[i+1]
            if start <= L <= end:
                reg_counts[i] += 1
                placed = True
                break
            if i == len(bin_edges)-2 and L > end:
                reg_counts[i] += 1
                placed = True
                break
        if not placed and L > bin_edges[-1]:
            reg_counts[-1] += 1

    ai_total_sent = len(ai_lengths) or 1
    reg_total_sent = len(reg_lengths) or 1

    rows = []
    for i in range(len(bin_edges)-1):
        start = bin_edges[i]
        end = bin_edges[i+1]
        label = f"{start}-{end}" if end < 1000 else f"{start}+"
        a = ai_counts[i]
        r = reg_counts[i]
        a_per1k = a / ai_total_sent * 1000
        r_per1k = r / reg_total_sent * 1000
        rows.append((label, start, end, a, r, a_per1k, r_per1k))

    with outpath.open("w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(["bin_label","bin_start","bin_end","ai_count","reg_count","ai_per_1k_sentences","reg_per_1k_sentences"])
        for row in rows:
            w.writerow([row[0], row[1], row[2], row[3], row[4], f"{row[5]:.6f}", f"{row[6]:.6f}"])

# --------------------
# Main
# --------------------
def main():
    parser = argparse.ArgumentParser(description="Generate token + POS + punctuation + sentence-length CSVs for analysis site")
    parser.add_argument("--ai-dir", type=Path, default=DEFAULT_AI_DIR, help="AI-Assisted corpus directory (txt files)")
    parser.add_argument("--reg-dir", type=Path, default=DEFAULT_REG_DIR, help="Regular corpus directory (txt files)")
    parser.add_argument("--out-dir", type=Path, default=DEFAULT_OUT_DIR, help="Analysis output directory for CSVs")
    args = parser.parse_args()

    AI_DIR = args.ai_dir
    REG_DIR = args.reg_dir
    OUT_DIR = args.out_dir

    OUT_DIR.mkdir(parents=True, exist_ok=True)

    AI_OUT = OUT_DIR / "ai_freqs.csv"
    REG_OUT = OUT_DIR / "reg_freqs.csv"
    COMP_OUT = OUT_DIR / "corpora_word_comparison.csv"
    POS_OUT = OUT_DIR / "pos_compare.csv"
    PUNCT_OUT = OUT_DIR / "punctuation_compare.csv"
    SENT_STATS_OUT = OUT_DIR / "sentence_length_stats.csv"             # NEW
    SENT_DIST_OUT = OUT_DIR / "sentence_length_distribution.csv"       # NEW

    print("AI folder:", AI_DIR)
    print("Regular folder:", REG_DIR)
    print("Output folder:", OUT_DIR)

    # Read texts
    ai_texts = read_all_txts(AI_DIR)
    reg_texts = read_all_txts(REG_DIR)
    print(f"Found AI texts: {len(ai_texts)}; Regular texts: {len(reg_texts)}")

    # Tokenize and count
    print("Building token counters...")
    ai_counter, ai_total = build_counter_from_texts(ai_texts)
    reg_counter, reg_total = build_counter_from_texts(reg_texts)
    print("AI tokens total:", ai_total, "vocab:", len(ai_counter))
    print("Regular tokens total:", reg_total, "vocab:", len(reg_counter))

    # Write token CSVs
    print("Writing token CSVs...")
    write_token_csv(ai_counter, AI_OUT)
    write_token_csv(reg_counter, REG_OUT)
    print("Wrote:", AI_OUT, REG_OUT)

    # Combined comparison CSV
    print("Writing combined comparison CSV...")
    write_compare_csv(ai_counter, ai_total, reg_counter, reg_total, COMP_OUT)
    print("Wrote:", COMP_OUT)

    # POS tagging: ensure resources
    print("Ensuring NLTK resources for POS tagging...")
    ensure_nltk_resources()

    print("Counting POS tags (this can take some time on large corpora)...")
    ai_pos_counter, ai_pos_total = count_pos_in_texts(ai_texts)
    reg_pos_counter, reg_pos_total = count_pos_in_texts(reg_texts)
    print("AI POS total:", ai_pos_total, "pos types:", len(ai_pos_counter))
    print("Reg POS total:", reg_pos_total, "pos types:", len(reg_pos_counter))

    print("Writing POS comparison CSV...")
    write_pos_csv(ai_pos_counter, ai_pos_total, reg_pos_counter, reg_pos_total, POS_OUT)
    print("Wrote:", POS_OUT)

    # PUNCTUATION counting
    print("Counting punctuation (emdash, hyphen, ellipses, etc.)...")
    ai_punct_counter, ai_punct_total = count_punctuation_in_texts(ai_texts, PUNCT_PATTERNS)
    reg_punct_counter, reg_punct_total = count_punctuation_in_texts(reg_texts, PUNCT_PATTERNS)
    print("AI punctuation total matches:", sum(ai_punct_counter.values()))
    print("Reg punctuation total matches:", sum(reg_punct_counter.values()))

    print("Writing punctuation comparison CSV...")
    write_punctuation_csv(ai_punct_counter, ai_total, reg_punct_counter, reg_total, PUNCT_OUT)
    print("Wrote:", PUNCT_OUT)

    # SENTENCE LENGTH analysis (NEW)
    print("Collecting sentence lengths (this may take a bit)...")
    ai_sent_lengths = collect_sentence_lengths(ai_texts)
    reg_sent_lengths = collect_sentence_lengths(reg_texts)
    print("AI sentences:", len(ai_sent_lengths), "Regular sentences:", len(reg_sent_lengths))

    ai_stats = summarize_lengths(ai_sent_lengths)
    reg_stats = summarize_lengths(reg_sent_lengths)
    print("AI sentence mean:", ai_stats['mean'], "median:", ai_stats['median'])
    print("Reg sentence mean:", reg_stats['mean'], "median:", reg_stats['median'])

    print("Writing sentence-length stats CSV...")
    write_sentence_stats_csv(ai_stats, reg_stats, SENT_STATS_OUT)
    print("Wrote:", SENT_STATS_OUT)

    print("Binning sentence lengths and writing distribution CSV...")
    write_sentence_distribution_csv(ai_sent_lengths, reg_sent_lengths, SENT_DIST_OUT)
    print("Wrote:", SENT_DIST_OUT)

    print("\nAll done. CSVs in:", OUT_DIR)
    print(" - ai_freqs.csv")
    print(" - reg_freqs.csv")
    print(" - corpora_word_comparison.csv")
    print(" - pos_compare.csv")
    print(" - punctuation_compare.csv")
    print(" - sentence_length_stats.csv")
    print(" - sentence_length_distribution.csv")
    print("\nNow reload your analysis site (serve the folder with `python3 -m http.server` and open http://localhost:8000/ )")

if __name__ == "__main__":
    main()

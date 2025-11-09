#!/usr/bin/env python3
"""
diagnostic generate_metrics.py

More verbose diagnostic version: computes per-doc TTR & perplexity (same algorithm),
writes the same CSVs as before:

 - perplexity_ttr_perdoc.csv
 - perplexity_ttr_summary.csv

AND writes:
 - debug_metrics_report.txt   (human readable report with first N docs)

Run from:
cd /Users/sofiagiannuzzi/Desktop/text_analysis_code/analysis
python3 generate_metrics.py
"""
from pathlib import Path
from collections import Counter
import re, csv, math, argparse, sys, traceback
from statistics import mean

# === Paths ===
AI_DIR = Path("/Users/sofiagiannuzzi/Desktop/text_analysis_code/output/AI-Assisted")
REG_DIR = Path("/Users/sofiagiannuzzi/Desktop/text_analysis_code/output/regular_articles")
ANALYSIS_DIR = Path("/Users/sofiagiannuzzi/Desktop/text_analysis_code/analysis")

AI_INDEX = Path("/Users/sofiagiannuzzi/Desktop/text_analysis_code/output/ai_articles_index.csv")
REG_INDEX = Path("/Users/sofiagiannuzzi/Desktop/text_analysis_code/output/regular_articles_index_cleaned.csv")

ANALYSIS_DIR.mkdir(parents=True, exist_ok=True)

OUT_PERDOC = ANALYSIS_DIR / "perplexity_ttr_perdoc.csv"
OUT_SUMMARY = ANALYSIS_DIR / "perplexity_ttr_summary.csv"
DEBUG_REPORT = ANALYSIS_DIR / "debug_metrics_report.txt"

# tokenization
TOKEN_RE = re.compile(r"[A-Za-z']{2,}", re.UNICODE)
STOPWORDS = {
    "the","and","to","of","a","in","for","is","on","that","it","with","as","was",
    "at","by","an","be","are","from","this","have","has","or","not","they","their",
    "its","he","she","but","we","you","i","will","who","which","about","were","been",
}

def list_txts(folder: Path):
    if not folder.exists():
        return []
    return sorted(folder.rglob("*.txt"))

def read_text(path: Path):
    try:
        return path.read_text(encoding="utf-8", errors="ignore")
    except Exception as e:
        print(f"ERROR reading {path}: {e}", file=sys.stderr)
        return ""

def tokenize(text):
    text = (text or "").lower()
    toks = TOKEN_RE.findall(text)
    toks = [t.strip("'") for t in toks if t and not t.isdigit() and t not in STOPWORDS]
    return toks

def doc_token_counter_and_tokens(path: Path):
    txt = read_text(path)
    toks = tokenize(txt)
    return Counter(toks), toks

def compute_perplexities_for_corpus(doc_counters, doc_tokens_list):
    global_counts = Counter()
    for c in doc_counters:
        global_counts.update(c)
    V = len(global_counts) if global_counts else 0
    per_doc_perps = []
    for i, (dc, toks) in enumerate(zip(doc_counters, doc_tokens_list)):
        model_counts = global_counts.copy()
        for tok, cnt in dc.items():
            model_counts[tok] -= cnt
            if model_counts[tok] <= 0:
                del model_counts[tok]
        model_total = sum(model_counts.values())
        denom = model_total + max(1, V)
        if not toks:
            per_doc_perps.append(float("nan"))
            continue
        logprob = 0.0
        for w in toks:
            mw = model_counts.get(w, 0)
            num = mw + 1
            p = num / denom
            if p <= 0:
                p = 1e-12
            logprob += math.log(p)
        H = - (logprob / len(toks))
        perp = math.exp(H)
        per_doc_perps.append(perp)
    return per_doc_perps

def safe_read_index_publications(index_path: Path):
    pubs = []
    if not index_path.exists():
        return []
    try:
        with index_path.open("r", encoding="utf-8", errors="ignore") as f:
            reader = csv.DictReader(f)
            if not reader.fieldnames:
                return []
            # try expected column names
            for cand in ("publication","Publication","publication_name","pub","source"):
                if cand in reader.fieldnames:
                    for r in reader:
                        val = r.get(cand) or ''
                        if val: pubs.append(val.strip())
                    break
            else:
                # fallback: collect values from a couple likely columns
                for r in reader:
                    for cand in ('publication','byline','folder','source','filename'):
                        val = r.get(cand) or ''
                        if val:
                            pubs.append(val.strip())
                            break
    except Exception:
        return []
    seen = set(); uniq = []
    for p in pubs:
        if p and p not in seen:
            seen.add(p); uniq.append(p)
    return uniq

def write_perdoc_csv(rows, outpath):
    with outpath.open("w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(["filename","corpus","doc_tokens","doc_types","ttr","perplexity"])
        for r in rows:
            w.writerow([r.get('filename',''), r.get('corpus',''), int(r.get('doc_tokens') or 0), int(r.get('doc_types') or 0), (f"{r.get('ttr'):.6f}" if isinstance(r.get('ttr'), float) else r.get('ttr') or ""), (f"{r.get('perplexity'):.6f}" if isinstance(r.get('perplexity'), float) else r.get('perplexity') or "")])

def write_summary_csv(summary, outpath):
    with outpath.open("w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(["corpus","n_files","total_tokens","vocab_size","avg_ttr","avg_perplexity","num_publications","publications_list"])
        for row in summary:
            w.writerow([row['corpus'], row['n_files'], row['total_tokens'], row['vocab_size'], (f"{row['avg_ttr']:.6f}" if isinstance(row['avg_ttr'], float) else ""), (f"{row['avg_perplexity']:.6f}" if isinstance(row['avg_perplexity'], float) else ""), row['num_publications'], row['publications_list']])

def main():
    try:
        print("=== Diagnostic generate_metrics.py running ===")
        print("AI_DIR:", AI_DIR)
        print("REG_DIR:", REG_DIR)
        print("ANALYSIS_DIR:", ANALYSIS_DIR)
        ai_paths = list_txts(AI_DIR)
        reg_paths = list_txts(REG_DIR)
        print(f"Found AI txt files: {len(ai_paths)}")
        print(f"Found REG txt files: {len(reg_paths)}")
        # quick fail if zero
        if not ai_paths:
            print("WARNING: AI corpus directory empty or missing. Check path:", AI_DIR)
        if not reg_paths:
            print("WARNING: Regular corpus directory empty or missing. Check path:", REG_DIR)

        # build doc counters
        ai_doc_counters = []
        ai_doc_tokens = []
        ai_rows_sample = []
        for idx, p in enumerate(ai_paths):
            c, toks = doc_token_counter_and_tokens(p)
            ai_doc_counters.append(c); ai_doc_tokens.append(toks)
            if idx < 8:
                ai_rows_sample.append((p.name, len(toks), len(set(toks)), toks[:30]))
        reg_doc_counters = []
        reg_doc_tokens = []
        reg_rows_sample = []
        for idx, p in enumerate(reg_paths):
            c, toks = doc_token_counter_and_tokens(p)
            reg_doc_counters.append(c); reg_doc_tokens.append(toks)
            if idx < 8:
                reg_rows_sample.append((p.name, len(toks), len(set(toks)), toks[:30]))

        print("Sample AI docs (up to 8):")
        for name, ntok, ntype, sample in ai_rows_sample:
            print(f" - {name}: tokens={ntok}, types={ntype}, sample_tokens={sample[:10]}")
        print("Sample REG docs (up to 8):")
        for name, ntok, ntype, sample in reg_rows_sample:
            print(f" - {name}: tokens={ntok}, types={ntype}, sample_tokens={sample[:10]}")

        # TTRs
        ai_ttrs = [(len(set(toks))/len(toks)) if toks else float("nan") for toks in ai_doc_tokens]
        reg_ttrs = [(len(set(toks))/len(toks)) if toks else float("nan") for toks in reg_doc_tokens]

        print("Computing per-document perplexities (this may take a little while)...")
        ai_perps = compute_perplexities_for_corpus(ai_doc_counters, ai_doc_tokens) if ai_doc_counters else []
        reg_perps = compute_perplexities_for_corpus(reg_doc_counters, reg_doc_tokens) if reg_doc_counters else []

        # prepare per-doc rows
        perdoc_rows = []
        for p, toks, ttr, perp in zip(ai_paths, ai_doc_tokens, ai_ttrs, ai_perps):
            perdoc_rows.append({'filename': p.name, 'corpus': 'AI', 'doc_tokens': len(toks), 'doc_types': len(set(toks)), 'ttr': (ttr if not math.isnan(ttr) else None), 'perplexity': (perp if not math.isnan(perp) else None)})
        for p, toks, ttr, perp in zip(reg_paths, reg_doc_tokens, reg_ttrs, reg_perps):
            perdoc_rows.append({'filename': p.name, 'corpus': 'Regular', 'doc_tokens': len(toks), 'doc_types': len(set(toks)), 'ttr': (ttr if not math.isnan(ttr) else None), 'perplexity': (perp if not math.isnan(perp) else None)})

        print("Writing per-document CSV to:", OUT_PERDOC)
        write_perdoc_csv(perdoc_rows, OUT_PERDOC)

        # summary
        def avg_ignore_nan(lst):
            vals = [x for x in lst if x is not None and not (isinstance(x, float) and math.isnan(x))]
            return float(mean(vals)) if vals else float("nan")
        ai_avg_ttr = avg_ignore_nan(ai_ttrs); reg_avg_ttr = avg_ignore_nan(reg_ttrs)
        ai_avg_perp = avg_ignore_nan(ai_perps); reg_avg_perp = avg_ignore_nan(reg_perps)
        ai_total_tokens = sum(len(toks) for toks in ai_doc_tokens)
        reg_total_tokens = sum(len(toks) for toks in reg_doc_tokens)
        ai_vocab = len(set().union(*[set(c.keys()) for c in ai_doc_counters])) if ai_doc_counters else 0
        reg_vocab = len(set().union(*[set(c.keys()) for c in reg_doc_counters])) if reg_doc_counters else 0
        ai_pubs = safe_read_index_publications(AI_INDEX)
        reg_pubs = safe_read_index_publications(REG_INDEX)

        summary_rows = [
            {'corpus':'AI','n_files':len(ai_paths),'total_tokens':ai_total_tokens,'vocab_size':ai_vocab,'avg_ttr':ai_avg_ttr,'avg_perplexity':ai_avg_perp,'num_publications':len(ai_pubs),'publications_list':"; ".join(ai_pubs[:25])},
            {'corpus':'Regular','n_files':len(reg_paths),'total_tokens':reg_total_tokens,'vocab_size':reg_vocab,'avg_ttr':reg_avg_ttr,'avg_perplexity':reg_avg_perp,'num_publications':len(reg_pubs),'publications_list':"; ".join(reg_pubs[:25])}
        ]
        print("Writing summary CSV to:", OUT_SUMMARY)
        write_summary_csv(summary_rows, OUT_SUMMARY)

        # write debug report
        print("Writing debug report to:", DEBUG_REPORT)
        with DEBUG_REPORT.open("w", encoding="utf-8") as rf:
            rf.write("DEBUG METRICS REPORT\n")
            rf.write("====================\n\n")
            rf.write(f"AI docs: {len(ai_paths)}\n")
            rf.write(f"Reg docs: {len(reg_paths)}\n\n")
            rf.write("Sample AI docs (first up to 8):\n")
            for name, ntok, ntype, sample in ai_rows_sample:
                rf.write(f" - {name}: tokens={ntok}, types={ntype}, sample_tokens={sample[:20]}\n")
            rf.write("\nSample REG docs (first up to 8):\n")
            for name, ntok, ntype, sample in reg_rows_sample:
                rf.write(f" - {name}: tokens={ntok}, types={ntype}, sample_tokens={sample[:20]}\n")
            rf.write("\nPer-doc sample rows (first 20):\n")
            for r in perdoc_rows[:20]:
                rf.write(str(r) + "\n")
            rf.write("\nSummary rows:\n")
            for s in summary_rows:
                rf.write(str(s) + "\n")
        print("All done. Files written:")
        print(" -", OUT_PERDOC)
        print(" -", OUT_SUMMARY)
        print(" -", DEBUG_REPORT)
    except Exception as e:
        print("ERROR during run:", e, file=sys.stderr)
        traceback.print_exc()
        sys.exit(2)

if __name__ == "__main__":
    main()

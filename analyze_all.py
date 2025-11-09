#!/usr/bin/env python3
"""
analyze_all_with_index.py

Same pipeline as before but:
 - recursively finds .txt files under AI and Regular directories (includes subfolders)
 - if a metadata CSV index exists for regular articles, uses its paths to find files
 - otherwise falls back to recursive globbing
"""
import re
import csv
import sys
from pathlib import Path
from typing import List, Dict, Iterable
import math
import statistics

try:
    import pandas as pd
except Exception:
    print("This script requires pandas. Install with: pip install pandas")
    sys.exit(1)

# === CONFIG ===
AI_DIR = Path("/Users/sofiagiannuzzi/Desktop/text_analysis_code/output/AI-Assisted")
REG_DIR = Path("/Users/sofiagiannuzzi/Desktop/text_analysis_code/output/regular_articles")
REG_INDEX_CSV = REG_DIR.parent / "regular_articles_index_cleaned.csv"  # your metadata CSV path
ANALYSIS_DIR = Path("/Users/sofiagiannuzzi/Desktop/text_analysis_code/analysis")

# outputs
PERDOC_TOKENS_CSV = ANALYSIS_DIR / "perdoc_tokens.csv"
PERDOC_MATTR_CSV = ANALYSIS_DIR / "perdoc_mattr.csv"
PERDOC_SUMMARY_CSV = ANALYSIS_DIR / "perdoc_summary.csv"
EXAMPLES_MD = ANALYSIS_DIR / "perdoc_examples.md"
PERPLEXITY_CSV = ANALYSIS_DIR / "perplexity_ttr_perdoc.csv"  # optional merge if present

MATTR_WINDOW = 50
EXCERPT_CHARS = 800

TOKEN_PATTERN = re.compile(r"\w+|[^\w\s]", re.UNICODE)
SENT_SPLIT_PATTERN = re.compile(r"[.!?]+(?:\s+|$)")
PUNCT_CHARS = set(list('.,;:!?()"\'-—…'))

def tokenize(text: str) -> List[str]:
    toks = TOKEN_PATTERN.findall(text.lower())
    return [t for t in toks if t.strip()]

def count_punctuation(text: str) -> int:
    return sum(1 for ch in text if ch in PUNCT_CHARS)

def sentence_lengths(text: str) -> List[int]:
    parts = [p.strip() for p in SENT_SPLIT_PATTERN.split(text) if p.strip()]
    lengths = []
    for p in parts:
        toks = tokenize(p)
        if toks:
            lengths.append(len(toks))
    return lengths

def compute_mattr_for_tokens(tokens: List[str], window: int = 50) -> float:
    n = len(tokens)
    if n == 0:
        return float('nan')
    if n <= window:
        return len(set(tokens)) / float(n)
    total_ttr = 0.0
    count = 0
    for i in range(0, n - window + 1):
        w = tokens[i:i+window]
        total_ttr += len(set(w)) / float(window)
        count += 1
    return total_ttr / count if count else float('nan')

def ensure_analysis_dir():
    ANALYSIS_DIR.mkdir(parents=True, exist_ok=True)

def iter_text_files_recursive(folder: Path, label: str) -> Iterable[Dict]:
    """Recursively yield metadata for every .txt under folder"""
    if not folder.exists():
        print(f"⚠️  Folder not found: {folder}", file=sys.stderr)
        return
    for p in sorted(folder.rglob("*.txt")):
        try:
            text = p.read_text(encoding="utf-8", errors="ignore")
        except Exception as e:
            print(f"❌ Failed reading {p}: {e}", file=sys.stderr)
            continue
        yield {
            "filename": p.name,
            "filepath": str(p.resolve()),
            "corpus": label,
            "text": text
        }

def iter_text_files_from_index(index_csv: Path, base_dir: Path, label: str, filename_col_candidates=None) -> Iterable[Dict]:
    """
    If a metadata CSV exists, attempt to read file paths / filenames and yield file contents.
    `filename_col_candidates` is a list of column names to try for path/filename.
    """
    if filename_col_candidates is None:
        filename_col_candidates = ["filepath","path","file","filename","file_path","relative_path"]

    if not index_csv.exists():
        return

    try:
        df = pd.read_csv(index_csv)
    except Exception as e:
        print(f"⚠️ Could not read index CSV {index_csv}: {e}", file=sys.stderr)
        return

    # find a sensible column that points to files
    col = None
    for c in filename_col_candidates:
        if c in df.columns:
            col = c
            break

    if col is None:
        # try heuristic: any column that endswith 'path' or contains 'file'
        for c in df.columns:
            if 'path' in c.lower() or 'file' in c.lower():
                col = c
                break

    if col is None:
        print(f"⚠️ Could not find a filepath column in {index_csv}. Columns: {list(df.columns)}", file=sys.stderr)
        return

    # iterate rows, attempt to resolve path relative to base_dir if necessary
    for _, row in df.iterrows():
        raw = str(row.get(col, '')).strip()
        if not raw or raw.lower() in ['nan','none']:
            continue
        candidate = Path(raw)
        if not candidate.is_absolute():
            candidate = base_dir / raw
        # fallback: try filename only in subfolders
        if not candidate.exists():
            # try searching under base_dir for the filename
            matches = list(base_dir.rglob(Path(raw).name))
            if matches:
                candidate = matches[0]
        if not candidate.exists():
            print(f"⚠️ Listed file not found: {raw} (tried {candidate})", file=sys.stderr)
            continue
        try:
            txt = candidate.read_text(encoding="utf-8", errors="ignore")
        except Exception as e:
            print(f"❌ Failed reading {candidate}: {e}", file=sys.stderr)
            continue
        yield {
            "filename": candidate.name,
            "filepath": str(candidate.resolve()),
            "corpus": label,
            "text": txt
        }

def build_perdoc_tokens_csv(ai_dir: Path, reg_dir: Path, out_csv: Path, reg_index_csv: Path=None):
    ensure_analysis_dir()
    rows = []

    # AI: recursive
    for meta in iter_text_files_recursive(ai_dir, "AI"):
        toks = tokenize(meta["text"])
        rows.append({
            "filename": meta["filename"],
            "corpus": meta["corpus"],
            "tokens": " ".join(toks),
            "token_count": len(toks),
            "type_count": len(set(toks)),
            "filepath": meta["filepath"]
        })

    # Regular: prefer index CSV if provided
    seen_paths = set()
    if reg_index_csv and reg_index_csv.exists():
        print(f"ℹ️ Using index CSV to locate regular files: {reg_index_csv}")
        for meta in iter_text_files_from_index(reg_index_csv, reg_dir, "Regular"):
            toks = tokenize(meta["text"])
            rows.append({
                "filename": meta["filename"],
                "corpus": meta["corpus"],
                "tokens": " ".join(toks),
                "token_count": len(toks),
                "type_count": len(set(toks)),
                "filepath": meta["filepath"]
            })
            seen_paths.add(str(Path(meta["filepath"]).resolve()))

    # Also include any .txt under reg_dir recursively that weren't found in index (avoid duplicates)
    for meta in iter_text_files_recursive(reg_dir, "Regular"):
        if str(Path(meta["filepath"]).resolve()) in seen_paths:
            continue
        toks = tokenize(meta["text"])
        rows.append({
            "filename": meta["filename"],
            "corpus": meta["corpus"],
            "tokens": " ".join(toks),
            "token_count": len(toks),
            "type_count": len(set(toks)),
            "filepath": meta["filepath"]
        })

    if not rows:
        print("⚠️ No text files found. Aborting CSV write.", file=sys.stderr)
        return pd.DataFrame()

    df = pd.DataFrame(rows)
    df.to_csv(out_csv, index=False, quoting=csv.QUOTE_MINIMAL)
    print(f"✅ Wrote {len(df)} rows to {out_csv}")
    return df

def compute_mattr_all(perdoc_tokens_df: pd.DataFrame, out_csv: Path, window: int = 50):
    ensure_analysis_dir()
    rows = []
    for _, r in perdoc_tokens_df.iterrows():
        toks = (str(r["tokens"]) or "").split()
        mattr = compute_mattr_for_tokens(toks, window=window)
        rows.append({
            "filename": r["filename"],
            "corpus": r["corpus"],
            "mattr": mattr,
            "token_count": int(r.get("token_count", len(toks))),
            "type_count": int(r.get("type_count", len(set(toks))))
        })
    df = pd.DataFrame(rows)
    df.to_csv(out_csv, index=False)
    print(f"✅ Wrote MATTR for {len(df)} docs to {out_csv} (window={window})")
    return df

def compute_doc_level_stats(perdoc_tokens_df: pd.DataFrame):
    stats = []
    for _, r in perdoc_tokens_df.iterrows():
        filepath = r.get("filepath")
        if not filepath:
            stats.append({"filename": r["filename"], "corpus": r["corpus"], "avg_sentence_len": float("nan"), "punc_per_1k": float("nan")})
            continue
        try:
            txt = Path(filepath).read_text(encoding="utf-8", errors="ignore")
        except Exception:
            stats.append({"filename": r["filename"], "corpus": r["corpus"], "avg_sentence_len": float("nan"), "punc_per_1k": float("nan")})
            continue
        sent_lens = sentence_lengths(txt)
        avg_sent = statistics.mean(sent_lens) if sent_lens else float("nan")
        punc_count = count_punctuation(txt)
        tokens = r.get("token_count", 0) or 0
        punc_per_1k = (punc_count / tokens * 1000.0) if tokens else float("nan")
        stats.append({
            "filename": r["filename"],
            "corpus": r["corpus"],
            "avg_sentence_len": avg_sent,
            "punc_per_1k": punc_per_1k
        })
    return pd.DataFrame(stats)

def merge_and_write_summary(perdoc_tokens_df: pd.DataFrame, mattr_df: pd.DataFrame, stats_df: pd.DataFrame, out_csv: Path):
    df = perdoc_tokens_df.merge(mattr_df, on=["filename","corpus"], how="left", suffixes=("", "_mattr"))
    df = df.merge(stats_df, on=["filename","corpus"], how="left")
    perp_path = PERPLEXITY_CSV
    if perp_path.exists():
        try:
            p = pd.read_csv(perp_path)
            if "filename" in p.columns and "corpus" in p.columns and "perplexity" in p.columns:
                df = df.merge(p[["filename","corpus","perplexity"]], on=["filename","corpus"], how="left")
                print(f"ℹ️ Merged perplexity from {perp_path}")
        except Exception as e:
            print(f"⚠️ Failed to read {perp_path}: {e}", file=sys.stderr)
    df.to_csv(out_csv, index=False)
    print(f"✅ Wrote combined summary to {out_csv}")
    return df

def write_examples_markdown(summary_df: pd.DataFrame, out_md: Path, ai_dir: Path, reg_dir: Path, excerpt_chars: int = 800):
    ensure_analysis_dir()
    md_lines = []
    md_lines.append("# Per-document examples — extremes & medians\n")
    md_lines.append("This file shows short excerpts from documents selected by MATTR and perplexity extremes and medians.\n")
    def excerpt_for_row(row):
        path = Path(row.get("filepath")) if "filepath" in row and row.get("filepath") else (ai_dir if row["corpus"]=="AI" else reg_dir) / row["filename"]
        if not path.exists():
            return f"(missing file: {path})"
        txt = path.read_text(encoding="utf-8", errors="ignore").strip()
        if len(txt) <= excerpt_chars:
            return txt
        snippet = txt[:excerpt_chars]
        m = re.search(r"([.!?][\s\n])", txt[excerpt_chars:excerpt_chars+200])
        if m:
            snippet = txt[:excerpt_chars + m.end()]
        return snippet + "\n\n[...trimmed...]\n"
    for corpus in ["AI","Regular"]:
        sdf = summary_df[summary_df["corpus"]==corpus].copy()
        if sdf.empty:
            md_lines.append(f"## {corpus} — no documents found\n")
            continue
        md_lines.append(f"## {corpus}\n")
        md_lines.append("### MATTR\n")
        sdf_mattr = sdf.dropna(subset=["mattr"]).sort_values("mattr")
        if not sdf_mattr.empty:
            for label, dfsel in [("Lowest MATTR", sdf_mattr.head(3)), ("Highest MATTR", sdf_mattr.tail(3)), ("Median MATTR", sdf_mattr.iloc[[len(sdf_mattr)//2]] )]:
                md_lines.append(f"#### {label}\n")
                for _, row in dfsel.iterrows():
                    md_lines.append(f"- **{row['filename']}** — MATTR={row['mattr']:.4f}, tokens={int(row.get('token_count',0))}\n")
                    md_lines.append("```text\n" + excerpt_for_row(row) + "\n```\n")
        else:
            md_lines.append("No MATTR values available for this corpus.\n")
        if "perplexity" in sdf.columns and sdf["perplexity"].notna().any():
            md_lines.append("### Perplexity\n")
            sdf_p = sdf.dropna(subset=["perplexity"]).sort_values("perplexity")
            for label, dfsel in [("Lowest perplexity", sdf_p.head(3)), ("Highest perplexity", sdf_p.tail(3)), ("Median perplexity", sdf_p.iloc[[len(sdf_p)//2]] )]:
                md_lines.append(f"#### {label}\n")
                for _, row in dfsel.iterrows():
                    md_lines.append(f"- **{row['filename']}** — perplexity={row['perplexity']}, MATTR={row.get('mattr', float('nan'))}\n")
                    md_lines.append("```text\n" + excerpt_for_row(row) + "\n```\n")
        md_lines.append("\n---\n")
    out_md.write_text("\n".join(md_lines), encoding="utf-8")
    print(f"✅ Wrote examples to {out_md}")

def main():
    print("🔍 Starting full analysis pipeline (recursive + index-aware)")
    ensure_analysis_dir()
    perdoc_tokens_df = build_perdoc_tokens_csv(AI_DIR, REG_DIR, PERDOC_TOKENS_CSV, reg_index_csv=REG_INDEX_CSV)
    if perdoc_tokens_df.empty:
        print("No documents found. Exiting.")
        return
    mattr_df = compute_mattr_all(perdoc_tokens_df, PERDOC_MATTR_CSV, window=MATTR_WINDOW)
    stats_df = compute_doc_level_stats(perdoc_tokens_df)
    summary_df = merge_and_write_summary(perdoc_tokens_df, mattr_df, stats_df, PERDOC_SUMMARY_CSV)
    if "filepath" not in summary_df.columns and "filepath" in perdoc_tokens_df.columns:
        summary_df = summary_df.merge(perdoc_tokens_df[["filename","corpus","filepath"]], on=["filename","corpus"], how="left")
    write_examples_markdown(summary_df, EXAMPLES_MD, AI_DIR, REG_DIR, excerpt_chars=EXCERPT_CHARS)

    print("\nSummary stats by corpus:")
    for corpus in ["AI","Regular"]:
        s = summary_df[summary_df["corpus"]==corpus]
        if s.empty:
            print(f" - {corpus}: no docs")
            continue
        print(f" - {corpus}: docs={len(s)}, mean MATTR={s['mattr'].mean():.4f} (sd={s['mattr'].std():.4f}), mean tokens={int(s['token_count'].mean())}")
        if "perplexity" in s.columns and s["perplexity"].notnull().any():
            print(f"    mean perplexity={s['perplexity'].mean():.2f}")
    print("\nAll outputs written to:", ANALYSIS_DIR.resolve())

if __name__ == "__main__":
    main()

#!/usr/bin/env python3
"""
collect_ai_metrics.py

Scan two folders of article text files and compute lightweight metrics per file,
including an optional neural perplexity (if transformers+torch installed) or a
fallback unigram-perplexity otherwise.

Output CSV: ~/Desktop/text_analysis_code/output/ai_text_metrics.csv

Columns:
filename, publication, path, words, tokens, avg_sentence_len, ttr,
repeated_bigram_ratio, token_repetition_rate, punctuation_excess, hedge_ratio,
perplexity, perplexity_type

Run:
    python collect_ai_metrics.py

Note:
- Neural perplexity requires `transformers` and `torch` installed. If unavailable,
  the script computes unigram-based perplexity as a baseline.
"""
from __future__ import annotations
import os
import re
import csv
import math
import time
import json
import hashlib
from collections import Counter, defaultdict
from typing import List, Tuple, Dict, Optional

# ----- Config -----
OUTPUT_BASE = os.path.join(os.path.expanduser("~"), "Desktop", "text_analysis_code", "output")
FOLDERS = {
    "AI-Assisted": os.path.join(OUTPUT_BASE, "AI-Assisted"),
    "regular": os.path.join(OUTPUT_BASE, "regular_articles"),
}
CSV_OUT = os.path.join(OUTPUT_BASE, "ai_text_metrics.csv")

# Hedging words (small set)
HEDGING_WORDS = {
    "may","might","could","seem","seems","appears","appeared","suggests","suggested",
    "likely","unlikely","possibly","probably","reportedly","reports","according",
    "allegedly","indicates","indicated","would","seemingly","apparently"
}

# Tokenization regex (keeps apostrophes inside words)
WORD_RE = re.compile(r"[A-Za-z0-9']+")

# Optional: try to import transformers-based LM for real perplexity
USE_TRANSFORMERS = False
_TRANSFORMERS_OK = False
try:
    from transformers import GPT2TokenizerFast, GPT2LMHeadModel
    import torch
    _TRANSFORMERS_OK = True
    # small guard: prefer "gpt2" model (downloads if missing)
    USE_TRANSFORMERS = True
except Exception:
    USE_TRANSFORMERS = False
    _TRANSFORMERS_OK = False

# If transformers is available, we will lazily load the model when needed.
_gpt2_tokenizer = None
_gpt2_model = None

# ----- Text helpers -----
def read_text_file(path: str) -> str:
    """Read file, try to extract article body (assumes header block then blank line then body)."""
    with open(path, "r", encoding="utf-8", errors="ignore") as fh:
        content = fh.read()
    # try to split after the first blank line following the header lines (Title, BylineMatch, Date..., Source URL)
    parts = content.split("\n\n", 1)
    if len(parts) == 2:
        body = parts[1].strip()
    else:
        # fallback: try to remove the first few lines if they look like header
        lines = content.splitlines()
        if len(lines) > 6 and lines[0].lower().startswith("title:"):
            body = "\n".join(lines[6:]).strip()
        else:
            body = content.strip()
    return body

def tokenize_words(text: str) -> List[str]:
    return WORD_RE.findall(text)

def split_sentences(text: str) -> List[str]:
    # naive sentence splitter using punctuation end markers
    parts = re.split(r'(?<=[.!?])\s+', text.strip())
    parts = [p.strip() for p in parts if p.strip()]
    return parts

def compute_repeated_bigram_ratio(tokens: List[str]) -> float:
    if len(tokens) < 4:
        return 0.0
    bigrams = ["%s %s" % (tokens[i], tokens[i+1]) for i in range(len(tokens)-1)]
    c = Counter(bigrams)
    repeated = sum(1 for _, ct in c.items() if ct > 1)
    return repeated / max(1, len(bigrams))

def token_repetition_rate(tokens: List[str]) -> float:
    if not tokens:
        return 0.0
    c = Counter([t.lower() for t in tokens])
    repeated_tokens = sum(1 for tok,ct in c.items() if ct > 1 for _ in [1])  # count unique tokens repeated
    # proportion of tokens that are repeats (count tokens that occur more than once divided by total tokens)
    repeat_token_instances = sum(ct for tok,ct in c.items() if ct > 1)
    return repeat_token_instances / max(1, len(tokens))

def punctuation_excess(text: str, n_words: int) -> float:
    exclam = text.count("!")
    ellipses = text.count("...")
    return (exclam + ellipses) / max(1, n_words)

def hedge_ratio(tokens: List[str]) -> float:
    if not tokens:
        return 0.0
    lc = [t.lower() for t in tokens]
    count = sum(1 for t in lc if t in HEDGING_WORDS)
    return count / max(1, len(lc)) * 100.0  # per 100 words

# ----- Perplexity helpers -----
def initialize_gpt2():
    """Lazy-load GPT-2 tokenizer & model (small)."""
    global _gpt2_tokenizer, _gpt2_model, _TRANSFORMERS_OK
    if not _TRANSFORMERS_OK:
        raise RuntimeError("transformers/torch not available")
    if _gpt2_tokenizer is None or _gpt2_model is None:
        print("Loading GPT-2 tokenizer and model (this may take a while and download ~500MB)...")
        _gpt2_tokenizer = GPT2TokenizerFast.from_pretrained("gpt2")
        _gpt2_model = GPT2LMHeadModel.from_pretrained("gpt2")
        _gpt2_model.eval()
        if torch.cuda.is_available():
            _gpt2_model.to("cuda")
    return _gpt2_tokenizer, _gpt2_model

def perplexity_with_gpt2(text: str, max_length: int = 512) -> Optional[float]:
    """Compute pseudo-perplexity using GPT-2 by chunking text if necessary.
    Returns float perplexity, or None on error.
    """
    try:
        tokenizer, model = initialize_gpt2()
    except Exception:
        return None
    import torch
    enc = tokenizer(text, return_tensors="pt", truncation=False)
    input_ids = enc["input_ids"][0]
    # chunk if too long
    stride = max_length // 2
    n = input_ids.size(0)
    if n == 0:
        return None
    lls = []
    for i in range(0, n, stride):
        begin_loc = max(i - (max_length - stride), 0)
        end_loc = min(i + stride, n)
        input_ids_chunk = input_ids[begin_loc:end_loc].unsqueeze(0)
        target_ids = input_ids_chunk.clone()
        # mask out tokens we don't score
        target_ids[:, : i - begin_loc] = -100
        if torch.cuda.is_available():
            input_ids_chunk = input_ids_chunk.to("cuda")
            target_ids = target_ids.to("cuda")
        with torch.no_grad():
            outputs = model(input_ids_chunk, labels=target_ids)
            neg_log_likelihood = outputs.loss.item() * (target_ids != -100).sum().item()
        lls.append((neg_log_likelihood, (target_ids != -100).sum().item()))
        if end_loc == n:
            break
    # sum negative log likelihoods and token counts
    total_nll = sum(x[0] for x in lls)
    total_tokens = sum(x[1] for x in lls)
    if total_tokens == 0:
        return None
    ppl = math.exp(total_nll / total_tokens)
    return float(ppl)

def build_unigram_model(all_tokens: List[str]) -> Dict[str, float]:
    """Return unigram probability dict with add-k smoothing (k=1)."""
    c = Counter([t.lower() for t in all_tokens])
    V = len(c)
    total = sum(c.values())
    probs = {}
    for tok,ct in c.items():
        probs[tok] = (ct + 1) / (total + V)  # Laplace smoothing
    probs["_UNK"] = 1.0 / (total + V)
    return probs

def perplexity_with_unigram(tokens: List[str], unigram_probs: Dict[str, float]) -> float:
    """Compute perplexity based on unigram probabilities (fallback)."""
    if not tokens:
        return float("nan")
    logprob = 0.0
    for t in tokens:
        p = unigram_probs.get(t.lower(), unigram_probs.get("_UNK", 1e-12))
        logprob += math.log(max(p, 1e-12))
    avg_neg_logprob = -logprob / len(tokens)
    return math.exp(avg_neg_logprob)

# ----- File discovery -----
def discover_text_files() -> List[Tuple[str, str, str]]:
    """
    Return list of tuples (filename, publication, full_path)
    publication is either 'AI-Assisted' or 'regular' (folder key)
    """
    files = []
    for pub_label, root in FOLDERS.items():
        if not os.path.isdir(root):
            continue
        for dirpath, dirnames, filenames in os.walk(root):
            for fn in filenames:
                if not fn.lower().endswith(".txt"):
                    continue
                full = os.path.join(dirpath, fn)
                files.append((fn, pub_label, full))
    # sort for deterministic order
    files.sort()
    return files

# ----- Main processing -----
def process_all_and_write_csv(csv_path: str):
    files = discover_text_files()
    if not files:
        print("No text files found in configured folders. Checked:", FOLDERS)
        return

    # read all files first to build unigram model (fallback)
    print(f"Found {len(files)} files. Building unigram model (fallback) ...")
    all_tokens = []
    file_bodies = {}
    for fn, pub, full in files:
        try:
            body = read_text_file(full)
            file_bodies[full] = body
            toks = tokenize_words(body)
            all_tokens.extend(toks)
        except Exception:
            file_bodies[full] = ""
    unigram_probs = build_unigram_model(all_tokens) if all_tokens else {"_UNK": 1.0}

    # if transformers available, attempt to initialize once (may download)
    ppl_type = "unigram"
    if USE_TRANSFORMERS:
        try:
            initialize_gpt2()
            ppl_type = "gpt2"
            print("GPT-2 available: neural perplexity will be computed (may be slow).")
        except Exception:
            ppl_type = "unigram"
            print("Transformers present but GPT-2 failed to load; falling back to unigram perplexity.")

    # prepare CSV
    header = [
        "filename", "publication", "path",
        "word_count", "token_count", "avg_sentence_len", "ttr",
        "repeated_bigram_ratio", "token_repetition_rate",
        "punctuation_excess", "hedge_ratio",
        "perplexity", "perplexity_type"
    ]
    os.makedirs(os.path.dirname(csv_path), exist_ok=True)
    with open(csv_path, "w", newline="", encoding="utf-8") as outf:
        writer = csv.DictWriter(outf, fieldnames=header)
        writer.writeheader()
        # iterate files
        try:
            from tqdm import tqdm as _tqdm
            iterator = _tqdm(files, desc="Processing files")
        except Exception:
            iterator = files
        for fn, pub, full in iterator:
            body = file_bodies.get(full, "")
            tokens = tokenize_words(body)
            n_words = len(tokens)
            sents = split_sentences(body)
            n_sents = max(1, len(sents))
            avg_sentence_len = (n_words / n_sents) if n_words else 0.0
            uniq = len(set(t.lower() for t in tokens))
            ttr = (uniq / n_words) if n_words else 0.0
            repeated_bigram_ratio = compute_repeated_bigram_ratio([t.lower() for t in tokens])
            token_rep_rate = token_repetition_rate(tokens)
            punct_excess = punctuation_excess(body, n_words)
            hedge = hedge_ratio(tokens)

            # perplexity: try neural first if enabled, else unigram fallback
            ppl_value = None
            ppl_used = "none"
            if ppl_type == "gpt2":
                try:
                    ppl = perplexity_with_gpt2(body)
                    if ppl is None:
                        # fallback to unigram
                        ppl = perplexity_with_unigram(tokens, unigram_probs)
                        ppl_used = "unigram"
                    else:
                        ppl_used = "gpt2"
                    ppl_value = float(ppl)
                except Exception:
                    # fallback
                    ppl_value = float(perplexity_with_unigram(tokens, unigram_probs))
                    ppl_used = "unigram"
            else:
                ppl_value = float(perplexity_with_unigram(tokens, unigram_probs))
                ppl_used = "unigram"

            row = {
                "filename": fn,
                "publication": pub,
                "path": full,
                "word_count": n_words,
                "token_count": n_words,
                "avg_sentence_len": round(avg_sentence_len, 3),
                "ttr": round(ttr, 4),
                "repeated_bigram_ratio": round(repeated_bigram_ratio, 5),
                "token_repetition_rate": round(token_rep_rate, 5),
                "punctuation_excess": round(punct_excess, 6),
                "hedge_ratio": round(hedge, 4),
                "perplexity": round(ppl_value, 6) if (ppl_value is not None and not math.isnan(ppl_value)) else "",
                "perplexity_type": ppl_used,
            }
            writer.writerow(row)
    print("Wrote metrics CSV to:", csv_path)

if __name__ == "__main__":
    start = time.time()
    process_all_and_write_csv(CSV_OUT)
    print("Done in %.1fs" % (time.time() - start))

# run_sites.py
"""
Runner for the enhanced scraper. Use --debug for debug-html saving and verbose info.
"""

import os
import argparse
from scraper import SiteScraper, fingerprint_from_file, save_debug_html, append_metadata_row, ensure_csv_header

OUTPUT_BASE = "/Users/sofiagiannuzzi/Desktop/text_analysis_code/output"
CSV_PATH = os.path.join(OUTPUT_BASE, "articles_index.csv")

SITES = [
    {
        "name": "Cape Cod Times",
        "base_url": "https://eu.capecodtimes.com/",
        "domain_folder": "cape_code",
        # seed pages: section pages that list articles (helps discover many urls)
        "seed_pages": [
            "https://eu.capecodtimes.com/",
            "https://eu.capecodtimes.com/section/news",
            "https://eu.capecodtimes.com/section/entertainment",
            "https://eu.capecodtimes.com/section/community"
        ],
    },
    {
        "name": "Patriot Ledger",
        "base_url": "https://eu.patriotledger.com/",
        "domain_folder": "patriot",
        "seed_pages": [
            "https://eu.patriotledger.com/",
            "https://eu.patriotledger.com/news",
            "https://eu.patriotledger.com/section/local"
        ],
    },
    {
        "name": "Metrowest Daily News",
        "base_url": "https://eu.metrowestdailynews.com/",
        "domain_folder": "metrowest",
        "seed_pages": [
            "https://eu.metrowestdailynews.com/",
            "https://eu.metrowestdailynews.com/news",
            "https://eu.metrowestdailynews.com/section/community"
        ],
    },
    {
        "name": "Wicked Local",
        "base_url": "https://eu.wickedlocal.com/",
        "domain_folder": "wicked",
        "seed_pages": [
            "https://eu.wickedlocal.com/",
            "https://eu.wickedlocal.com/news",
            "https://eu.wickedlocal.com/section/entertainment"
        ],
    },
]

def build_shared_fingerprints(output_base: str) -> set:
    shared = set()
    base_dir = os.path.join(output_base, "regular_articles")
    if not os.path.exists(base_dir):
        return shared
    for root, dirs, files in os.walk(base_dir):
        for fn in files:
            if not fn.lower().endswith(".txt"):
                continue
            path = os.path.join(root, fn)
            fp = fingerprint_from_file(path)
            if fp:
                shared.add(fp)
    return shared

def main(target_each=250, debug=False):
    os.makedirs(OUTPUT_BASE, exist_ok=True)

    shared_fingerprints = build_shared_fingerprints(OUTPUT_BASE)
    print(f"Loaded {len(shared_fingerprints)} existing fingerprints from disk.")

    session = None
    for site in SITES:
        print(f"\n=== Starting: {site['name']} ===")
        s = SiteScraper(site, OUTPUT_BASE, CSV_PATH, shared_fingerprints, session=session, debug=debug)
        collected = s.collect(max_articles=target_each)
        print(f"Collected {collected} articles for {site['name']} (target {target_each}).")

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--target", "-t", type=int, default=250, help="articles per site")
    parser.add_argument("--debug", action="store_true", help="save debug html for skipped pages and verbose logs")
    args = parser.parse_args()
    main(target_each=args.target, debug=args.debug)

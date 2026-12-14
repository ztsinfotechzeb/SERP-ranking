"""Module 2 - Competitor Backlink Gap Finder.

Finds websites that link to 2+ of your competitors but NOT to zebratechies.com.
Those are your warmest outreach prospects.

Inputs:
  data/competitors/<folder>/*.csv   backlink exports for each competitor
                                    (folder names are set in config.yaml)
  data/imports/*.csv + monitor DB   your own backlinks (to exclude)

Optional: set OPR_API_KEY (free at openpagerank.com) to add an authority score.

Usage (Windows):  py gap_finder.py
                  py gap_finder.py --min 3
"""
import argparse
import csv
import os
import sqlite3
import sys
from collections import defaultdict
from datetime import datetime

import requests

from common import base_dir, domain_matches, list_csvs, load_config, read_link_csv

DB_PATH = os.path.join(base_dir("data"), "backlinks.sqlite")


def my_referring_domains(my_domain):
    domains = set()
    for path in list_csvs(base_dir("data", "imports")):
        try:
            domains.update(r["source_domain"] for r in read_link_csv(path))
        except ValueError as e:
            print(f"  SKIPPED {e}")
    if os.path.exists(DB_PATH):
        con = sqlite3.connect(DB_PATH)
        try:
            domains.update(d for (d,) in con.execute("SELECT DISTINCT source_domain FROM links"))
        except sqlite3.OperationalError:
            pass
        con.close()
    return {d for d in domains if not domain_matches(d, my_domain)}


def competitor_links(competitors):
    """{referring_domain: {competitor: [example pages]}}"""
    found = defaultdict(lambda: defaultdict(list))
    for folder, comp_domain in competitors.items():
        files = list_csvs(base_dir("data", "competitors", folder))
        if not files:
            print(f"  {folder} ({comp_domain}): no CSV files yet")
            continue
        n = 0
        for path in files:
            try:
                rows = read_link_csv(path)
            except ValueError as e:
                print(f"  SKIPPED {e}")
                continue
            for r in rows:
                dom = r["source_domain"]
                if domain_matches(dom, comp_domain):
                    continue  # the competitor's own internal links
                pages = found[dom][comp_domain]
                if r["source_url"] and len(pages) < 3 and r["source_url"] not in pages:
                    pages.append(r["source_url"])
                elif not r["source_url"] and not pages:
                    pages.append("")
                n += 1
        print(f"  {folder} ({comp_domain}): {n} links from "
              f"{sum(1 for d in found if comp_domain in found[d])} domains")
    return found


def open_pagerank(domains):
    key = os.environ.get("OPR_API_KEY")
    if not key or not domains:
        return {}
    scores = {}
    domains = list(domains)
    for i in range(0, len(domains), 100):
        batch = domains[i:i + 100]
        try:
            r = requests.get("https://openpagerank.com/api/v1.0/getPageRank",
                             params=[("domains[]", d) for d in batch],
                             headers={"API-OPR": key}, timeout=30)
            r.raise_for_status()
            for item in r.json().get("response", []):
                if item.get("status_code") == 200:
                    scores[item["domain"]] = item.get("page_rank_decimal")
        except (requests.RequestException, ValueError) as e:
            print(f"  Open PageRank failed ({e}); continuing without scores")
            break
    return scores


def main():
    cfg = load_config()
    gcfg = cfg.get("gap_finder", {})
    ap = argparse.ArgumentParser(description="Competitor backlink gap finder")
    ap.add_argument("--min", type=int, default=gcfg.get("min_competitors", 2),
                    help="minimum number of competitors a domain must link to")
    args = ap.parse_args()

    my_domain = cfg["my_site"]["domain"]
    competitors = cfg.get("competitors") or {}
    print("=" * 60 + f"\nBACKLINK GAP FINDER - {my_domain}\n" + "=" * 60)

    print("\n[1] Your current referring domains")
    mine = my_referring_domains(my_domain)
    print(f"  {len(mine)} domains already link to you")

    print("\n[2] Competitor backlinks")
    found = competitor_links(competitors)

    excluded = [d.lower() for d in gcfg.get("exclude_domains", [])]
    comp_domains = list(competitors.values())
    gap = []
    for dom, comps in found.items():
        if len(comps) < args.min or dom in mine:
            continue
        if any(domain_matches(dom, x) for x in excluded + comp_domains + [my_domain]):
            continue
        gap.append((dom, comps))

    print(f"\n[3] {len(gap)} gap domains (link to {args.min}+ competitors, not to you)")
    scores = open_pagerank([d for d, _ in gap])
    if scores:
        print(f"  Authority scores added for {len(scores)} domains")

    gap.sort(key=lambda g: (-len(g[1]), -(scores.get(g[0]) or 0), g[0]))
    path = os.path.join(base_dir("reports"),
                        f"backlink_gap_{datetime.now().strftime('%Y-%m-%d_%H%M')}.csv")
    with open(path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(["referring_domain", "competitors_linked", "competitors", "open_pagerank",
                    "example_page_1", "example_page_2", "example_page_3",
                    "status", "notes"])
        for dom, comps in gap:
            examples = [p for pages in comps.values() for p in pages if p][:3]
            examples += [""] * (3 - len(examples))
            w.writerow([dom, len(comps), "; ".join(sorted(comps)), scores.get(dom, ""),
                        *examples, "To review", ""])

    for dom, comps in gap[:15]:
        print(f"    {len(comps)} competitors  {dom}")
    print(f"\n  Report: {path}")


if __name__ == "__main__":
    sys.exit(main())

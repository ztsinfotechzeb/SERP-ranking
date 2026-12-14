"""Module 1 - Backlink Monitor.

1. Imports your known backlinks from CSV exports in data/imports/
   (and from the Bing Webmaster Tools API if BING_API_KEY is set).
2. Visits every linking page and checks that the link to your site is still there,
   whether it is dofollow/nofollow, its anchor text and whether the page is noindex.
3. Compares with the previous check and reports LOST, RECOVERED and CHANGED links.

Usage (Windows):  py monitor.py                 import + check everything
                  py monitor.py --import-only
                  py monitor.py --check-only --limit 50
"""
import argparse
import csv
import os
import sqlite3
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup

from common import (base_dir, domain_matches, list_csvs, load_config, normalize_domain,
                    read_link_csv)

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/126.0 Safari/537.36 BacklinkMonitor/1.0")
DB_PATH = os.path.join(base_dir("data"), "backlinks.sqlite")

LIVE_STATES = ("LIVE_DOFOLLOW", "LIVE_NOFOLLOW")


def db():
    con = sqlite3.connect(DB_PATH)
    con.executescript("""
        CREATE TABLE IF NOT EXISTS links (
            source_url TEXT PRIMARY KEY,
            source_domain TEXT,
            expected_target TEXT,
            expected_anchor TEXT,
            origin TEXT,
            first_seen TEXT
        );
        CREATE TABLE IF NOT EXISTS checks (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            source_url TEXT,
            checked_at TEXT,
            http_status INTEGER,
            state TEXT,
            target_url TEXT,
            anchor TEXT,
            rel TEXT,
            noindex INTEGER,
            note TEXT
        );
        CREATE INDEX IF NOT EXISTS idx_checks_src ON checks(source_url, id);
    """)
    return con


# ---------------------------------------------------------------- importing
def import_csvs(con):
    folder = base_dir("data", "imports")
    files = list_csvs(folder)
    if not files:
        print(f"  No CSV files in {folder}")
    added = 0
    now = datetime.now().isoformat(timespec="seconds")
    for path in files:
        try:
            rows = read_link_csv(path)
        except ValueError as e:
            print(f"  SKIPPED {e}")
            continue
        with_url = [r for r in rows if r["source_url"]]
        if rows and not with_url:
            print(f"  {os.path.basename(path)}: domain-only export ({len(rows)} domains) - "
                  "used by the gap finder, cannot be page-checked")
            continue
        for r in with_url:
            cur = con.execute(
                "INSERT OR IGNORE INTO links VALUES (?,?,?,?,?,?)",
                (r["source_url"], r["source_domain"], r["target_url"], r["anchor"],
                 os.path.basename(path), now))
            added += cur.rowcount
        print(f"  {os.path.basename(path)}: {len(with_url)} links read")
    con.commit()
    return added


def import_bing(con, cfg):
    """Pull inbound links from Bing Webmaster Tools API (GetLinkCounts + GetUrlLinks)."""
    key = os.environ.get("BING_API_KEY")
    site = cfg["my_site"].get("bing_site_url")
    if not key or not site:
        return 0
    api = "https://ssl.bing.com/webmaster/api.svc/json/"
    now = datetime.now().isoformat(timespec="seconds")
    added = 0
    try:
        page, targets = 0, []
        while True:
            r = requests.get(api + "GetLinkCounts",
                             params={"siteUrl": site, "page": page, "apikey": key}, timeout=30)
            r.raise_for_status()
            d = r.json().get("d") or {}
            targets += [x["Url"] for x in d.get("Links", [])]
            page += 1
            if page >= d.get("TotalPages", 0) or page > 50:
                break
        for target in targets:
            page = 0
            while True:
                r = requests.get(api + "GetUrlLinks",
                                 params={"siteUrl": site, "link": target, "page": page,
                                         "apikey": key}, timeout=30)
                r.raise_for_status()
                d = r.json().get("d") or {}
                for item in d.get("Details", []):
                    src = item.get("Url", "")
                    if not src:
                        continue
                    cur = con.execute(
                        "INSERT OR IGNORE INTO links VALUES (?,?,?,?,?,?)",
                        (src, normalize_domain(src), target, item.get("AnchorText", ""),
                         "bing_api", now))
                    added += cur.rowcount
                page += 1
                if page >= d.get("TotalPages", 0) or page > 50:
                    break
                time.sleep(0.5)
        con.commit()
        print(f"  Bing API: {len(targets)} target pages, {added} new links")
    except (requests.RequestException, ValueError, KeyError) as e:
        print(f"  Bing API failed ({e}). Check BING_API_KEY and bing_site_url.")
    return added


# ---------------------------------------------------------------- checking
def check_page(source_url, my_domain, timeout, max_bytes):
    res = {"http_status": None, "state": "ERROR", "target_url": "", "anchor": "",
           "rel": "", "noindex": 0, "note": ""}
    try:
        with requests.get(source_url, headers={"User-Agent": UA}, timeout=timeout,
                          stream=True, allow_redirects=True) as r:
            res["http_status"] = r.status_code
            if r.status_code >= 400:
                res["state"] = "LOST_PAGE_GONE" if r.status_code in (404, 410) else "ERROR"
                res["note"] = f"HTTP {r.status_code}"
                return res
            if "html" not in r.headers.get("Content-Type", "html").lower():
                res["note"] = "not an HTML page"
                return res
            body = b""
            for chunk in r.iter_content(65536):
                body += chunk
                if len(body) > max_bytes:
                    res["note"] = "page too large, partly read"
                    break
            final_url = r.url
            x_robots = r.headers.get("X-Robots-Tag", "").lower()
    except requests.RequestException as e:
        res["note"] = type(e).__name__
        return res

    soup = BeautifulSoup(body, "html.parser")
    meta = soup.find("meta", attrs={"name": lambda v: v and v.lower() in ("robots", "googlebot")})
    content = (meta.get("content", "") if meta else "").lower()
    res["noindex"] = int("noindex" in content or "noindex" in x_robots)
    page_nofollow = "nofollow" in content

    found = []
    for a in soup.find_all("a", href=True):
        href = urljoin(final_url, a["href"].strip())
        if href.startswith("http") and domain_matches(href, my_domain):
            rel = " ".join(a.get("rel", [])).lower()
            found.append((href, a.get_text(" ", strip=True)[:150] or "[image/empty]", rel))
    if not found:
        res["state"] = "LOST_LINK_REMOVED"
        if final_url.rstrip("/") != source_url.rstrip("/"):
            res["note"] = f"redirected to {final_url}"
        return res

    # Prefer a followed link if the page has several.
    found.sort(key=lambda f: any(x in f[2] for x in ("nofollow", "ugc", "sponsored")))
    href, anchor, rel = found[0]
    nofollow = page_nofollow or any(x in rel for x in ("nofollow", "ugc", "sponsored"))
    res.update(state="LIVE_NOFOLLOW" if nofollow else "LIVE_DOFOLLOW",
               target_url=href, anchor=anchor, rel=rel or ("page-nofollow" if page_nofollow else ""))
    if len(found) > 1:
        res["note"] = f"{len(found)} links to your site on this page"
    return res


def last_check(con, src):
    return con.execute("SELECT state, anchor, rel FROM checks WHERE source_url=? "
                       "ORDER BY id DESC LIMIT 1", (src,)).fetchone()


def describe_change(prev, cur):
    if prev is None:
        return "NEW" if cur["state"] in LIVE_STATES else ""
    p_state, p_anchor, p_rel = prev
    if p_state in LIVE_STATES and cur["state"].startswith("LOST"):
        return "LOST"
    if p_state not in LIVE_STATES and cur["state"] in LIVE_STATES:
        return "RECOVERED"
    if p_state in LIVE_STATES and cur["state"] in LIVE_STATES:
        if p_state != cur["state"]:
            return "NOW_NOFOLLOW" if cur["state"] == "LIVE_NOFOLLOW" else "NOW_DOFOLLOW"
        if (p_anchor or "") != cur["anchor"]:
            return "ANCHOR_CHANGED"
    return ""


def run_checks(con, cfg, limit=None):
    mcfg = cfg.get("monitor", {})
    my_domain = cfg["my_site"]["domain"]
    links = con.execute("SELECT source_url, source_domain FROM links ORDER BY source_domain").fetchall()
    if limit:
        links = links[:limit]
    if not links:
        print("  Nothing to check. Add backlink CSV exports to data/imports/ first.")
        return
    print(f"  Checking {len(links)} linking pages ...")
    now = datetime.now().isoformat(timespec="seconds")
    results = []
    with ThreadPoolExecutor(max_workers=mcfg.get("workers", 4)) as pool:
        futs = {pool.submit(check_page, src, my_domain, mcfg.get("timeout_seconds", 20),
                            int(mcfg.get("max_page_mb", 3) * 1024 * 1024)): (src, dom)
                for src, dom in links}
        for i, fut in enumerate(as_completed(futs), 1):
            src, dom = futs[fut]
            results.append((src, dom, fut.result()))
            if i % 25 == 0 or i == len(futs):
                print(f"    {i}/{len(futs)} done")

    stamp = datetime.now().strftime("%Y-%m-%d_%H%M")
    reports = base_dir("reports")
    full_path = os.path.join(reports, f"backlinks_{stamp}.csv")
    change_path = os.path.join(reports, f"backlink_changes_{stamp}.csv")
    cols = ["source_domain", "source_url", "state", "change", "http_status", "target_url",
            "anchor", "rel", "noindex", "note"]
    counts, changes = {}, []
    with open(full_path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(cols)
        for src, dom, r in sorted(results, key=lambda x: (x[2]["state"], x[1])):
            change = describe_change(last_check(con, src), r)
            row = [dom, src, r["state"], change, r["http_status"], r["target_url"],
                   r["anchor"], r["rel"], r["noindex"], r["note"]]
            w.writerow(row)
            counts[r["state"]] = counts.get(r["state"], 0) + 1
            if change:
                changes.append(row)
            con.execute("INSERT INTO checks (source_url, checked_at, http_status, state, "
                        "target_url, anchor, rel, noindex, note) VALUES (?,?,?,?,?,?,?,?,?)",
                        (src, now, r["http_status"], r["state"], r["target_url"],
                         r["anchor"], r["rel"], r["noindex"], r["note"]))
    con.commit()
    with open(change_path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(cols)
        w.writerows(changes)

    print("\n  SUMMARY")
    for state in sorted(counts):
        print(f"    {state:<20} {counts[state]}")
    lost = [c for c in changes if c[3] == "LOST"]
    if lost:
        print(f"\n  !! {len(lost)} LINKS LOST since last check:")
        for c in lost[:20]:
            print(f"     - {c[1]}  ({c[2]})")
    print(f"\n  Full report : {full_path}\n  Changes only: {change_path}")


def main():
    ap = argparse.ArgumentParser(description="Backlink monitor")
    ap.add_argument("--import-only", action="store_true")
    ap.add_argument("--check-only", action="store_true")
    ap.add_argument("--limit", type=int, help="check only the first N pages (testing)")
    args = ap.parse_args()

    cfg = load_config()
    con = db()
    print("=" * 60 + f"\nBACKLINK MONITOR - {cfg['my_site']['domain']}\n" + "=" * 60)
    if not args.check_only:
        print("\n[1] Importing backlinks")
        n = import_csvs(con) + import_bing(con, cfg)
        total = con.execute("SELECT COUNT(*) FROM links").fetchone()[0]
        print(f"  {n} new, {total} linking pages tracked in total")
    if not args.import_only:
        print("\n[2] Checking links")
        run_checks(con, cfg, args.limit)
    con.close()


if __name__ == "__main__":
    sys.exit(main())

"""Shared helpers: config loading, domain normalising and flexible CSV import.

The CSV reader accepts backlink exports from Ahrefs Webmaster Tools / Ahrefs free
backlink checker (UTF-16, tab separated), Google Search Console "Links" exports,
Bing Webmaster Tools exports and any plain CSV with a recognisable header.
"""
import csv
import io
import os
from urllib.parse import urlparse

import yaml

BASE_DIR = os.path.dirname(os.path.abspath(__file__))

# Header names we recognise (lower-case). First match wins.
SOURCE_COLS = ["referring page url", "source url", "linking page", "linking pages",
               "url from", "referring page", "source page", "source", "from", "page url",
               "backlink", "url"]
TARGET_COLS = ["target url", "url to", "target page", "target pages", "target", "to",
               "destination url"]
ANCHOR_COLS = ["anchor", "anchor text", "link anchor"]
DOMAIN_COLS = ["referring domain", "linking site", "linking sites", "site", "domain",
               "root domain"]


def load_config():
    with open(os.path.join(BASE_DIR, "config.yaml"), encoding="utf-8") as f:
        return yaml.safe_load(f) or {}


def base_dir(*parts):
    """Folder inside backlink_agent/, created if missing."""
    p = os.path.join(BASE_DIR, *parts)
    os.makedirs(p, exist_ok=True)
    return p


def normalize_domain(value):
    """'https://www.Example.com:443/page' -> 'example.com'."""
    if not value:
        return ""
    value = value.strip()
    if "://" not in value:
        value = "http://" + value
    host = (urlparse(value).hostname or "").lower().rstrip(".")
    return host[4:] if host.startswith("www.") else host


def domain_matches(host, domain):
    """True if host is the domain itself or one of its subdomains."""
    host = normalize_domain(host)
    return host == domain or host.endswith("." + domain)


def _decode(raw):
    if raw.startswith(b"\xff\xfe") or raw.startswith(b"\xfe\xff"):
        return raw.decode("utf-16")
    for enc in ("utf-8-sig", "cp1252"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def _pick(headers, candidates):
    lower = {h.strip().lower(): h for h in headers if h}
    for c in candidates:
        if c in lower:
            return lower[c]
    return None


def read_link_csv(path):
    """Return a list of dicts: source_url, source_domain, target_url, anchor.

    Domain-only exports (e.g. GSC "Top linking sites") give source_url = "".
    """
    with open(path, "rb") as f:
        text = _decode(f.read())
    sample = text[:5000]
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters=",\t;")
    except csv.Error:
        dialect = csv.excel_tab if sample.count("\t") > sample.count(",") else csv.excel
    reader = csv.DictReader(io.StringIO(text), dialect=dialect)
    headers = reader.fieldnames or []

    src_col = _pick(headers, SOURCE_COLS)
    dom_col = _pick(headers, DOMAIN_COLS)
    tgt_col = _pick(headers, TARGET_COLS)
    anc_col = _pick(headers, ANCHOR_COLS)
    if not src_col and not dom_col:
        raise ValueError(f"{os.path.basename(path)}: no source URL or domain column found. "
                         f"Headers seen: {headers}")

    rows = []
    for r in reader:
        src = (r.get(src_col) or "").strip() if src_col else ""
        if src and not src.lower().startswith(("http://", "https://")):
            # Some exports omit the scheme.
            src = "https://" + src if "." in src.split("/")[0] else ""
        dom = normalize_domain(src) if src else normalize_domain(r.get(dom_col) or "")
        if not dom:
            continue
        rows.append({
            "source_url": src,
            "source_domain": dom,
            "target_url": (r.get(tgt_col) or "").strip() if tgt_col else "",
            "anchor": (r.get(anc_col) or "").strip() if anc_col else "",
        })
    return rows


def list_csvs(folder):
    if not os.path.isdir(folder):
        return []
    return sorted(os.path.join(folder, f) for f in os.listdir(folder)
                  if f.lower().endswith((".csv", ".tsv", ".txt")))

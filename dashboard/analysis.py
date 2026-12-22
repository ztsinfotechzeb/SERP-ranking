"""Load SEO exports and calculate every number. No AI in this file."""
import csv
import io
import zipfile
from urllib.parse import urlsplit

import pandas as pd


class ExportError(ValueError):
    """The file is not an export this dashboard understands."""


def decode(raw):
    if raw[:2] in (b"\xff\xfe", b"\xfe\xff"):  # Ahrefs "for Excel" exports
        return raw.decode("utf-16")
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        return raw.decode("cp1252", errors="replace")


def read_table(raw):
    """Read the first table in a CSV/TSV, skipping GA4 '#' comment lines."""
    lines = decode(raw).splitlines()
    while lines and (not lines[0].strip() or lines[0].startswith("#")):
        lines.pop(0)
    # A later '#' line starts another GA4 section.
    end = next((i for i, line in enumerate(lines) if line.startswith("#")), len(lines))
    lines = lines[:end]
    if not lines:
        raise ExportError("File is empty.")
    sep = max(",\t;", key=lines[0].count)
    try:
        df = pd.read_csv(io.StringIO("\n".join(lines)), sep=sep, dtype=str, index_col=False)
    except (pd.errors.ParserError, csv.Error) as exc:
        raise ExportError(f"Cannot read table: {exc}") from exc
    df.columns = [str(c).strip() for c in df.columns]
    return df


def number(series):
    text = series.astype("string").str.replace(r"[,%\s]", "", regex=True)
    return pd.to_numeric(text, errors="coerce").astype(float)


def find(df, *names):
    lower = {c.lower(): c for c in df.columns}
    return next((lower[n] for n in names if n in lower), None)


def page_path(value):
    """Reduce a URL or GA4 path to a comparable path."""
    text = str(value).strip()
    parts = urlsplit(text if "://" in text or text.startswith("/") else "/" + text)
    return (parts.path.rstrip("/") or "/").lower()


# ---------- Google Search Console ----------

GSC_METRICS = ("clicks", "impressions", "position")


def _gsc_table(raw, kind):
    df = read_table(raw)
    names = {"query": ("top queries", "query", "queries"), "page": ("top pages", "page", "pages")}
    key = find(df, *names[kind])
    if not key:
        raise ExportError(f"No '{names[kind][0]}' column. Found: {', '.join(df.columns[:6])}")
    out = pd.DataFrame({kind: df[key].astype("string").str.strip()})
    for metric in GSC_METRICS:
        cols = [c for c in df.columns if c.lower().endswith(metric)]
        if not cols:
            raise ExportError(f"No '{metric}' column. Turn it on in Search Console, then export.")
        out[metric] = number(df[cols[0]])
        if len(cols) > 1:  # Compare export: current period first, previous second
            out[metric + "_prev"] = number(df[cols[1]])
    for c in [c for c in out if c.startswith("position")]:
        out[c] = out[c].mask(out[c] <= 0)
    return out.dropna(subset=[kind]).reset_index(drop=True)


def load_gsc(raw):
    """Return {'query': df, 'page': df} from an export ZIP or a single CSV."""
    found = {}
    if raw[:4] == b"PK\x03\x04":
        try:
            with zipfile.ZipFile(io.BytesIO(raw)) as z:
                for name in z.namelist():
                    kind = {"queries.csv": "query", "pages.csv": "page"}.get(
                        name.rsplit("/", 1)[-1].lower())
                    if kind:
                        found[kind] = _gsc_table(z.read(name), kind)
        except zipfile.BadZipFile as exc:
            raise ExportError("ZIP file is damaged.") from exc
        if not found:
            raise ExportError("ZIP has no Queries.csv or Pages.csv. Export as CSV, not Excel.")
        return found
    header = read_table(raw).columns
    kind = "page" if {"top pages", "page", "pages"} & {c.lower() for c in header} else "query"
    return {kind: _gsc_table(raw, kind)}


def add_previous(cur, prev, key):
    """Join a separately exported previous period. Rows missing on one side count as 0."""
    metrics = [c for c in cur.columns if c != key and not c.endswith("_prev")]
    metrics = [m for m in metrics if m in prev.columns]
    cur = cur[[c for c in cur.columns if not c.endswith("_prev")]]
    out = cur.merge(prev[[key] + metrics], on=key, how="outer", suffixes=("", "_prev"))
    for c in out.columns:
        if c != key and "position" not in c and "rate" not in c:
            out[c] = out[c].fillna(0)
    return out


def gsc_totals(df):
    out = {}
    for suffix in ("", "_prev"):
        if "clicks" + suffix in df:
            clicks, impressions = df["clicks" + suffix].sum(), df["impressions" + suffix].sum()
            out["clicks" + suffix] = clicks
            out["impressions" + suffix] = impressions
            out["ctr" + suffix] = 100 * clicks / impressions if impressions else 0.0
    return out


def with_ctr(df):
    df = df.copy()
    df["ctr_%"] = (100 * df["clicks"] / df["impressions"].where(df["impressions"] > 0)).round(2)
    return df


def drops(df, metric):
    """Rows that lost the most of `metric`, biggest loss first."""
    if metric + "_prev" not in df:
        return df.iloc[0:0]
    df = df.assign(change=df[metric] - df[metric + "_prev"])
    return df[df["change"] < 0].sort_values("change")


def striking_distance(df, min_impressions):
    """Position 4-20 with demand: closest wins."""
    hit = df["position"].between(4, 20) & (df["impressions"] >= min_impressions)
    return with_ctr(df[hit]).sort_values("impressions", ascending=False)


def low_ctr(df, min_impressions, max_ctr=2.0):
    """Page-one rankings that few people click."""
    df = with_ctr(df)
    hit = (df["position"] <= 10) & (df["impressions"] >= min_impressions) & (df["ctr_%"] < max_ctr)
    return df[hit].sort_values("impressions", ascending=False)


# ---------- GA4 ----------

GA4_METRICS = {
    "sessions": ("sessions",),
    "users": ("active users", "total users", "users"),
    "key_events": ("key events", "conversions"),
    "revenue": ("total revenue", "purchase revenue"),
    "engagement_rate": ("engagement rate",),
}


def load_ga4(raw):
    df = read_table(raw)
    if find(df, "date range", "comparison"):
        raise ExportError("GA4 comparison export. Export each period as its own CSV.")
    sessions = find(df, "sessions")
    if not sessions:
        raise ExportError("No 'Sessions' column. Use GA4 Reports > Engagement > Landing page.")
    key = df.columns[0]
    out = pd.DataFrame({"item": df[key].astype("string").str.strip()})
    for name, options in GA4_METRICS.items():
        col = find(df, *options)
        if col:
            out[name] = number(df[col])
    keep = out["item"].notna() & ~out["item"].str.lower().isin(["", "grand total", "totals", "total"])
    out = out[keep.fillna(False)].reset_index(drop=True)
    out.attrs["dimension"] = key
    return out


# ---------- Backlinks ----------

def load_backlinks(raw):
    """Accept Search Console Links exports and Ahrefs backlink/referring-domain exports."""
    df = read_table(raw)
    url = find(df, "referring page url", "linking page", "source url")
    site = find(df, "site", "domain", "referring domain")
    if not url and not site:
        raise ExportError("No linking page or site column. Use a GSC Links or Ahrefs export.")
    if url:
        host = df[url].astype("string").map(
            lambda u: urlsplit(u if "://" in u else "//" + u).hostname, na_action="ignore")
    else:
        host = df[site].astype("string").str.strip()
    out = pd.DataFrame({"domain": host.astype("string").str.lower().str.replace(r"^www\.", "", regex=True)})
    count = None if url else find(df, "linking pages", "links to target", "dofollow links")
    out["links"] = number(df[count]).fillna(0) if count else 1.0
    for name, options in {"dr": ("domain rating", "dr"), "anchor": ("anchor",),
                          "target": ("target url",), "nofollow": ("nofollow",)}.items():
        col = find(df, *options)
        if col:
            out[name] = number(df[col]) if name == "dr" else df[col].astype("string").str.strip()
    return out.dropna(subset=["domain"]).reset_index(drop=True)


def backlink_domains(df):
    agg = {"links": ("links", "sum")}
    if "dr" in df:
        agg["dr"] = ("dr", "max")
    return df.groupby("domain", as_index=False).agg(**agg).sort_values("links", ascending=False)


# ---------- Screaming Frog ----------

def load_crawl(raw):
    df = read_table(raw)
    address, status = find(df, "address"), find(df, "status code")
    if not address or not status:
        raise ExportError("Need Address and Status Code. Export Internal > HTML from Screaming Frog.")
    out = pd.DataFrame({"url": df[address].astype("string"), "status": number(df[status])})
    kind = find(df, "content type")
    if kind:
        # Redirects and errors can have no content type, so keep blanks.
        out = out[df[kind].isna() | df[kind].str.contains("html", case=False, na=False)]
    for name, options in {"title": ("title 1",), "description": ("meta description 1",),
                          "h1": ("h1-1",), "indexability": ("indexability",)}.items():
        col = find(df, *options)
        if col:
            out[name] = df[col].astype("string").str.strip().replace("", pd.NA)
    words = find(df, "word count")
    if words:
        out["words"] = number(df[words])
    return out.reset_index(drop=True)


def crawl_issues(df):
    """One row per page and issue."""
    live = df["status"] == 200
    if "indexability" in df:
        live &= df["indexability"].str.lower().eq("indexable").fillna(False)
    checks = {
        "Broken page (4xx)": df["status"].between(400, 499),
        "Server error (5xx)": df["status"] >= 500,
        "Redirect (3xx)": df["status"].between(300, 399),
        "No response": df["status"].fillna(0) == 0,
    }
    for col, label in (("title", "title"), ("description", "meta description"), ("h1", "H1")):
        if col in df:
            checks[f"Missing {label}"] = live & df[col].isna()
    for col, label in (("title", "title"), ("description", "meta description")):
        if col in df:
            text = df[col].where(live)
            checks[f"Duplicate {label}"] = text.notna() & text.duplicated(keep=False)
    if "words" in df:
        checks["Thin page (under 200 words)"] = live & (df["words"] < 200)
    parts = [pd.DataFrame({"issue": name, "url": df.loc[mask, "url"]}) for name, mask in checks.items()]
    return pd.concat(parts, ignore_index=True)


# ---------- Combined ----------

def pages_to_fix(gsc_pages=None, ga4=None, issues=None):
    """Join page data on URL path and rank by traffic lost, then traffic size."""
    frames = []
    if gsc_pages is not None:
        cols = [c for c in ("clicks", "clicks_prev", "impressions") if c in gsc_pages]
        frames.append(gsc_pages.assign(path=gsc_pages["page"].map(page_path)).groupby("path")[cols].sum())
    if ga4 is not None and "page" in ga4.attrs.get("dimension", "").lower():
        cols = [c for c in ("sessions", "sessions_prev", "key_events") if c in ga4]
        frames.append(ga4.assign(path=ga4["item"].map(page_path)).groupby("path")[cols].sum())
    if issues is not None and len(issues):
        frames.append(issues.assign(path=issues["url"].map(page_path))
                      .groupby("path")["issue"].agg(lambda s: "; ".join(sorted(set(s)))).to_frame("issues"))
    if not frames:
        return pd.DataFrame()
    out = pd.concat(frames, axis=1).rename_axis("path").reset_index()
    zero = pd.Series(0.0, index=out.index)
    lost = zero.copy()
    for m in ("clicks", "sessions"):
        if m + "_prev" in out:
            out[m + "_change"] = out[m].fillna(0) - out[m + "_prev"].fillna(0)
            lost += (-out[m + "_change"]).clip(lower=0)
    size = out.get("clicks", zero).fillna(0) + out.get("sessions", zero).fillna(0)
    keep = lost > 0
    if "issues" in out:
        keep |= out["issues"].notna()
    out = out.assign(_lost=lost, _size=size)[keep]
    return out.sort_values(["_lost", "_size"], ascending=False).drop(columns=["_lost", "_size"]).reset_index(drop=True)


def fmt(value):
    if pd.isna(value):
        return "n/a"
    if isinstance(value, (int, float)):
        return f"{value:.0f}" if float(value).is_integer() else f"{value:.2f}"
    return " ".join(str(value).split())[:90]


def rows_text(df, columns, limit=6):
    columns = [c for c in columns if c in df]
    return "\n".join("- " + ", ".join(f"{c}: {fmt(v)}" for c, v in zip(columns, row))
                     for row in df[columns].head(limit).itertuples(index=False, name=None))

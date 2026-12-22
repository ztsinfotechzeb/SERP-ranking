from pathlib import Path

import pandas as pd
import streamlit as st

import analysis as a
import google_data as g
import llm

SAMPLES = Path(__file__).parent / "sample_data"
st.set_page_config(page_title="Local SEO Dashboard", layout="wide")
st.title("Local SEO Dashboard")
notice = st.empty()  # fixed slot, so showing it does not reset the open tab


def load(label, raw, loader):
    if raw is None:
        return None
    try:
        return loader(raw)
    except a.ExportError as exc:
        st.sidebar.error(f"{label}: {exc}")
        return None


def upload(label, types=("csv", "tsv")):
    f = st.file_uploader(label, type=list(types))
    return f.getvalue() if f else None


def table(df, limit=100):
    if df.empty:
        st.info("Nothing found.")
    else:
        st.dataframe(df.head(limit), hide_index=True, width="stretch")


def metric(col, label, totals, key, suffix=""):
    old = totals.get(key + "_prev")
    delta = None if old is None else f"{totals[key] - old:,.2f}{suffix}" if suffix else f"{totals[key] - old:,.0f}"
    value = f"{totals[key]:,.2f}{suffix}" if suffix else f"{totals[key]:,.0f}"
    col.metric(label, value, delta)


def google_panel():
    """Connect to Google and load data into this browser tab."""
    if not g.CLIENT.exists():
        st.caption("One-time setup: see README, 'Connect Google'.")
        f = st.file_uploader("Google client JSON", type=["json"])
        if f:
            g.save_client(f.getvalue())
            st.rerun()
        return
    if not g.TOKEN.exists():
        if st.button("Connect Google", type="primary"):
            with st.spinner("Finish sign-in in the new browser tab (3 minutes)."):
                g.connect()
            st.rerun()
        if st.button("Use a different client JSON"):
            g.CLIENT.unlink(missing_ok=True)
            st.rerun()
        return
    if st.button("Disconnect Google"):
        g.disconnect()
        for k in ("google_lists", "google_data"):
            st.session_state.pop(k, None)
        st.rerun()
    http = g.session()
    if "google_lists" not in st.session_state:
        with st.spinner("Loading your sites..."):
            st.session_state["google_lists"] = (g.sites(http), g.properties(http))
    sites, props = st.session_state["google_lists"]
    site = st.selectbox("Search Console site", sites, index=None, placeholder="Choose site")
    prop = st.selectbox("GA4 property", list(props), index=None, placeholder="Choose property")
    days = st.selectbox("Period, vs previous", [7, 28, 90], index=1, format_func=lambda d: f"{d} days")
    if st.button("Load data", type="primary", disabled=not (site or prop)):
        st.session_state.pop("google_data", None)
        with st.spinner("Loading from Google..."):
            (start, end), _ = g.periods(days)
            st.session_state["google_data"] = {
                "gsc": g.fetch_gsc(http, site, days) if site else None,
                "ga4": g.fetch_ga4(http, props[prop], days) if prop else None,
                "label": f"{site or 'no site'} | {prop or 'no GA4'} | {start} to {end}, vs previous {days} days",
            }
    if "google_data" in st.session_state and st.button("Clear Google data"):
        del st.session_state["google_data"]
        st.rerun()


with st.sidebar:
    sample = st.toggle("Use sample data", help="Made-up numbers, to try the dashboard.")
    st.header("Google")
    try:
        google_panel()
    except g.GoogleError as exc:
        st.error(str(exc))
    st.header("Upload exports")
    raw = {
        "gsc": upload("Search Console: current (ZIP or CSV)", ("zip", "csv")),
        "gsc_prev": upload("Search Console: previous (optional)", ("zip", "csv")),
        "ga4": upload("GA4 landing pages: current"),
        "ga4_prev": upload("GA4 landing pages: previous (optional)"),
        "links": upload("Backlinks: GSC Links or Ahrefs"),
        "crawl": upload("Screaming Frog: Internal HTML"),
    }
    min_impressions = st.number_input("Minimum impressions", 1, 100000, 50)

if sample:
    notice.warning("Sample data. Numbers are made up. Uploads are ignored.")
    raw = {k: (SAMPLES / f"{k}.csv").read_bytes() for k in raw}

gsc = load("Search Console", raw["gsc"], a.load_gsc) or {}
gsc_prev = load("Search Console previous", raw["gsc_prev"], a.load_gsc) or {}
if sample:
    gsc["page"] = a.load_gsc((SAMPLES / "gsc_pages.csv").read_bytes())["page"]
for kind in gsc:
    if kind in gsc_prev:
        gsc[kind] = a.add_previous(gsc[kind], gsc_prev[kind], kind)
ga4 = load("GA4", raw["ga4"], a.load_ga4)
ga4_prev = load("GA4 previous", raw["ga4_prev"], a.load_ga4)
if ga4 is not None and ga4_prev is not None:
    dimension = ga4.attrs["dimension"]
    if dimension == ga4_prev.attrs["dimension"]:
        ga4 = a.add_previous(ga4, ga4_prev, "item")
        ga4.attrs["dimension"] = dimension
    else:
        st.sidebar.error("GA4 files use different reports. Previous period ignored.")
live = None if sample else st.session_state.get("google_data")
if live:
    notice.info("Google data: " + live["label"])
    # Replaces GSC and GA4 uploads together, so two sites never mix.
    gsc, ga4 = dict(live["gsc"] or {}), live["ga4"]
links = load("Backlinks", raw["links"], a.load_backlinks)
crawl = load("Screaming Frog", raw["crawl"], a.load_crawl)
issues = a.crawl_issues(crawl) if crawl is not None else None

facts = []
tabs = st.tabs(["Pages to fix", "Search Console", "GA4", "Backlinks", "Site audit", "Market", "AI report"])

with tabs[0]:
    fix = a.pages_to_fix(gsc.get("page"), ga4, issues)
    st.caption("Pages that lost traffic or have audit issues. Biggest loss first.")
    if gsc.get("page") is None and ga4 is None and issues is None:
        st.info("Upload files on the left, or turn on sample data.")
    else:
        table(fix)
        if len(fix):
            facts.append("PAGES TO FIX\n" + a.rows_text(
                fix, ["path", "clicks", "clicks_prev", "clicks_change", "sessions",
                      "sessions_prev", "sessions_change", "issues"]))

with tabs[1]:
    if not gsc:
        st.info("Search Console > Performance > Export > Download CSV. Upload the ZIP.")
    for kind, df in gsc.items():
        st.subheader("Queries" if kind == "query" else "Pages")
        totals = a.gsc_totals(df)
        c = st.columns(3)
        metric(c[0], "Clicks", totals, "clicks")
        metric(c[1], "Impressions", totals, "impressions")
        metric(c[2], "CTR", totals, "ctr", "%")
        facts.append(f"SEARCH CONSOLE {kind.upper()} TOTALS (listed rows only)\n"
                     + "\n".join(f"- {k}: {a.fmt(float(v))}" for k, v in totals.items()))
        sections = {
            "Biggest click drops": a.drops(df, "clicks"),
            "Close to top: position 4-20": a.striking_distance(df, min_impressions),
            "Page one, CTR under 2%": a.low_ctr(df, min_impressions),
            "Top by clicks": a.with_ctr(df).sort_values("clicks", ascending=False),
        }
        for name, part in sections.items():
            if name == "Biggest click drops" and "clicks_prev" not in df:
                continue
            with st.expander(f"{name} ({len(part)})", expanded=kind == "query"):
                table(part)
            if len(part) and kind == "query":
                facts.append(f"{name.upper()} (QUERIES)\n" + a.rows_text(
                    part, ["query", "clicks", "clicks_prev", "change", "impressions", "ctr_%", "position"], 5))
    if gsc:
        st.caption("Google hides rare queries, and CSV exports stop at 1,000 rows, so totals can differ from "
                   "Search Console. A row missing from one period counts as 0.")

with tabs[2]:
    if ga4 is None:
        st.info("GA4 > Reports > Engagement > Landing page > Share > Download CSV. One file per period.")
    else:
        names = [m for m in ("sessions", "key_events", "revenue") if m in ga4]
        totals = {c: ga4[c].sum() for m in names for c in (m, m + "_prev") if c in ga4}
        for col, m in zip(st.columns(len(names)), names):
            metric(col, m.replace("_", " ").title(), totals, m)
        facts.append("GA4 TOTALS\n" + "\n".join(f"- {k}: {a.fmt(float(v))}" for k, v in totals.items()))
        lost = a.drops(ga4, "sessions")
        if "sessions_prev" in ga4:
            st.subheader("Biggest session drops")
            table(lost)
        st.subheader("Top by sessions")
        top = ga4.sort_values("sessions", ascending=False)
        table(top)
        facts.append("GA4 TOP\n" + a.rows_text(top, ["item", "sessions", "sessions_prev", "key_events"], 5))

with tabs[3]:
    if links is None:
        st.info("Search Console > Links > Export external links, or an Ahrefs backlinks export.")
    else:
        domains = a.backlink_domains(links)
        c = st.columns(2)
        c[0].metric("Referring domains", f"{len(domains):,}")
        c[1].metric("Links in export", f"{links['links'].sum():,.0f}")
        table(domains)
        facts.append(f"BACKLINKS\n- referring domains: {len(domains)}\n- links: {links['links'].sum():.0f}\n"
                     + a.rows_text(domains, ["domain", "links", "dr"], 6))
        if "anchor" in links:
            st.subheader("Top anchor texts")
            anchors = links["anchor"].fillna("(no text)").value_counts().rename_axis("anchor").reset_index(name="links")
            table(anchors, 30)
            facts.append("TOP ANCHORS\n" + a.rows_text(anchors, ["anchor", "links"], 5))

with tabs[4]:
    if crawl is None:
        st.info("Screaming Frog > crawl site > Internal tab > filter HTML > Export (CSV).")
    else:
        counts = issues["issue"].value_counts().rename_axis("issue").reset_index(name="pages")
        st.metric("Pages crawled", f"{len(crawl):,}")
        table(counts)
        if len(issues):
            pick = st.selectbox("Show pages for", counts["issue"])
            table(issues[issues["issue"] == pick], 500)
        facts.append(f"SITE AUDIT\n- pages crawled: {len(crawl)}\n" + a.rows_text(counts, ["issue", "pages"], 12))

with tabs[5]:
    st.caption("Local AI has no live web access. Paste competitor text, prices, services or research here.")
    notes = st.text_area("Market notes", height=300, max_chars=6000)

with tabs[6]:
    st.caption("Python calculates numbers. Ollama only writes text. All on this laptop.")
    try:
        installed = llm.models()
    except Exception:
        installed = None
    if installed is None:
        st.error("Ollama is not running. Open Ollama from the Start menu, then refresh this page.")
    elif not installed:
        st.error("No model installed. Run in PowerShell:")
        st.code(f"ollama pull {llm.DEFAULT_MODEL}", language=None)
    else:
        c = st.columns(2)
        default = installed.index(llm.DEFAULT_MODEL) if llm.DEFAULT_MODEL in installed else 0
        model = c[0].selectbox("Model", installed, index=default)
        task = c[1].selectbox("Write", list(llm.TASKS))
        market = "MARKET NOTES\n" + notes.strip() if notes.strip() else ""
        chosen = [market] if task == "Market summary" else facts
        text = "\n\n".join(x for x in chosen if x)
        if not text:
            st.info("Paste notes in the Market tab first." if task == "Market summary" else "Upload data first.")
        else:
            if len(text) > llm.MAX_FACTS:
                st.warning("Too much data for local model. Last part will be left out.")
            with st.expander("Facts sent to local model"):
                st.text(text)
            if st.button("Generate", type="primary"):
                st.session_state.pop("report", None)
                box, report = st.empty(), ""
                try:
                    with st.spinner("Writing. Can take several minutes on 8 GB RAM."):
                        for chunk in llm.stream(model, text, task):
                            report += chunk
                            box.markdown(llm.safe_markdown(report))
                    st.session_state["report"] = (report, text)
                except Exception as exc:
                    st.error(f"Ollama error: {exc}")
                box.empty()
        if "report" in st.session_state:
            report, used = st.session_state["report"]
            if used != text:
                st.warning("Data or task changed since this report. Generate again.")
            odd = llm.unknown_numbers(report, used)
            if odd:
                st.warning("Check these numbers, not found in your data: " + ", ".join(f"{n:g}" for n in odd))
            st.markdown(llm.safe_markdown(report))
            st.download_button("Download report", report, "seo-report.md")

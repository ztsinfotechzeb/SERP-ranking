import io
import sys
import zipfile
from pathlib import Path

import pytest

ROOT = Path(__file__).parents[1]
sys.path.insert(0, str(ROOT))
import analysis as a  # noqa: E402
import llm  # noqa: E402

S = ROOT / "sample_data"


def raw(name):
    return (S / name).read_bytes()


def test_gsc_periods():
    cur, prev = a.load_gsc(raw("gsc.csv"))["query"], a.load_gsc(raw("gsc_prev.csv"))["query"]
    df = a.add_previous(cur, prev, "query")
    t = a.gsc_totals(df)
    assert (t["clicks"], t["clicks_prev"], t["impressions"]) == (189, 218, 5900)
    assert list(a.drops(df, "clicks")["query"]) == ["white label ppc agency", "hire seo expert"]
    assert a.striking_distance(cur, 50)["query"].iloc[0] == "google ads management india"
    assert list(a.low_ctr(cur, 50)["query"]) == ["offshore seo services"]


def test_gsc_zip_and_compare():
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("Queries.csv", raw("gsc.csv"))
        z.writestr("Pages.csv", raw("gsc_pages.csv"))
    got = a.load_gsc(buf.getvalue())
    assert set(got) == {"query", "page"}
    assert a.drops(got["page"], "clicks")["change"].tolist() == [-33]


def test_ga4_comments_totals_and_sections():
    data = b"# x\n\nLanding page,Sessions\n/a,\"1,200\"\n,1200\nGrand total,1200\n# next\nCity,Users\nX,1\n"
    df = a.load_ga4(data)
    assert df["sessions"].tolist() == [1200]
    with pytest.raises(a.ExportError):
        a.load_ga4(b"Landing page,Date range,Sessions\n/a,x,1\n")


def test_backlinks_formats():
    df = a.backlink_domains(a.load_backlinks(raw("links.csv")))
    assert df.iloc[0].to_dict() == {"domain": "directory.example", "links": 2, "dr": 45}
    utf16 = "Referring page URL\tAnchor\nhttps://a.com/x\thi\n".encode("utf-16")
    assert a.load_backlinks(utf16)["domain"].tolist() == ["a.com"]
    gsc = a.load_backlinks(b"Site,Linking pages,Target pages\na.com,30,2\n")
    assert gsc["links"].sum() == 30


def test_crawl_and_join():
    issues = a.crawl_issues(a.load_crawl(raw("crawl.csv")))
    assert issues["issue"].value_counts().to_dict() == {
        "Duplicate title": 2, "Broken page (4xx)": 1, "Missing meta description": 1,
        "Missing H1": 1, "Thin page (under 200 words)": 1}
    ga4 = a.load_ga4(raw("ga4.csv"))
    fix = a.pages_to_fix(a.load_gsc(raw("gsc_pages.csv"))["page"], ga4, issues)
    assert fix.iloc[0]["path"] == "/white-label-ppc"
    assert fix.iloc[0]["sessions"] == 88


def test_wrong_files_fail_clearly():
    for loader in (a.load_gsc, a.load_ga4, a.load_backlinks, a.load_crawl):
        for bad in (b"foo,bar\n1,2\n", b""):
            with pytest.raises(a.ExportError):
                loader(bad)


def test_number_check():
    assert llm.unknown_numbers("Clicks 1,900 fell 44%", "clicks: 1900") == [44]
    assert len(llm.build_prompt("x\n" * 9000, "SEO report")) < llm.MAX_FACTS + 500

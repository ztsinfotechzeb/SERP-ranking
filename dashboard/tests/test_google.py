import json
import sys
from datetime import date
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

ROOT = Path(__file__).parents[1]
sys.path.insert(0, str(ROOT))
import google_data as g  # noqa: E402

SITE = "sc-domain:example.com"


class Reply:
    def __init__(self, data, status=200):
        self.data, self.status_code, self.text = data, status, str(data)

    def json(self):
        return self.data


class FakeGoogle:
    def request(self, method, url, timeout, json=None, params=None):
        if url == g.GSC:
            return Reply({"siteEntry": [{"siteUrl": SITE, "permissionLevel": "siteOwner"},
                                        {"siteUrl": "x", "permissionLevel": "siteUnverifiedUser"}]})
        if url == g.GA_ADMIN:
            if not params.get("pageToken"):
                return Reply({"accountSummaries": [], "nextPageToken": "2"})
            return Reply({"accountSummaries": [{"propertySummaries": [
                {"property": "properties/9", "displayName": "Example"}]}]})
        current = g.periods(28)[0][0]
        if url.endswith("searchAnalytics/query"):
            assert "sc-domain%3Aexample.com" in url
            key = "ppc" if json["dimensions"] == ["query"] else "https://example.com/ppc/"
            clicks = 5 if json["startDate"] == str(current) else 20
            return Reply({"rows": [{"keys": [key], "clicks": clicks, "impressions": 100, "position": 6}]})
        n = "8" if json["dateRanges"][0]["startDate"] == str(current) else "30"
        return Reply({"rows": [{"dimensionValues": [{"value": "/ppc"}],
                                "metricValues": [{"value": n}, {"value": n}, {"value": "1"},
                                                 {"value": "0"}, {"value": "0.5"}]}]})


def test_periods_do_not_overlap():
    assert g.periods(7, date(2026, 12, 22)) == (
        (date(2026, 12, 13), date(2026, 12, 19)), (date(2026, 12, 6), date(2026, 12, 12)))


def test_paging():
    class Paged:
        def request(self, method, url, timeout, json=None):
            n = json["startRow"]
            return Reply({"rows": [{"keys": [str(i)], "clicks": 1, "impressions": 1, "position": 1}
                                   for i in range(n, min(n + 2, 3))]})
    assert g._gsc(Paged(), SITE, "query", 1, 2, page_size=2)["query"].tolist() == ["0", "1", "2"]


def test_errors_and_empty():
    class Bad:
        def request(self, *args, **kwargs):
            return Reply({"error": {"message": "API disabled"}}, 403)

    class Empty:
        def request(self, *args, **kwargs):
            return Reply({})
    with pytest.raises(g.GoogleError, match="API disabled"):
        g.sites(Bad())
    assert g.fetch_gsc(Empty(), SITE, 7)["page"].empty
    assert g.fetch_ga4(Empty(), "properties/9", 7).empty


def test_dashboard_flow(tmp_path, monkeypatch):
    monkeypatch.setattr(g, "HOME", tmp_path)
    monkeypatch.setattr(g, "CLIENT", tmp_path / "client.json")
    monkeypatch.setattr(g, "TOKEN", tmp_path / "token.json")
    with pytest.raises(g.GoogleError):
        g.save_client(b'{"web": {"client_id": "x"}}')
    g.save_client(json.dumps({"installed": {"client_id": "x"}}).encode())
    monkeypatch.setattr(g, "connect", lambda: g.TOKEN.write_text("{}"))
    monkeypatch.setattr(g, "session", FakeGoogle)

    def click(label):
        next(b for b in app.button if b.label == label).click().run()
        assert not app.exception

    app = AppTest.from_file(str(ROOT / "app.py"), default_timeout=30).run()
    click("Connect Google")
    boxes = {s.label: s for s in app.selectbox}
    boxes["Search Console site"].select(SITE)
    boxes["GA4 property"].select("Example (9)").run()
    click("Load data")
    values = {m.label: (m.value, m.delta) for m in app.metric}
    assert values["Clicks"] == ("5", "-15")
    assert values["Sessions"] == ("8", "-22")
    assert app.dataframe[0].value.iloc[0]["path"] == "/ppc"
    click("Disconnect Google")
    assert not g.TOKEN.exists() and not app.metric

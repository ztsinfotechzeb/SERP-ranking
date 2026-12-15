"""
title: SEO Data
author: zebratechies
version: 1.3
requirements: google-api-python-client, google-auth, requests, beautifulsoup4
description: Gives the model real data: your Google Search Console queries/pages, GA4 traffic, and on-page SEO of any URL (yours or a competitor's).
"""
import json
from datetime import date, timedelta
from urllib.parse import urlparse

import requests
from bs4 import BeautifulSoup
from pydantic import BaseModel, Field

UA = ("Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/126.0 Safari/537.36")


def _dates(days):
    end = date.today() - timedelta(days=3)  # GSC data lags ~2-3 days
    return (end - timedelta(days=days - 1)).isoformat(), end.isoformat()


def _table(rows, cols):
    if not rows:
        return "No data returned."
    out = [" | ".join(cols), " | ".join("---" for _ in cols)]
    out += [" | ".join(str(v) for v in r) for r in rows]
    return "\n".join(out)


class Tools:
    class Valves(BaseModel):
        credentials_json: str = Field(
            default="",
            description="Paste the whole service account JSON key here (recommended). "
                        "If filled, credentials_path is ignored.")
        credentials_path: str = Field(
            default="/var/snap/open-webui/common/keys/google-service-account.json",
            description="Service account JSON key path (snap install). Docker: /app/backend/data/google-service-account.json")
        gsc_site_url: str = Field(
            default="sc-domain:zebratechies.com",
            description="GSC property: 'sc-domain:zebratechies.com' (domain property) "
                        "or 'https://www.zebratechies.com/' (URL-prefix property)")
        ga4_property_id: str = Field(
            default="316930486", description="GA4 property ID, numbers only (Admin -> Property details)")

    def __init__(self):
        self.valves = self.Valves()

    # ------------------------------------------------------------ helpers
    def _service(self, api, version, scope):
        try:
            from google.oauth2 import service_account
            from googleapiclient.discovery import build
        except ImportError:
            raise RuntimeError("Google libraries missing in Open WebUI: install "
                               "google-api-python-client and google-auth")
        raw = (self.valves.credentials_json or "").strip()
        if raw:
            try:
                info = json.loads(raw)
            except ValueError:
                raise RuntimeError("credentials_json is not valid JSON: paste the whole key file, "
                                   "from the first { to the last }")
            creds = service_account.Credentials.from_service_account_info(info, scopes=[scope])
        else:
            path = self.valves.credentials_path
            try:
                with open(path, encoding="utf-8") as f:
                    info = json.load(f)
            except FileNotFoundError:
                raise RuntimeError(f"Key file not visible to Open WebUI at {path}. "
                                   "Fix: paste the key into the credentials_json valve.")
            except PermissionError:
                raise RuntimeError(f"Open WebUI may not read {path} (permission denied). "
                                   "Fix: paste the key into the credentials_json valve.")
            creds = service_account.Credentials.from_service_account_info(info, scopes=[scope])
        return build(api, version, credentials=creds, cache_discovery=False)

    def _gsc(self, body):
        svc = self._service("searchconsole", "v1",
                            "https://www.googleapis.com/auth/webmasters.readonly")
        return svc.searchanalytics().query(siteUrl=self.valves.gsc_site_url,
                                           body=body).execute().get("rows", [])

    # ------------------------------------------------------------ Search Console
    def gsc_list_sites(self) -> str:
        """
        List the Search Console properties this tool can access, with the exact
        property name to use as gsc_site_url. Use this to fix 403 permission errors.
        """
        try:
            svc = self._service("searchconsole", "v1",
                                "https://www.googleapis.com/auth/webmasters.readonly")
            sites = svc.sites().list().execute().get("siteEntry", [])
            if not sites:
                return ("No properties visible. Add the service account email as a user in "
                        "Search Console -> Settings -> Users and permissions.")
            return f"Current gsc_site_url valve: {self.valves.gsc_site_url}\n" + _table(
                [(s["siteUrl"], s.get("permissionLevel", "")) for s in sites],
                ["siteUrl (use this exact value)", "permission"])
        except Exception as e:
            return f"GSC error: {e}"

    def gsc_top_queries(self, days: int = 28, limit: int = 30, contains: str = "") -> str:
        """
        Get zebratechies.com's top Google search queries from Search Console:
        clicks, impressions, CTR and average position.
        :param days: number of days to look back (e.g. 7, 28, 90)
        :param limit: number of queries to return
        :param contains: optional text the query must contain, e.g. "seo"
        """
        try:
            start, end = _dates(days)
            body = {"startDate": start, "endDate": end, "dimensions": ["query"],
                    "rowLimit": limit}
            if contains:
                body["dimensionFilterGroups"] = [{"filters": [
                    {"dimension": "query", "operator": "contains", "expression": contains}]}]
            rows = [(r["keys"][0], r["clicks"], r["impressions"], f"{r['ctr']:.1%}",
                     f"{r['position']:.1f}") for r in self._gsc(body)]
            return f"GSC queries {start} to {end}\n" + _table(
                rows, ["query", "clicks", "impressions", "ctr", "position"])
        except Exception as e:
            return f"GSC error: {e}"

    def gsc_top_pages(self, days: int = 28, limit: int = 25) -> str:
        """
        Get zebratechies.com's top pages in Google Search with clicks, impressions, CTR, position.
        :param days: number of days to look back
        :param limit: number of pages to return
        """
        try:
            start, end = _dates(days)
            rows = [(r["keys"][0], r["clicks"], r["impressions"], f"{r['ctr']:.1%}",
                     f"{r['position']:.1f}")
                    for r in self._gsc({"startDate": start, "endDate": end,
                                        "dimensions": ["page"], "rowLimit": limit})]
            return f"GSC pages {start} to {end}\n" + _table(
                rows, ["page", "clicks", "impressions", "ctr", "position"])
        except Exception as e:
            return f"GSC error: {e}"

    def gsc_striking_distance(self, days: int = 28, limit: int = 30) -> str:
        """
        Find 'striking distance' keywords: queries ranking position 8-20 with good impressions.
        These are the fastest wins for content updates and internal/back links.
        :param days: number of days to look back
        :param limit: number of keywords to return
        """
        try:
            start, end = _dates(days)
            rows = self._gsc({"startDate": start, "endDate": end,
                              "dimensions": ["query", "page"], "rowLimit": 1000})
            hits = sorted((r for r in rows if 8 <= r["position"] <= 20),
                          key=lambda r: -r["impressions"])[:limit]
            return f"Striking distance {start} to {end}\n" + _table(
                [(r["keys"][0], r["keys"][1], r["impressions"], r["clicks"],
                  f"{r['position']:.1f}") for r in hits],
                ["query", "page", "impressions", "clicks", "position"])
        except Exception as e:
            return f"GSC error: {e}"

    # ------------------------------------------------------------ GA4
    def ga4_traffic(self, days: int = 28, dimension: str = "sessionDefaultChannelGroup",
                    limit: int = 20) -> str:
        """
        Get zebratechies.com traffic from Google Analytics 4: sessions, users, engagement,
        key events.
        :param days: number of days to look back
        :param dimension: breakdown: sessionDefaultChannelGroup, landingPage,
                          sessionSourceMedium, country, deviceCategory
        :param limit: number of rows
        """
        if not self.valves.ga4_property_id:
            return "GA4 property ID not set in the tool Valves."
        try:
            svc = self._service("analyticsdata", "v1beta",
                                "https://www.googleapis.com/auth/analytics.readonly")
            body = {"dateRanges": [{"startDate": f"{days}daysAgo", "endDate": "yesterday"}],
                    "dimensions": [{"name": dimension}],
                    "metrics": [{"name": m} for m in
                                ("sessions", "totalUsers", "engagementRate", "keyEvents")],
                    "orderBys": [{"metric": {"metricName": "sessions"}, "desc": True}],
                    "limit": limit}
            resp = svc.properties().runReport(
                property=f"properties/{self.valves.ga4_property_id}", body=body).execute()
            rows = []
            for r in resp.get("rows", []):
                m = [v["value"] for v in r["metricValues"]]
                rows.append((r["dimensionValues"][0]["value"], m[0], m[1],
                             f"{float(m[2]):.1%}", m[3]))
            return f"GA4 last {days} days by {dimension}\n" + _table(
                rows, [dimension, "sessions", "users", "engagement", "key_events"])
        except Exception as e:
            return f"GA4 error: {e}"

    # ------------------------------------------------------------ any URL
    def page_seo_audit(self, url: str) -> str:
        """
        Fetch any web page (yours or a competitor's) and return its on-page SEO:
        title, meta description, H1/H2 headings, word count, links, schema types.
        Use this to compare zebratechies.com pages with competitor pages.
        :param url: full URL, e.g. https://www.pagetraffic.com/
        """
        try:
            if "://" not in url:
                url = "https://" + url
            r = requests.get(url, headers={"User-Agent": UA}, timeout=25)
            soup = BeautifulSoup(r.content, "html.parser")
            host = urlparse(r.url).hostname or ""
            schema = []
            for s in soup.find_all("script", type="application/ld+json"):
                try:
                    data = json.loads(s.string or "")
                    items = data if isinstance(data, list) else data.get("@graph", [data])
                    schema += [str(i.get("@type")) for i in items if isinstance(i, dict)]
                except (ValueError, AttributeError):
                    pass
            links = [a["href"] for a in soup.find_all("a", href=True)]
            internal = sum(1 for h in links if h.startswith("/") or host in h)
            meta = soup.find("meta", attrs={"name": "description"})
            canonical = soup.find("link", rel="canonical")
            robots = soup.find("meta", attrs={"name": "robots"})
            for t in soup(["script", "style", "noscript"]):
                t.decompose()
            words = len(soup.get_text(" ").split())
            h1 = [h.get_text(" ", strip=True) for h in soup.find_all("h1")]
            h2 = [h.get_text(" ", strip=True) for h in soup.find_all("h2")][:15]
            return "\n".join([
                f"URL: {r.url} (HTTP {r.status_code})",
                f"Title ({len(soup.title.get_text(strip=True)) if soup.title else 0} chars): "
                f"{soup.title.get_text(strip=True) if soup.title else 'MISSING'}",
                f"Meta description: {meta.get('content', '') if meta else 'MISSING'}",
                f"Canonical: {canonical.get('href') if canonical else 'none'}",
                f"Robots: {robots.get('content') if robots else 'not set'}",
                f"H1: {h1 or 'MISSING'}",
                f"H2 (first 15): {h2}",
                f"Word count: {words}",
                f"Links: {len(links)} total, {internal} internal, {len(links) - internal} external",
                f"Images without alt: {sum(1 for i in soup.find_all('img') if not i.get('alt'))}",
                f"Schema types: {sorted(set(schema)) or 'none'}",
            ])
        except Exception as e:
            return f"Fetch error for {url}: {e}"

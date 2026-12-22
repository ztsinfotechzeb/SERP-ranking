"""Read-only Search Console and GA4 data, straight from Google to this laptop."""
import json
import os
from datetime import date, timedelta
from pathlib import Path
from urllib.parse import quote

import pandas as pd
from google.auth.exceptions import GoogleAuthError, RefreshError
from google.auth.transport.requests import AuthorizedSession
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from requests import RequestException

import analysis as a

SCOPES = ["https://www.googleapis.com/auth/webmasters.readonly",
          "https://www.googleapis.com/auth/analytics.readonly"]
# Outside the project folder, so login files are never committed or shared with it.
HOME = Path(os.environ.get("LOCALAPPDATA") or Path.home() / ".local/share") / "seo-dashboard-google"
CLIENT, TOKEN = HOME / "client.json", HOME / "token.json"
GSC = "https://www.googleapis.com/webmasters/v3/sites"
GA_ADMIN = "https://analyticsadmin.googleapis.com/v1beta/accountSummaries"
GA_DATA = "https://analyticsdata.googleapis.com/v1beta"
GA4_METRICS = {"sessions": "sessions", "users": "activeUsers", "key_events": "keyEvents",
               "revenue": "totalRevenue", "engagement_rate": "engagementRate"}


class GoogleError(RuntimeError):
    """A Google problem, worded for the user."""


def _write_private(path, text):
    HOME.mkdir(parents=True, exist_ok=True)
    path.touch(mode=0o600)
    path.write_text(text, encoding="utf-8")


def save_client(raw):
    try:
        ok = "client_id" in json.loads(raw)["installed"]
    except (ValueError, KeyError, TypeError):
        ok = False
    if not ok:
        raise GoogleError("Wrong file. Create an OAuth client of type 'Desktop app' and download its JSON.")
    _write_private(CLIENT, raw.decode("utf-8"))


def connect():
    """Open Google sign-in in the browser and wait for the answer."""
    try:
        flow = InstalledAppFlow.from_client_secrets_file(str(CLIENT), SCOPES)
        creds = flow.run_local_server(port=0, timeout_seconds=180, prompt="consent")
    except Exception as exc:  # the library raises many types, including on timeout
        raise GoogleError(f"Google sign-in did not finish. Try again. ({exc})") from exc
    _write_private(TOKEN, creds.to_json())


def disconnect():
    TOKEN.unlink(missing_ok=True)


def session():
    try:
        return AuthorizedSession(Credentials.from_authorized_user_file(str(TOKEN), SCOPES))
    except ValueError as exc:
        raise GoogleError("Saved login is damaged. Disconnect, then connect again.") from exc


def call(http, method, url, **kwargs):
    try:
        r = http.request(method, url, timeout=60, **kwargs)
    except RefreshError as exc:
        raise GoogleError("Google login expired. Disconnect, then connect again.") from exc
    except (GoogleAuthError, RequestException) as exc:
        raise GoogleError(f"Cannot reach Google: {exc}") from exc
    if r.status_code != 200:
        try:
            message = r.json()["error"]["message"]
        except (ValueError, KeyError, TypeError):
            message = r.text[:200]
        raise GoogleError(f"Google error {r.status_code}: {message}")
    return r.json()


def sites(http):
    entries = call(http, "GET", GSC).get("siteEntry", [])
    return sorted(e["siteUrl"] for e in entries if e.get("permissionLevel") != "siteUnverifiedUser")


def properties(http):
    """Return {label: 'properties/123'}."""
    out, token = {}, None
    while True:
        params = {"pageSize": 200, **({"pageToken": token} if token else {})}
        data = call(http, "GET", GA_ADMIN, params=params)
        for account in data.get("accountSummaries", []):
            for p in account.get("propertySummaries", []):
                number = p["property"].split("/")[-1]
                out[f"{p.get('displayName', 'Property')} ({number})"] = p["property"]
        token = data.get("nextPageToken")
        if not token:
            return dict(sorted(out.items(), key=lambda x: x[0].lower()))


def periods(days, today=None):
    """Two equal periods. Ends 3 days ago because Search Console data arrives late."""
    end = (today or date.today()) - timedelta(days=3)
    start = end - timedelta(days=days - 1)
    return (start, end), (start - timedelta(days=days), start - timedelta(days=1))


def _gsc(http, site, kind, start, end, page_size=25000, max_rows=100000):
    rows, url = [], f"{GSC}/{quote(site, safe='')}/searchAnalytics/query"
    while len(rows) < max_rows:
        batch = call(http, "POST", url, json={
            "startDate": str(start), "endDate": str(end), "dimensions": [kind],
            "rowLimit": page_size, "startRow": len(rows)}).get("rows", [])
        rows += batch
        if len(batch) < page_size:
            break
    return pd.DataFrame(
        [(r["keys"][0], r["clicks"], r["impressions"], r["position"]) for r in rows],
        columns=[kind, "clicks", "impressions", "position"],
    ).astype({kind: "string", "clicks": float, "impressions": float, "position": float})


def fetch_gsc(http, site, days):
    now, before = periods(days)
    return {k: a.add_previous(_gsc(http, site, k, *now), _gsc(http, site, k, *before), k)
            for k in ("query", "page")}


def _ga4(http, prop, start, end, page_size=100000):
    rows = []
    while True:
        data = call(http, "POST", f"{GA_DATA}/{prop}:runReport", json={
            "dateRanges": [{"startDate": str(start), "endDate": str(end)}],
            "dimensions": [{"name": "landingPage"}],
            "metrics": [{"name": m} for m in GA4_METRICS.values()],
            "limit": page_size, "offset": len(rows)})
        batch = data.get("rows", [])
        rows += [[r["dimensionValues"][0]["value"], *(float(v["value"]) for v in r["metricValues"])]
                 for r in batch]
        if len(batch) < page_size:
            break
    types = {"item": "string", **dict.fromkeys(GA4_METRICS, float)}
    return pd.DataFrame(rows, columns=list(types)).astype(types)


def fetch_ga4(http, prop, days):
    now, before = periods(days)
    df = a.add_previous(_ga4(http, prop, *now), _ga4(http, prop, *before), "item")
    df.attrs["dimension"] = "Landing page"
    return df

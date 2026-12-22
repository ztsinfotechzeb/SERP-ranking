# Local SEO Dashboard

Runs on your laptop. Python calculates numbers, Ollama writes the report. Uploaded and Google data stays local.

## Run (Windows 11)

1. `winget install --id Python.Python.3.12 -e`
2. `ollama pull qwen3:4b-instruct`
3. Double-click `start.bat`. The first run installs packages and needs internet.
4. Browser opens `http://127.0.0.1:8501`. Turn on **Use sample data** to try it.

Stop: close the black window.

## Connect Google (one time)

Read-only. Login is saved in `%LOCALAPPDATA%\seo-dashboard-google`. Never share those files.

1. Open https://console.cloud.google.com and create a project.
2. **APIs & Services > Library**: enable **Google Search Console API**, **Google Analytics Data API**, **Google Analytics Admin API**.
3. **Google Auth Platform**: set app name and email. Audience: **Internal** if offered (Google Workspace). Otherwise **External**, and add your email under **Test users**; Google then ends the login every 7 days.
4. **Clients > Create client > Desktop app**. Download the JSON.
5. Dashboard, left panel: upload the JSON, click **Connect Google**, sign in, tick both permissions.
6. Choose site, property and period. Click **Load data**.

## Files to upload (without Google, or for backlinks and audit)

| Box | Export from |
|---|---|
| Search Console | Performance > Export > Download CSV (upload the ZIP; compare exports work) |
| GA4 | Reports > Engagement > Landing page > Share > Download CSV, one file per period |
| Backlinks | Search Console > Links > Export external links, or Ahrefs backlinks CSV |
| Screaming Frog | Internal tab > filter HTML > Export CSV |
| Market | Paste competitor notes in the Market tab |

Exports must be in English.

## Limits

- Google data loads only when you click **Load data**. Backlinks have no Google API, so upload that file.
- Small models make mistakes. Check every report before sending. Numbers missing from your data are flagged.
- Search Console exports at most 1,000 rows.

## Tests

`pip install pytest`, then `pytest dashboard/tests`

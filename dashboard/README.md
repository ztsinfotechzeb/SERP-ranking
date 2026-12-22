# Local SEO Dashboard

Runs on your laptop. Python calculates numbers, Ollama writes the report. Uploaded data stays local.

## Run (Windows 11)

1. `winget install --id Python.Python.3.12 -e`
2. `ollama pull qwen3:4b-instruct`
3. Double-click `start.bat`. The first run installs packages and needs internet.
4. Browser opens `http://127.0.0.1:8501`. Turn on **Use sample data** to try it.

Stop: close the black window.

## Files to upload

| Box | Export from |
|---|---|
| Search Console | Performance > Export > Download CSV (upload the ZIP; compare exports work) |
| GA4 | Reports > Engagement > Landing page > Share > Download CSV, one file per period |
| Backlinks | Search Console > Links > Export external links, or Ahrefs backlinks CSV |
| Screaming Frog | Internal tab > filter HTML > Export CSV |
| Market | Paste competitor notes in the Market tab |

Exports must be in English.

## Limits

- No live data. Upload fresh exports each time.
- Small models make mistakes. Check every report before sending. Numbers missing from your data are flagged.
- Search Console exports at most 1,000 rows.

## Tests

`pip install pytest`, then `pytest dashboard/tests`

# Backlink Agent – zebratechies.com

A free agent that runs on your own Windows laptop. No paid tools and no AI model are needed for these first two modules.

| Module | What it does | Run |
|---|---|---|
| 1. Monitor | Checks every known backlink: still live? dofollow or nofollow? anchor text? noindex? Flags **LOST**, **RECOVERED** and **CHANGED** links. | `2_run_monitor.bat` |
| 2. Gap finder | Lists websites that link to 2 or more competitors but not to you, so you know who to approach first. | `3_run_gap_finder.bat` |

---

## One-time setup (about 15 minutes)

1. **Install Python** from python.org (Windows installer). Tick **"Add python.exe to PATH"**.
2. Download this repository and open the `backlink_agent` folder.
3. Double-click **`1_install.bat`**.
4. Open **`config.yaml`** in Notepad and put in your 3–5 real competitor domains.

### Optional free API keys

Set these once in Windows: Start → "Edit environment variables for your account" → New.

| Variable | Where to get it | What it adds |
|---|---|---|
| `BING_API_KEY` | Bing Webmaster Tools → Settings → API Access | Imports your backlinks automatically |
| `OPR_API_KEY` | openpagerank.com (free sign-up) | Adds an authority score to the gap report |

---

## Weekly routine

### Step 1: Export your own backlinks to `data/imports/`
- **Ahrefs Webmaster Tools** (free once the site is verified): Site Explorer → Backlinks → Export
- **Google Search Console**: Links → Top linking sites → **More** → Export → CSV
- **Bing Webmaster Tools**: Backlinks → Export

Put the CSV files into `backlink_agent\data\imports\`. The agent reads Ahrefs, GSC and Bing formats automatically. Linking pages are remembered between runs, so you only need to add new exports.

### Step 2: Export competitor backlinks to `data/competitors/<folder>/`
For each competitor in `config.yaml`, for example `competitor1`:
- Ahrefs free Backlink Checker (ahrefs.com/backlink-checker): top 100 links, export
- Bing Webmaster Tools → Backlinks → "Similar sites" comparison, export
- Any other tool's CSV export that includes a source URL or domain column

### Step 3: Run
- `2_run_monitor.bat` → creates `reports\backlinks_DATE.csv` and `reports\backlink_changes_DATE.csv`
- `3_run_gap_finder.bat` → creates `reports\backlink_gap_DATE.csv`

Open the reports in Excel or Google Sheets. The **changes** file is the one to read each week: lost links mean outreach to reclaim them.

---

## Link states

| State | Meaning | Action |
|---|---|---|
| LIVE_DOFOLLOW | Link is live and passes value | Nothing to do |
| LIVE_NOFOLLOW | Link has nofollow, ugc or sponsored | Fine for a natural profile |
| LOST_LINK_REMOVED | Page exists but the link is gone | Contact the webmaster to reclaim it |
| LOST_PAGE_GONE | Page returns 404 or 410 | Ask for the link on a replacement page |
| ERROR | Timeout, blocked or server error | Recheck next week before acting |

`noindex = 1` means the linking page is hidden from Google, so the link has little value.

---

## Notes for an 8 GB laptop
- `workers: 4` in `config.yaml` keeps memory use low. Lower it to 2 if the laptop slows down.
- To test quickly, run `py monitor.py --limit 20`.
- Close Chrome tabs before large runs. Your laptop has a free RAM slot: adding a second 8 GB stick (about ₹2,000–2,500) would make the later AI modules possible.

## Coming next
3. Prospect finder · 4. AI qualifier · 5. Broken-link builder · 6. Unlinked mentions · 7. Outreach drafts (sent only after you approve) · 8. Toxic link audit

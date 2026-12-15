# Open WebUI tool: SEO Data

Gives your local model (qwen3 / qwen2.5 / llama3.1) real data instead of guesses.

| Function | Data |
|---|---|
| `gsc_top_queries` | Your Search Console queries: clicks, impressions, CTR, position |
| `gsc_top_pages` | Your top pages in Google |
| `gsc_striking_distance` | Keywords ranked 8–20 (fastest wins) |
| `ga4_traffic` | GA4 sessions/users/engagement by channel, landing page, source, country, device |
| `page_seo_audit` | On-page SEO of **any URL**: title, meta, H1/H2, word count, links, schema. Works for competitors. |

GSC and GA4 only cover **your own site**. Competitor comparison = `page_seo_audit` on their pages + `backlink_agent/gap_finder.py`.

## 1. Google service account (one time)
1. console.cloud.google.com → new project.
2. APIs & Services → Library → enable **Google Search Console API** and **Google Analytics Data API**.
3. IAM & Admin → Service Accounts → Create → Keys → Add key → **JSON** → download.
4. Search Console → zebratechies.com → Settings → Users and permissions → Add user → service account email → **Restricted**.
5. GA4 → Admin → Property access management → + → service account email → **Viewer**. Note the **Property ID** (Admin → Property details).

## 2. Put the key where Open WebUI can read it
Docker (default container name `open-webui`):
```bash
docker cp ~/Downloads/your-key.json open-webui:/app/backend/data/google-service-account.json
```
pip install: put it anywhere and set the path in Valves (step 3).

## 3. Install the tool
1. Open WebUI → Workspace → Tools → **+** → paste `seo_data_tool.py` → Save.
2. Tool's gear icon (Valves):
   - `credentials_path`: key path
   - `gsc_site_url`: `sc-domain:zebratechies.com` (domain property) or `https://www.zebratechies.com/` (URL-prefix property)
   - `ga4_property_id`: numbers only

## 4. Model settings (Workspace → Models → qwen3 → Advanced Params)
- **Function Calling: Native**
- **num_ctx: 8192** (default 2048/4096 truncates data)
- Tools: tick **SEO Data**, untick unrelated tools (calendar, scheduler)
- Start prompts with `/no_think` to skip the 1–2 min thinking step

## 5. Example prompts
- `/no_think Show my striking distance keywords for the last 90 days and suggest which pages to strengthen.`
- `/no_think Audit https://www.zebratechies.com/ and https://www.pagetraffic.com/ and compare title, headings, word count and schema.`
- `/no_think Show GA4 traffic by landing page for 28 days, then GSC top pages. Which pages get impressions but low CTR?`

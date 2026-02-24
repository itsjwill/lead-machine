# Lead Machine

Find every business in any category, anywhere in America. Extract owner names, emails, and phone numbers automatically.

## What It Does

```
ZIP Code Grid (41K queries)
    → Google Maps + Search Engines (name, phone, website, address)
        → Website Crawler (emails, phones, socials from /about /team /contact)
            → AI Extraction (Gemini reads pages, finds owner info)
                → BBB Enrichment (owner names from verified profiles)
                    → API Enrichment (Hunter.io emails, Apollo.io contacts)
                        → Score & Export (HOT / WARM / COLD → CSV + JSON)
```

## Quick Start

```bash
# Install
pip install -r requirements.txt
cp .env.example .env  # Add your API keys

# Find all title companies in Ohio
python cli.py --category "title company" --states OH

# Find all plumbers in California and Texas
python cli.py --category "plumber" --states CA TX

# Specific cities
python cli.py --category "dentist" --locations "Miami FL" "Orlando FL"

# Nationwide (ZIP code grid for 100% coverage)
python cli.py --category "title company" --nationwide --zip-file us_zipcodes.csv

# Enrich an existing list
python cli.py --enrich-only --input output/previous_results.json

# Just Google Maps discovery (fast)
python cli.py --category "title company" --states OH --maps-only
```

## Architecture

```
scrapers/
  google_maps.py      - Google Maps geo-grid discovery (ZIP code splitting)
  search_engines.py   - Google + Bing + DuckDuckGo web search
  website_crawler.py  - Visit websites, extract contacts from pages

extractors/
  ai_extractor.py     - Gemini/Firecrawl LLM-powered contact extraction

enrichers/
  bbb.py              - BBB profile scraping for owner names
  api_enricher.py     - Hunter.io (emails) + Apollo.io (contacts)

pipeline.py           - Full orchestration: discover → crawl → extract → enrich → score → export
cli.py                - Command-line interface
models.py             - Lead data model with merge, score, export
config/settings.py    - All configuration in one place
```

## API Keys (Optional but Recommended)

| Key | What It Does | Free Tier |
|-----|-------------|-----------|
| `GOOGLE_API_KEY` | Gemini AI extraction (reads websites like a human) | Generous free tier |
| `HUNTER_API_KEY` | Email discovery from domains | 25 searches/mo |
| `APOLLO_API_KEY` | Contact enrichment (275M+ contacts) | 5 mobile + unlimited email/mo |
| `FIRECRAWL_API_KEY` | Alternative AI extraction | 500 credits free |

The tool works without any API keys (scraping only), but AI extraction and API enrichment significantly improve results.

## Pipeline Stages

| Stage | What | Tool | Skip Flag |
|-------|------|------|-----------|
| 1. Discover | Find businesses by category + location | Google Maps + Search Engines | `--skip-maps` / `--skip-search` |
| 2. Crawl | Visit websites for contact info | BeautifulSoup + requests | `--skip-crawl` |
| 3. Extract | AI reads pages for owner info | Gemini Flash | `--skip-ai` |
| 4. Enrich | BBB profiles + API databases | BBB + Hunter + Apollo | `--skip-bbb` / `--skip-api` |
| 5. Score | Rate leads HOT / WARM / COLD | Built-in scoring | Always runs |
| 6. Export | CSV + JSON + Instantly format | Built-in | Always runs |

## Output

Three export formats:
- `{category}_{state}_ALL.csv` — Every lead found
- `{category}_{state}_PRECISION.csv` — Only leads with decision maker names
- `{category}_{state}_INSTANTLY.csv` — Ready to import into Instantly.ai for outreach

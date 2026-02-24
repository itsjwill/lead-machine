"""
Lead Machine - AI Contact Extractor

Uses Google Gemini (or any LLM) to extract structured contact info
from messy, unstructured web pages. No CSS selectors needed — just
describe what you want and the LLM figures it out.

This is the secret weapon: when regex and pattern matching fail on
weird website layouts, the LLM reads the page like a human would.
"""
import json
import re
import time
from typing import Optional
from concurrent.futures import ThreadPoolExecutor, as_completed

import requests
from bs4 import BeautifulSoup

from models import Lead
from config.settings import (
    GOOGLE_API_KEY, FIRECRAWL_API_KEY,
    SCRAPE_TIMEOUT, MAX_CONCURRENT, USER_AGENT, PROXY_URL, CONTACT_PAGES,
)


EXTRACTION_PROMPT = """You are extracting business contact information from a web page.

Find and return ONLY the following in JSON format:
{{
    "owner_name": "Full name of the owner/president/CEO/founder (empty string if not found)",
    "owner_title": "Their title (Owner, President, CEO, etc.)",
    "owner_email": "Their personal email (not info@ or contact@)",
    "owner_phone": "Their direct phone number",
    "company_email": "The company's general email",
    "company_phone": "The company's main phone number",
    "address": "Full street address"
}}

Rules:
- Only extract REAL data you can see on the page. Never guess or make up information.
- Owner/president/CEO names only — not random staff members.
- Personal emails (firstname@domain) are more valuable than generic (info@domain).
- Return empty strings for fields you can't find.
- Return ONLY the JSON, no explanation.

Web page content:
{content}"""


class AIContactExtractor:
    """
    LLM-powered contact extraction from web pages.

    Usage:
        extractor = AIContactExtractor()
        leads = extractor.enrich_batch(leads)
    """

    def __init__(self, provider: str = "gemini"):
        """
        Args:
            provider: "gemini" (Google AI Studio) or "firecrawl"
        """
        self.provider = provider
        self.session = requests.Session()
        self.session.headers.update({"User-Agent": USER_AGENT})
        if PROXY_URL:
            self.session.proxies = {"http": PROXY_URL, "https": PROXY_URL}

    def enrich_batch(self, leads: list[Lead], max_workers: int = 3) -> list[Lead]:
        """Enrich leads using AI extraction on their websites."""
        # Only process leads that still need enrichment
        needs_ai = [l for l in leads if l.website and not l.dm_name]
        if not needs_ai:
            print("  No leads need AI extraction.")
            return leads

        print(f"\n{'='*60}")
        print(f"  AI Contact Extractor ({self.provider})")
        print(f"  Processing: {len(needs_ai)} leads without decision makers")
        print(f"{'='*60}\n")

        with ThreadPoolExecutor(max_workers=max_workers) as executor:
            futures = {
                executor.submit(self._extract_from_site, lead): lead
                for lead in needs_ai
            }
            for i, future in enumerate(as_completed(futures)):
                lead = futures[future]
                try:
                    result = future.result()
                    if result:
                        self._apply_result(lead, result)
                        dm = f" | DM: {lead.dm_name}" if lead.dm_name else ""
                        print(f"  [{i+1}/{len(needs_ai)}] {lead.company_name[:40]}{dm}")
                    else:
                        print(f"  [{i+1}/{len(needs_ai)}] {lead.company_name[:40]}: No data extracted")
                except Exception as e:
                    print(f"  [{i+1}/{len(needs_ai)}] {lead.company_name[:40]}: ERROR - {e}")
                time.sleep(0.5)  # Rate limit

        dm_found = sum(1 for l in needs_ai if l.dm_name)
        print(f"\n  AI found {dm_found}/{len(needs_ai)} decision makers")
        return leads

    def _extract_from_site(self, lead: Lead) -> Optional[dict]:
        """Extract contact info from a website using AI."""
        base_url = lead.website
        if not base_url.startswith("http"):
            base_url = f"https://{base_url}"

        # Try contact-oriented pages first, then homepage
        pages_to_try = ["/about", "/about-us", "/team", "/our-team", "/contact", ""]
        page_content = ""

        for page_path in pages_to_try:
            try:
                url = base_url.rstrip("/") + page_path
                resp = self.session.get(url, timeout=SCRAPE_TIMEOUT, allow_redirects=True)
                if resp.status_code == 200:
                    soup = BeautifulSoup(resp.text, "html.parser")
                    # Remove scripts, styles, nav, footer
                    for tag in soup.select("script, style, nav, footer, header, noscript, iframe"):
                        tag.decompose()
                    text = soup.get_text(separator="\n", strip=True)
                    # Only keep meaningful content (skip very short pages)
                    if len(text) > 100:
                        page_content += f"\n\n--- {page_path or 'Homepage'} ---\n{text[:3000]}"
                        if len(page_content) > 8000:
                            break
            except Exception:
                continue

        if not page_content or len(page_content) < 50:
            return None

        # Send to LLM for extraction
        if self.provider == "gemini":
            return self._extract_with_gemini(page_content)
        elif self.provider == "firecrawl":
            return self._extract_with_firecrawl(lead.website)
        return None

    def _extract_with_gemini(self, content: str) -> Optional[dict]:
        """Use Google Gemini to extract contacts from page text."""
        if not GOOGLE_API_KEY:
            return None

        url = f"https://generativelanguage.googleapis.com/v1beta/models/gemini-2.0-flash:generateContent?key={GOOGLE_API_KEY}"
        prompt = EXTRACTION_PROMPT.format(content=content[:6000])

        try:
            resp = requests.post(url, json={
                "contents": [{"parts": [{"text": prompt}]}],
                "generationConfig": {
                    "temperature": 0.1,
                    "maxOutputTokens": 500,
                }
            }, timeout=30)

            if resp.status_code != 200:
                return None

            data = resp.json()
            text = data["candidates"][0]["content"]["parts"][0]["text"]

            # Parse JSON from response (handle markdown code blocks)
            text = re.sub(r"```json\s*", "", text)
            text = re.sub(r"```\s*", "", text)
            return json.loads(text.strip())
        except Exception:
            return None

    def _extract_with_firecrawl(self, website: str) -> Optional[dict]:
        """Use Firecrawl /extract endpoint."""
        if not FIRECRAWL_API_KEY:
            return None

        try:
            resp = requests.post(
                "https://api.firecrawl.dev/v1/extract",
                headers={"Authorization": f"Bearer {FIRECRAWL_API_KEY}"},
                json={
                    "urls": [website],
                    "prompt": "Find the business owner or CEO name, their email, phone number, and the company's general contact info.",
                    "schema": {
                        "type": "object",
                        "properties": {
                            "owner_name": {"type": "string"},
                            "owner_title": {"type": "string"},
                            "owner_email": {"type": "string"},
                            "owner_phone": {"type": "string"},
                            "company_email": {"type": "string"},
                            "company_phone": {"type": "string"},
                            "address": {"type": "string"},
                        }
                    }
                },
                timeout=60,
            )
            if resp.status_code == 200:
                data = resp.json()
                return data.get("data", {})
        except Exception:
            pass
        return None

    def _apply_result(self, lead: Lead, result: dict):
        """Apply AI extraction results to a lead."""
        if result.get("owner_name") and len(result["owner_name"]) > 3:
            lead.dm_name = result["owner_name"]
        if result.get("owner_title"):
            lead.dm_title = result["owner_title"]
        if result.get("owner_email"):
            lead.dm_email = result["owner_email"]
        if result.get("owner_phone"):
            lead.dm_phone = result["owner_phone"]
        if result.get("company_email") and not lead.company_email:
            lead.company_email = result["company_email"]
        if result.get("company_phone") and not lead.phone:
            lead.phone = result["company_phone"]
        if result.get("address") and not lead.address:
            lead.address = result["address"]

        lead.add_source(f"ai_{self.provider}")

"""
Lead Machine - BBB Enrichment Module

Scrapes Better Business Bureau profiles to find business owner names.
BBB profiles reliably contain owner info in "Mr./Ms. FirstName LastName, Title" format.

Two-step approach:
1. Find BBB profile URL via Google search
2. Extract owner name + title from profile page
"""
import re
import time
import json
from typing import Optional
from concurrent.futures import ThreadPoolExecutor, as_completed

import requests
from bs4 import BeautifulSoup

from models import Lead
from config.settings import (
    SCRAPE_DELAY, SCRAPE_TIMEOUT, MAX_CONCURRENT, USER_AGENT, PROXY_URL,
    DM_TITLES, OUTPUT_DIR,
)


# Honorifics that mark BBB-quality owner names
HONORIFICS = ["Mr.", "Ms.", "Mrs.", "Dr.", "Mr", "Ms", "Mrs", "Dr"]


class BBBEnricher:
    """
    Find and extract owner info from BBB profiles.

    Usage:
        bbb = BBBEnricher()
        leads = bbb.enrich_batch(leads)
    """

    def __init__(self, delay: float = SCRAPE_DELAY):
        self.delay = delay
        self.session = requests.Session()
        self.session.headers.update({
            "User-Agent": USER_AGENT,
            "Accept-Language": "en-US,en;q=0.9",
        })
        if PROXY_URL:
            self.session.proxies = {"http": PROXY_URL, "https": PROXY_URL}

    def enrich_batch(self, leads: list[Lead], max_workers: int = 3) -> list[Lead]:
        """Enrich leads by finding BBB profiles and extracting owner info."""
        needs_dm = [l for l in leads if not l.dm_name and l.company_name]
        if not needs_dm:
            print("  All leads already have decision makers.")
            return leads

        print(f"\n{'='*60}")
        print(f"  BBB Enrichment: {len(needs_dm)} leads without decision makers")
        print(f"{'='*60}\n")

        found = 0
        with ThreadPoolExecutor(max_workers=max_workers) as executor:
            futures = {
                executor.submit(self._enrich_single, lead): lead
                for lead in needs_dm
            }
            for i, future in enumerate(as_completed(futures)):
                lead = futures[future]
                try:
                    success = future.result()
                    if success:
                        found += 1
                        print(f"  [{i+1}/{len(needs_dm)}] {lead.company_name[:40]} → {lead.dm_name} ({lead.dm_title})")
                    else:
                        print(f"  [{i+1}/{len(needs_dm)}] {lead.company_name[:40]} → No BBB profile")
                except Exception as e:
                    print(f"  [{i+1}/{len(needs_dm)}] {lead.company_name[:40]} → ERROR: {e}")

        print(f"\n  BBB found: {found}/{len(needs_dm)} owners")
        return leads

    def _enrich_single(self, lead: Lead) -> bool:
        """Find BBB profile and extract owner for a single lead."""
        # Step 1: Find BBB profile URL
        bbb_url = self._find_bbb_profile(lead.company_name, lead.state or lead.city)
        if not bbb_url:
            return False

        lead.bbb_url = bbb_url
        time.sleep(self.delay)

        # Step 2: Extract owner from profile
        owner = self._extract_owner(bbb_url)
        if owner:
            lead.dm_name = owner["name"]
            lead.dm_title = owner.get("title", "")
            lead.add_source("bbb")
            return True

        return False

    def _find_bbb_profile(self, company_name: str, location: str = "") -> Optional[str]:
        """Find BBB profile URL via search."""
        query = f'site:bbb.org "{company_name}"'
        if location:
            query += f" {location}"

        # Try DuckDuckGo HTML (most reliable for programmatic access)
        try:
            from urllib.parse import quote_plus
            url = f"https://html.duckduckgo.com/html/?q={quote_plus(query)}"
            resp = self.session.get(url, timeout=SCRAPE_TIMEOUT)
            if resp.status_code == 200:
                # Find bbb.org URLs in results
                bbb_urls = re.findall(r'https?://www\.bbb\.org/us/[^\s"\'<>]+/profile/[^\s"\'<>]+', resp.text)
                if bbb_urls:
                    return bbb_urls[0].split('"')[0].split("'")[0]
        except Exception:
            pass

        # Fallback: try Google
        try:
            from urllib.parse import quote_plus
            url = f"https://www.google.com/search?q={quote_plus(query)}"
            resp = self.session.get(url, timeout=SCRAPE_TIMEOUT)
            if resp.status_code == 200:
                bbb_urls = re.findall(r'https?://www\.bbb\.org/us/[^\s"\'<>]+/profile/[^\s"\'<>]+', resp.text)
                if bbb_urls:
                    return bbb_urls[0].split('"')[0].split("'")[0]
        except Exception:
            pass

        return None

    def _extract_owner(self, bbb_url: str) -> Optional[dict]:
        """Extract owner name and title from a BBB profile page."""
        try:
            resp = self.session.get(bbb_url, timeout=SCRAPE_TIMEOUT)
            if resp.status_code != 200:
                return None

            text = resp.text

            # Pattern 1: Honorific + Name + Title
            # "Mr. Robert Skidmore, Owner"
            for honorific in HONORIFICS:
                pattern = rf"{re.escape(honorific)}\.?\s+([A-Z][a-z]+(?:\s+[A-Z][a-z]+)+)\s*,\s*(\w[\w\s]*)"
                matches = re.findall(pattern, text)
                for name, title in matches:
                    title_clean = title.strip().rstrip(".")
                    if any(t in title_clean.lower() for t in DM_TITLES):
                        return {"name": f"{honorific} {name}".strip(), "title": title_clean}

            # Pattern 2: Name, Title (without honorific)
            for title_kw in DM_TITLES:
                pattern = rf"([A-Z][a-z]+(?:\s+[A-Z]\.?)(?:\s+[A-Z][a-z]+)+)\s*,\s*{title_kw}"
                matches = re.findall(pattern, text, re.IGNORECASE)
                for name in matches:
                    if len(name) > 4 and " " in name:
                        return {"name": name.strip(), "title": title_kw.title()}

            # Pattern 3: Business contact section
            soup = BeautifulSoup(text, "html.parser")
            for section in soup.select("[class*='contact'], [class*='principal'], [class*='management']"):
                section_text = section.get_text()
                for honorific in HONORIFICS:
                    pattern = rf"{re.escape(honorific)}\.?\s+([A-Z][a-z]+(?:\s+[A-Z][a-z]+)+)"
                    matches = re.findall(pattern, section_text)
                    for name in matches:
                        if len(name) > 4:
                            return {"name": f"{honorific} {name}".strip(), "title": "Principal"}

        except Exception:
            pass

        return None

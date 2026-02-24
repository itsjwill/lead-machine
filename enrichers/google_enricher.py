"""
Lead Machine - Free Contact Enrichment via Google Search

Replaces Apollo.io ($49-149/mo) with:
1. Google search: "{company name} owner" → find decision maker names
2. Google search: "{company name} CEO founder president" → titles
3. OpenCorporates: Free business registry → registered agent names
4. State Secretary of State sites → officer/agent names (public record)

100% free. Uses publicly available information.
"""
import re
import time
import json
from typing import Optional
from urllib.parse import quote_plus

import requests
from bs4 import BeautifulSoup

from models import Lead
from config.settings import (
    SCRAPE_DELAY, SCRAPE_TIMEOUT, USER_AGENT, PROXY_URL, DM_TITLES,
)


class GoogleEnricher:
    """
    Find decision maker names via Google search + public records.

    Usage:
        enricher = GoogleEnricher()
        leads = enricher.enrich_batch(leads)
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

    def enrich_batch(self, leads: list[Lead]) -> list[Lead]:
        """Find owner names for leads that don't have them."""
        needs_dm = [l for l in leads if not l.dm_name and l.company_name]
        if not needs_dm:
            print("  All leads already have decision makers.")
            return leads

        print(f"\n{'='*60}")
        print(f"  Google Owner Search (FREE): {len(needs_dm)} leads")
        print(f"{'='*60}\n")

        found = 0
        for i, lead in enumerate(needs_dm):
            # Try multiple search strategies
            result = (
                self._search_owner_google(lead) or
                self._search_opencorporates(lead) or
                self._search_linkedin_snippet(lead)
            )

            if result:
                lead.dm_name = result.get("name", "")
                lead.dm_title = result.get("title", "")
                if result.get("source"):
                    lead.add_source(result["source"])
                found += 1
                print(f"  [{i+1}/{len(needs_dm)}] {lead.company_name[:35]} → {lead.dm_name} ({lead.dm_title})")
            else:
                print(f"  [{i+1}/{len(needs_dm)}] {lead.company_name[:35]} → Not found")

            time.sleep(self.delay)

        print(f"\n  Owners found: {found}/{len(needs_dm)}")
        return leads

    def _search_owner_google(self, lead: Lead) -> Optional[dict]:
        """Search Google for the business owner."""
        queries = [
            f'"{lead.company_name}" owner',
            f'"{lead.company_name}" president CEO founder',
        ]
        if lead.state:
            queries = [f"{q} {lead.state}" for q in queries]

        for query in queries:
            try:
                url = f"https://www.google.com/search?q={quote_plus(query)}&num=10"
                resp = self.session.get(url, timeout=SCRAPE_TIMEOUT)
                if resp.status_code != 200:
                    continue

                soup = BeautifulSoup(resp.text, "html.parser")
                text = soup.get_text(separator=" ")

                # Look for name patterns near title keywords
                for title_kw in DM_TITLES:
                    # Pattern: "Name, Title" or "Name - Title"
                    pattern = rf"([A-Z][a-z]+(?:\s+[A-Z]\.?)(?:\s+[A-Z][a-z]+)+)\s*[,\-–|]\s*{title_kw}"
                    matches = re.findall(pattern, text, re.IGNORECASE)
                    for name in matches:
                        if self._is_valid_name(name, lead.company_name):
                            return {"name": name.strip(), "title": title_kw.title(), "source": "google_search"}

                    # Reverse: "Title: Name" or "Title - Name"
                    pattern = rf"{title_kw}\s*[:\-–|]\s*([A-Z][a-z]+(?:\s+[A-Z]\.?)(?:\s+[A-Z][a-z]+)+)"
                    matches = re.findall(pattern, text, re.IGNORECASE)
                    for name in matches:
                        if self._is_valid_name(name, lead.company_name):
                            return {"name": name.strip(), "title": title_kw.title(), "source": "google_search"}

                # Look for featured snippet / knowledge panel
                for div in soup.select("div.BNeawe, div.kCrYT, div[data-attrid]"):
                    div_text = div.get_text()
                    for title_kw in ["owner", "president", "ceo", "founder"]:
                        if title_kw in div_text.lower():
                            # Extract name near the keyword
                            pattern = rf"([A-Z][a-z]+(?:\s+[A-Z][a-z]+)+)"
                            names = re.findall(pattern, div_text)
                            for name in names:
                                if self._is_valid_name(name, lead.company_name):
                                    return {"name": name, "title": title_kw.title(), "source": "google_search"}

                time.sleep(self.delay)

            except Exception:
                continue

        return None

    def _search_opencorporates(self, lead: Lead) -> Optional[dict]:
        """Search OpenCorporates for registered agent / officer."""
        try:
            # Free tier: no API key needed for basic search
            company = quote_plus(lead.company_name)
            url = f"https://api.opencorporates.com/v0.4/companies/search?q={company}"
            if lead.state:
                url += f"&jurisdiction_code=us_{lead.state.lower()}"

            resp = self.session.get(url, timeout=SCRAPE_TIMEOUT)
            if resp.status_code != 200:
                return None

            data = resp.json()
            companies = data.get("results", {}).get("companies", [])

            for co_wrapper in companies[:3]:
                co = co_wrapper.get("company", {})
                # Check for agent name
                agent = co.get("agent_name", "")
                if agent and self._is_valid_name(agent, lead.company_name):
                    return {"name": agent, "title": "Registered Agent", "source": "opencorporates"}

                # Try to get officers
                co_url = co.get("opencorporates_url", "")
                if co_url:
                    officers = self._get_officers(co_url)
                    if officers:
                        return officers

        except Exception:
            pass
        return None

    def _get_officers(self, company_url: str) -> Optional[dict]:
        """Get officers from an OpenCorporates company page."""
        try:
            # Convert web URL to API URL
            api_url = company_url.replace("opencorporates.com/companies", "api.opencorporates.com/v0.4/companies")
            resp = self.session.get(api_url, timeout=SCRAPE_TIMEOUT)
            if resp.status_code != 200:
                return None

            data = resp.json()
            officers = data.get("results", {}).get("company", {}).get("officers", [])

            for officer_wrapper in officers:
                officer = officer_wrapper.get("officer", {})
                name = officer.get("name", "")
                position = officer.get("position", "")

                if name and len(name) > 3 and " " in name:
                    # OpenCorporates sometimes stores names as "SMITH, JOHN"
                    if "," in name:
                        parts = name.split(",")
                        name = f"{parts[1].strip()} {parts[0].strip()}"
                    name = name.title()
                    return {"name": name, "title": position or "Officer", "source": "opencorporates"}

        except Exception:
            pass
        return None

    def _search_linkedin_snippet(self, lead: Lead) -> Optional[dict]:
        """Search Google for LinkedIn profiles of the business owner."""
        try:
            query = f'site:linkedin.com/in/ "{lead.company_name}" owner OR president OR CEO OR founder'
            url = f"https://www.google.com/search?q={quote_plus(query)}&num=5"
            resp = self.session.get(url, timeout=SCRAPE_TIMEOUT)
            if resp.status_code != 200:
                return None

            soup = BeautifulSoup(resp.text, "html.parser")

            # LinkedIn results show "Name - Title - Company" in the title
            for h3 in soup.select("h3"):
                text = h3.get_text()
                # Pattern: "John Smith - Owner - Acme Title Company"
                parts = re.split(r"\s*[-–|]\s*", text)
                if len(parts) >= 2:
                    name = parts[0].strip()
                    title = parts[1].strip() if len(parts) > 1 else ""

                    # Validate it's a person name
                    if self._is_valid_name(name, lead.company_name):
                        # Check title matches DM titles
                        title_lower = title.lower()
                        for dm in DM_TITLES:
                            if dm in title_lower:
                                return {"name": name, "title": title, "source": "linkedin_snippet"}

        except Exception:
            pass
        return None

    def _is_valid_name(self, name: str, company_name: str = "") -> bool:
        """Validate that text looks like a real person name."""
        if not name or len(name) < 4 or len(name) > 55:
            return False
        if " " not in name:
            return False

        # Don't accept company name as person name
        if company_name:
            from models import normalize_name
            if normalize_name(name) == normalize_name(company_name):
                return False

        # Junk patterns
        junk = ["title", "company", "services", "insurance", "escrow", "click",
                "learn", "more", "view", "home", "search", "menu", "about",
                "contact", "login", "privacy", "cookie", "linkedin", "facebook"]
        words = name.lower().split()
        for w in words:
            if w in junk:
                return False

        # Must have alphabetic characters
        if not re.search(r"[A-Z]", name):
            return False
        if re.search(r"\d", name):
            return False

        return True

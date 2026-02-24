"""
Lead Machine - Website Crawler

Visits company websites and extracts contact information:
- Emails (personal + generic)
- Phone numbers
- Decision maker names from About/Team/Contact pages
- Social media links

Uses requests + BeautifulSoup for speed, with optional Playwright
fallback for JS-heavy sites.
"""
import re
import time
import json
from typing import Optional
from concurrent.futures import ThreadPoolExecutor, as_completed
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup

from models import Lead, normalize_phone
from config.settings import (
    SCRAPE_DELAY, SCRAPE_TIMEOUT, MAX_CONCURRENT,
    USER_AGENT, PROXY_URL, CONTACT_PAGES, GENERIC_EMAILS,
    DM_TITLES, JUNK_WORDS, OUTPUT_DIR,
)


class WebsiteCrawler:
    """
    Crawl company websites to extract contact information.

    Usage:
        crawler = WebsiteCrawler()
        leads = crawler.enrich_batch(leads)  # Enrich existing leads with website data
    """

    def __init__(self, delay: float = SCRAPE_DELAY):
        self.delay = delay
        self.session = requests.Session()
        self.session.headers.update({
            "User-Agent": USER_AGENT,
            "Accept-Language": "en-US,en;q=0.9",
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        })
        if PROXY_URL:
            self.session.proxies = {"http": PROXY_URL, "https": PROXY_URL}

    def enrich_batch(self, leads: list[Lead], max_workers: int = MAX_CONCURRENT) -> list[Lead]:
        """Enrich a batch of leads by crawling their websites."""
        sites_to_crawl = [l for l in leads if l.website and not l.enriched]
        if not sites_to_crawl:
            print("  No websites to crawl.")
            return leads

        print(f"\n{'='*60}")
        print(f"  Website Crawler: Enriching {len(sites_to_crawl)} leads")
        print(f"  Workers: {max_workers} | Pages per site: {len(CONTACT_PAGES) + 1}")
        print(f"{'='*60}\n")

        with ThreadPoolExecutor(max_workers=max_workers) as executor:
            futures = {
                executor.submit(self._crawl_site, lead): lead
                for lead in sites_to_crawl
            }
            for i, future in enumerate(as_completed(futures)):
                lead = futures[future]
                try:
                    future.result()
                    dm = f" | DM: {lead.dm_name}" if lead.dm_name else ""
                    email = f" | Email: {lead.best_email}" if lead.best_email else ""
                    print(f"  [{i+1}/{len(sites_to_crawl)}] {lead.company_name[:40]}{dm}{email}")
                except Exception as e:
                    print(f"  [{i+1}/{len(sites_to_crawl)}] {lead.company_name[:40]}: ERROR - {e}")

        enriched_count = sum(1 for l in sites_to_crawl if l.enriched)
        dm_count = sum(1 for l in sites_to_crawl if l.dm_name)
        email_count = sum(1 for l in sites_to_crawl if l.best_email)
        print(f"\n  Enriched: {enriched_count}/{len(sites_to_crawl)}")
        print(f"  Decision Makers: {dm_count}")
        print(f"  Emails found: {email_count}")

        return leads

    def _crawl_site(self, lead: Lead):
        """Crawl a single website and extract contact info."""
        base_url = lead.website
        if not base_url.startswith("http"):
            base_url = f"https://{base_url}"

        # Crawl homepage + contact pages
        pages_to_try = [""] + list(CONTACT_PAGES)
        all_emails = set()
        all_phones = set()
        all_socials = {}

        for page_path in pages_to_try:
            url = urljoin(base_url.rstrip("/") + "/", page_path.lstrip("/"))
            try:
                resp = self.session.get(url, timeout=SCRAPE_TIMEOUT, allow_redirects=True)
                if resp.status_code != 200:
                    continue

                soup = BeautifulSoup(resp.text, "html.parser")
                text = soup.get_text(separator=" ")

                # Extract emails
                emails = re.findall(r"[a-zA-Z0-9._%+\-]+@[a-zA-Z0-9.\-]+\.[a-zA-Z]{2,}", text)
                emails = [e.lower() for e in emails if not self._is_junk_email(e)]
                all_emails.update(emails)

                # Extract phones
                phones = re.findall(r"[\(]?\d{3}[\)]?[-.\s]?\d{3}[-.\s]?\d{4}", text)
                all_phones.update(phones)

                # Extract social links
                socials = self._extract_socials(soup)
                all_socials.update(socials)

                # Try to find decision maker
                if not lead.dm_name:
                    dm = self._extract_decision_maker(soup, text)
                    if dm:
                        lead.dm_name = dm.get("name", "")
                        lead.dm_title = dm.get("title", "")

                time.sleep(0.3)  # Small delay between pages

            except requests.RequestException:
                continue

        # Apply extracted data to lead
        personal_emails = [e for e in all_emails if not self._is_generic_email(e)]
        generic_emails = [e for e in all_emails if self._is_generic_email(e)]

        if personal_emails:
            lead.dm_email = personal_emails[0]
        if generic_emails:
            lead.company_email = generic_emails[0]
        if not lead.email:
            lead.email = lead.dm_email or lead.company_email

        if all_phones and not lead.phone:
            lead.phone = normalize_phone(list(all_phones)[0])

        # Social media
        lead.facebook = all_socials.get("facebook", "")
        lead.linkedin = all_socials.get("linkedin", "")
        lead.twitter = all_socials.get("twitter", "")
        lead.instagram = all_socials.get("instagram", "")

        lead.enriched = True
        lead.add_source("website_crawler")

    def _extract_decision_maker(self, soup: BeautifulSoup, text: str) -> Optional[dict]:
        """Try to extract decision maker name and title from page."""

        # Strategy 1: Look for title keywords near names
        for title_keyword in DM_TITLES:
            pattern = rf"([A-Z][a-z]+(?:\s+[A-Z][a-z]+)+)\s*[,\-–|]\s*{title_keyword}"
            matches = re.findall(pattern, text, re.IGNORECASE)
            for name in matches:
                if self._is_valid_name(name):
                    return {"name": name.strip(), "title": title_keyword.title()}

            # Reverse: title then name
            pattern = rf"{title_keyword}\s*[,\-–|:]\s*([A-Z][a-z]+(?:\s+[A-Z][a-z]+)+)"
            matches = re.findall(pattern, text, re.IGNORECASE)
            for name in matches:
                if self._is_valid_name(name):
                    return {"name": name.strip(), "title": title_keyword.title()}

        # Strategy 2: Team/bio sections
        for section in soup.select("[class*='team'], [class*='bio'], [class*='staff'], [class*='leader'], [class*='about']"):
            headings = section.select("h2, h3, h4")
            for h in headings:
                name = h.get_text(strip=True)
                if self._is_valid_name(name):
                    # Look for title in next sibling
                    title = ""
                    next_el = h.find_next_sibling(["p", "span", "div"])
                    if next_el:
                        t = next_el.get_text(strip=True)
                        for kw in DM_TITLES:
                            if kw in t.lower():
                                title = t
                                break
                    if title:
                        return {"name": name, "title": title}

        # Strategy 3: Honorific patterns (Mr., Ms., Dr.)
        pattern = r"(?:Mr\.|Ms\.|Mrs\.|Dr\.)\s+([A-Z][a-z]+(?:\s+[A-Z][a-z]+)+)"
        matches = re.findall(pattern, text)
        for name in matches:
            if self._is_valid_name(name):
                return {"name": name.strip(), "title": ""}

        return None

    def _extract_socials(self, soup: BeautifulSoup) -> dict:
        """Extract social media links from page."""
        socials = {}
        for a in soup.select("a[href]"):
            href = a.get("href", "").lower()
            if "facebook.com/" in href and "/sharer" not in href:
                socials["facebook"] = href
            elif "linkedin.com/company/" in href or "linkedin.com/in/" in href:
                socials["linkedin"] = href
            elif ("twitter.com/" in href or "x.com/" in href) and "/intent" not in href:
                socials["twitter"] = href
            elif "instagram.com/" in href:
                socials["instagram"] = href
        return socials

    def _is_valid_name(self, name: str) -> bool:
        """Check if text looks like a real person name."""
        if not name or len(name) < 4 or len(name) > 50:
            return False
        if " " not in name:
            return False
        words = name.lower().split()
        for word in words:
            if word in JUNK_WORDS:
                return False
        if re.search(r"\d", name):
            return False
        return True

    def _is_generic_email(self, email: str) -> bool:
        """Check if email is a generic company address."""
        local = email.split("@")[0].lower()
        return local in GENERIC_EMAILS

    def _is_junk_email(self, email: str) -> bool:
        """Check if email is clearly not a real contact."""
        junk_patterns = ["example.com", "test.com", "sentry.io", "wixpress.com",
                         "wordpress.com", "squarespace.com", "godaddy.com",
                         "protection", "abuse@", "noreply", "no-reply",
                         ".png", ".jpg", ".gif", ".css", ".js"]
        email_lower = email.lower()
        return any(p in email_lower for p in junk_patterns)

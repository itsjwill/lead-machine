"""
Lead Machine - Multi-Engine Search Scraper

Scrapes Google, Bing, and DuckDuckGo search results to discover
businesses by category. Combines results from multiple engines
for maximum coverage.

Unlike Google Maps, this finds business WEBSITES directly, which
is useful for industries that don't always show up on Maps.
"""
import re
import time
import base64
import json
from typing import Optional
from urllib.parse import quote_plus, unquote, urlparse
from concurrent.futures import ThreadPoolExecutor, as_completed

import requests
from bs4 import BeautifulSoup

from models import Lead, normalize_phone, normalize_domain
from config.settings import (
    SCRAPE_DELAY, SCRAPE_TIMEOUT, MAX_RETRIES, MAX_CONCURRENT,
    USER_AGENT, PROXY_URL, OUTPUT_DIR,
)


# Domains to skip (aggregators, social, directories)
SKIP_DOMAINS = {
    "yelp.com", "yellowpages.com", "facebook.com", "linkedin.com",
    "instagram.com", "twitter.com", "bbb.org", "mapquest.com",
    "angi.com", "homeadvisor.com", "thumbtack.com", "manta.com",
    "superpages.com", "whitepages.com", "chamberofcommerce.com",
    "bizapedia.com", "dnb.com", "zoominfo.com", "crunchbase.com",
    "glassdoor.com", "indeed.com", "google.com", "bing.com",
    "duckduckgo.com", "wikipedia.org", "youtube.com", "reddit.com",
    "pinterest.com", "tiktok.com", "apple.com", "amazon.com",
    "nextdoor.com", "patch.com", "foursquare.com", "tripadvisor.com",
    "expertise.com", "bark.com", "trustpilot.com",
}


class SearchEngineScraper:
    """
    Multi-engine search for business websites.

    Usage:
        scraper = SearchEngineScraper()
        leads = scraper.search("title company", "Columbus, OH")
        leads = scraper.search_batch("title company", ["Columbus OH", "Cleveland OH"])
    """

    def __init__(self, engines: list[str] = None, delay: float = SCRAPE_DELAY):
        self.engines = engines or ["google", "bing", "duckduckgo"]
        self.delay = delay
        self.session = requests.Session()
        self.session.headers.update({
            "User-Agent": USER_AGENT,
            "Accept-Language": "en-US,en;q=0.9",
        })
        if PROXY_URL:
            self.session.proxies = {"http": PROXY_URL, "https": PROXY_URL}
        self.results: list[Lead] = []
        self._seen_domains: set[str] = set()

    def search(self, category: str, location: str, engines: list[str] = None) -> list[Lead]:
        """Search all engines for a category + location."""
        engines = engines or self.engines
        all_leads = []

        for engine in engines:
            try:
                if engine == "google":
                    leads = self._search_google(category, location)
                elif engine == "bing":
                    leads = self._search_bing(category, location)
                elif engine == "duckduckgo":
                    leads = self._search_ddg(category, location)
                else:
                    continue
                all_leads.extend(leads)
                time.sleep(self.delay)
            except Exception as e:
                print(f"    {engine} error: {e}")

        return all_leads

    def search_batch(self, category: str, locations: list[str]) -> list[Lead]:
        """Search across multiple locations."""
        print(f"\n{'='*60}")
        print(f"  Search Engine Discovery: '{category}'")
        print(f"  Locations: {len(locations)} | Engines: {', '.join(self.engines)}")
        print(f"{'='*60}\n")

        for i, loc in enumerate(locations):
            leads = self.search(category, loc)
            new_count = 0
            for lead in leads:
                if self._dedupe(lead):
                    lead.add_source("search_engine")
                    self.results.append(lead)
                    new_count += 1
            print(f"  [{i+1}/{len(locations)}] {loc}: {len(leads)} found, {new_count} new")
            time.sleep(self.delay)

        print(f"\n  Total unique: {len(self.results)}")
        return self.results

    def _search_google(self, category: str, location: str) -> list[Lead]:
        """Scrape Google web search results."""
        query = quote_plus(f"{category} {location}")
        url = f"https://www.google.com/search?q={query}&num=50"

        resp = self._get(url)
        if not resp:
            return []

        soup = BeautifulSoup(resp.text, "html.parser")
        leads = []

        for div in soup.select("div.g, div[data-sokoban-container]"):
            a = div.select_one("a[href^='http']")
            if not a:
                continue

            href = a.get("href", "")
            domain = normalize_domain(href)
            if self._should_skip(domain):
                continue

            lead = Lead()
            lead.website = href
            lead.domain = domain

            # Title
            title_el = div.select_one("h3")
            if title_el:
                lead.company_name = title_el.get_text(strip=True)

            # Snippet for phone
            snippet = div.get_text()
            phones = re.findall(r"[\(]?\d{3}[\)]?[-.\s]?\d{3}[-.\s]?\d{4}", snippet)
            if phones:
                lead.phone = normalize_phone(phones[0])

            if lead.company_name:
                leads.append(lead)

        return leads

    def _search_bing(self, category: str, location: str) -> list[Lead]:
        """Scrape Bing search results."""
        query = quote_plus(f"{category} {location}")
        url = f"https://www.bing.com/search?q={query}&count=50"

        resp = self._get(url)
        if not resp:
            return []

        soup = BeautifulSoup(resp.text, "html.parser")
        leads = []

        for li in soup.select("li.b_algo"):
            a = li.select_one("h2 a")
            if not a:
                continue

            href = a.get("href", "")
            # Bing sometimes wraps URLs
            href = self._decode_bing_url(href)
            domain = normalize_domain(href)
            if self._should_skip(domain):
                continue

            lead = Lead()
            lead.website = href
            lead.domain = domain
            lead.company_name = a.get_text(strip=True)

            # Snippet for phone
            snippet_el = li.select_one("p, div.b_caption")
            if snippet_el:
                text = snippet_el.get_text()
                phones = re.findall(r"[\(]?\d{3}[\)]?[-.\s]?\d{3}[-.\s]?\d{4}", text)
                if phones:
                    lead.phone = normalize_phone(phones[0])

            if lead.company_name:
                leads.append(lead)

        return leads

    def _search_ddg(self, category: str, location: str) -> list[Lead]:
        """Scrape DuckDuckGo HTML results."""
        query = quote_plus(f"{category} {location}")
        url = f"https://html.duckduckgo.com/html/?q={query}"

        resp = self._get(url)
        if not resp:
            return []

        soup = BeautifulSoup(resp.text, "html.parser")
        leads = []

        for result in soup.select("div.result, div.links_main"):
            a = result.select_one("a.result__a, a.result__url")
            if not a:
                continue

            href = a.get("href", "")
            if "duckduckgo.com" in href:
                # Extract actual URL from DDG redirect
                from urllib.parse import parse_qs, urlparse
                parsed = urlparse(href)
                params = parse_qs(parsed.query)
                href = params.get("uddg", [href])[0]

            domain = normalize_domain(href)
            if self._should_skip(domain):
                continue

            lead = Lead()
            lead.website = href
            lead.domain = domain

            title_el = result.select_one("a.result__a")
            if title_el:
                lead.company_name = title_el.get_text(strip=True)

            snippet_el = result.select_one("a.result__snippet")
            if snippet_el:
                text = snippet_el.get_text()
                phones = re.findall(r"[\(]?\d{3}[\)]?[-.\s]?\d{3}[-.\s]?\d{4}", text)
                if phones:
                    lead.phone = normalize_phone(phones[0])

            if lead.company_name:
                leads.append(lead)

        return leads

    def _get(self, url: str) -> Optional[requests.Response]:
        """HTTP GET with retries."""
        for attempt in range(MAX_RETRIES):
            try:
                resp = self.session.get(url, timeout=SCRAPE_TIMEOUT)
                if resp.status_code == 429:
                    time.sleep((attempt + 1) * 10)
                    continue
                if resp.status_code == 200:
                    return resp
            except requests.RequestException:
                time.sleep(self.delay * (attempt + 1))
        return None

    def _decode_bing_url(self, href: str) -> str:
        """Decode Bing's /ck/a redirect wrapper."""
        if "/ck/a?" not in href:
            return href
        try:
            from urllib.parse import parse_qs, urlparse
            parsed = urlparse(href)
            params = parse_qs(parsed.query)
            if "u" in params:
                encoded = params["u"][0]
                if encoded.startswith("a1"):
                    encoded = encoded[2:]
                decoded = base64.b64decode(encoded + "==").decode("utf-8", errors="ignore")
                if decoded.startswith("http"):
                    return decoded
        except Exception:
            pass
        return href

    def _should_skip(self, domain: str) -> bool:
        """Check if domain is an aggregator we should skip."""
        if not domain:
            return True
        for skip in SKIP_DOMAINS:
            if skip in domain:
                return True
        return False

    def _dedupe(self, lead: Lead) -> bool:
        """Return True if this lead is new."""
        if lead.domain and lead.domain in self._seen_domains:
            return False
        if lead.domain:
            self._seen_domains.add(lead.domain)
        return True

    def export(self, filename: str = "search_results"):
        """Export results to JSON and CSV."""
        import csv as csv_mod
        json_path = OUTPUT_DIR / f"{filename}.json"
        with open(json_path, "w") as f:
            json.dump([l.to_dict() for l in self.results], f, indent=2)

        csv_path = OUTPUT_DIR / f"{filename}.csv"
        if self.results:
            fields = list(self.results[0].to_dict().keys())
            with open(csv_path, "w", newline="") as f:
                writer = csv_mod.DictWriter(f, fieldnames=fields)
                writer.writeheader()
                for lead in self.results:
                    writer.writerow(lead.to_dict())

        print(f"  Exported: {json_path} ({len(self.results)} leads)")
        return json_path, csv_path

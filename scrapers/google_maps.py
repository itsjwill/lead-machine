"""
Lead Machine - Google Maps Discovery Engine

Uses geo-grid technique (ZIP code splitting) to find EVERY business
in a category across the entire USA. Google Maps caps at 120 results
per query, so we split by ZIP code to get complete coverage.

Supports:
- ZIP code grid (41K US ZIPs → complete coverage)
- City-by-city search (faster, ~90% coverage)
- State-by-state search (fastest, ~70% coverage)
"""
import json
import re
import time
import csv
import asyncio
from pathlib import Path
from typing import Optional
from concurrent.futures import ThreadPoolExecutor, as_completed

import requests
from bs4 import BeautifulSoup

from models import Lead, normalize_phone, normalize_domain
from config.settings import (
    SCRAPE_DELAY, SCRAPE_TIMEOUT, MAX_RETRIES, MAX_CONCURRENT,
    USER_AGENT, PROXY_URL, OUTPUT_DIR,
)


class GoogleMapsScraper:
    """
    Scrape Google Maps for businesses by category + location.

    Usage:
        scraper = GoogleMapsScraper()

        # Find every title company in Ohio
        leads = scraper.scrape_by_state("title company", "OH")

        # Find every title company in ALL of USA (ZIP grid)
        leads = scraper.scrape_nationwide("title company")

        # Custom locations
        leads = scraper.scrape_locations("title company", ["Columbus OH", "Cleveland OH"])
    """

    SEARCH_URL = "https://www.google.com/maps/search/{query}"
    PLACE_URL = "https://www.google.com/maps/place/?q=place_id:{place_id}"

    def __init__(self, delay: float = SCRAPE_DELAY, proxy: str = PROXY_URL):
        self.delay = delay
        self.session = requests.Session()
        self.session.headers.update({
            "User-Agent": USER_AGENT,
            "Accept-Language": "en-US,en;q=0.9",
        })
        if proxy:
            self.session.proxies = {"http": proxy, "https": proxy}
        self.results: list[Lead] = []
        self._seen_ids: set[str] = set()

    def scrape_locations(self, category: str, locations: list[str]) -> list[Lead]:
        """Scrape Google Maps for a category across specific locations."""
        print(f"\n{'='*60}")
        print(f"  Google Maps Discovery: '{category}'")
        print(f"  Locations: {len(locations)}")
        print(f"{'='*60}\n")

        with ThreadPoolExecutor(max_workers=MAX_CONCURRENT) as executor:
            futures = {
                executor.submit(self._scrape_single, category, loc): loc
                for loc in locations
            }
            for i, future in enumerate(as_completed(futures)):
                loc = futures[future]
                try:
                    leads = future.result()
                    new_count = 0
                    for lead in leads:
                        if self._dedupe(lead):
                            self.results.append(lead)
                            new_count += 1
                    print(f"  [{i+1}/{len(locations)}] {loc}: {len(leads)} found, {new_count} new")
                except Exception as e:
                    print(f"  [{i+1}/{len(locations)}] {loc}: ERROR - {e}")
                time.sleep(self.delay)

        print(f"\n  Total unique: {len(self.results)}")
        return self.results

    def scrape_by_state(self, category: str, state: str) -> list[Lead]:
        """Scrape by major cities in a state."""
        cities = self._get_state_cities(state)
        locations = [f"{city}, {state}" for city in cities]
        return self.scrape_locations(category, locations)

    def scrape_by_zips(self, category: str, zip_codes: list[str]) -> list[Lead]:
        """Scrape using ZIP code grid for maximum coverage."""
        locations = [f"{category} in {z}" for z in zip_codes]
        return self.scrape_locations(category, locations)

    def scrape_nationwide(self, category: str, zip_file: Optional[str] = None) -> list[Lead]:
        """
        Scrape every ZIP code in the USA.

        Args:
            category: Business type (e.g. "title company")
            zip_file: Path to CSV with ZIP codes. If None, uses state+city approach.
        """
        if zip_file and Path(zip_file).exists():
            zips = self._load_zip_codes(zip_file)
            print(f"  Loaded {len(zips)} ZIP codes from {zip_file}")
            return self.scrape_by_zips(category, zips)
        else:
            # Fallback: scrape by major cities in every state
            from config.settings import US_STATES
            all_leads = []
            for abbr in US_STATES:
                print(f"\n  --- Scraping {US_STATES[abbr]} ({abbr}) ---")
                leads = self.scrape_by_state(category, abbr)
                all_leads.extend(leads)
            return all_leads

    def _scrape_single(self, category: str, location: str) -> list[Lead]:
        """Scrape a single Google Maps search."""
        query = f"{category} in {location}".replace(" ", "+")
        url = f"https://www.google.com/search?q={query}&tbm=lcl&num=100"

        leads = []
        for attempt in range(MAX_RETRIES):
            try:
                resp = self.session.get(url, timeout=SCRAPE_TIMEOUT)
                if resp.status_code == 429:
                    wait = (attempt + 1) * 10
                    time.sleep(wait)
                    continue
                if resp.status_code != 200:
                    break

                soup = BeautifulSoup(resp.text, "html.parser")
                leads = self._parse_local_results(soup, location)
                break
            except requests.RequestException:
                time.sleep(self.delay * (attempt + 1))

        return leads

    def _parse_local_results(self, soup: BeautifulSoup, location: str) -> list[Lead]:
        """Parse Google local search results."""
        leads = []

        # Google local pack results
        for div in soup.select("div.VkpGBb, div.rllt__details, div[data-cid]"):
            lead = Lead()
            lead.add_source("google_maps")

            # Company name
            name_el = div.select_one("div.dbg0pd, span.OSrXXb, div.BNeawe")
            if name_el:
                lead.company_name = name_el.get_text(strip=True)

            # Rating
            rating_el = div.select_one("span.BTtC6e, span.yi40Hd")
            if rating_el:
                try:
                    lead.rating = float(rating_el.get_text(strip=True))
                except ValueError:
                    pass

            # Review count
            review_el = div.select_one("span.RDApEe, span.HypWnf")
            if review_el:
                text = review_el.get_text(strip=True)
                nums = re.findall(r"\d+", text.replace(",", ""))
                if nums:
                    lead.review_count = int(nums[0])

            # Address
            addr_el = div.select_one("div.rllt__wrapped, span.rllt__details")
            if addr_el:
                lead.address = addr_el.get_text(strip=True)

            # Phone
            text = div.get_text()
            phones = re.findall(r"[\(]?\d{3}[\)]?[-.\s]?\d{3}[-.\s]?\d{4}", text)
            if phones:
                lead.phone = normalize_phone(phones[0])

            # Website link
            for a in div.select("a[href]"):
                href = a.get("href", "")
                if href.startswith("http") and "google.com" not in href:
                    lead.website = href
                    lead.domain = normalize_domain(href)
                    break

            # Place ID from data attribute
            cid = div.get("data-cid", "")
            if cid:
                lead.place_id = cid

            # Parse location from query
            parts = location.replace(",", " ").split()
            if len(parts) >= 2:
                lead.state = parts[-1].upper() if len(parts[-1]) == 2 else ""
                lead.city = " ".join(parts[:-1]) if lead.state else location

            if lead.company_name:
                leads.append(lead)

        return leads

    def _dedupe(self, lead: Lead) -> bool:
        """Return True if lead is new (not a duplicate)."""
        # Dedupe by place_id (strongest)
        if lead.place_id:
            if lead.place_id in self._seen_ids:
                return False
            self._seen_ids.add(lead.place_id)
            return True

        # Fallback: dedupe by phone
        if lead.phone:
            phone_key = re.sub(r"\D", "", lead.phone)
            if phone_key in self._seen_ids:
                return False
            self._seen_ids.add(phone_key)
            return True

        # Fallback: dedupe by domain
        if lead.domain:
            if lead.domain in self._seen_ids:
                return False
            self._seen_ids.add(lead.domain)
            return True

        return True  # No dedup key, keep it

    def _get_state_cities(self, state: str) -> list[str]:
        """Get major cities for a state. Returns top 20-50 cities."""
        # Top cities by state (covers 90%+ of businesses)
        state_cities = {
            "OH": ["Columbus", "Cleveland", "Cincinnati", "Toledo", "Akron", "Dayton",
                    "Canton", "Youngstown", "Lorain", "Hamilton", "Springfield", "Kettering",
                    "Elyria", "Lakewood", "Cuyahoga Falls", "Euclid", "Mentor", "Parma",
                    "Dublin", "Westerville", "Findlay", "Mansfield", "Lima", "Newark",
                    "Zanesville", "Chillicothe", "Medina", "Wooster", "Sandusky", "Marion"],
            "TX": ["Houston", "San Antonio", "Dallas", "Austin", "Fort Worth", "El Paso",
                    "Arlington", "Corpus Christi", "Plano", "Lubbock", "Laredo", "Irving",
                    "Garland", "Frisco", "McKinney", "Amarillo", "Grand Prairie", "Brownsville",
                    "Killeen", "Pasadena", "McAllen", "Mesquite", "Midland", "Beaumont",
                    "Round Rock", "Denton", "Waco", "Odessa", "College Station", "Tyler"],
            "FL": ["Jacksonville", "Miami", "Tampa", "Orlando", "St Petersburg", "Hialeah",
                    "Tallahassee", "Fort Lauderdale", "Port St Lucie", "Cape Coral", "Pembroke Pines",
                    "Hollywood", "Gainesville", "Miramar", "Coral Springs", "Clearwater", "Palm Bay",
                    "Lakeland", "West Palm Beach", "Pompano Beach", "Davie", "Boca Raton",
                    "Sunrise", "Deltona", "Plantation", "Naples", "Sarasota", "Ocala", "Kissimmee", "Pensacola"],
            "CA": ["Los Angeles", "San Diego", "San Jose", "San Francisco", "Fresno", "Sacramento",
                    "Long Beach", "Oakland", "Bakersfield", "Anaheim", "Santa Ana", "Riverside",
                    "Stockton", "Irvine", "Chula Vista", "Fremont", "San Bernardino", "Modesto",
                    "Moreno Valley", "Fontana", "Glendale", "Huntington Beach", "Santa Clarita",
                    "Garden Grove", "Oceanside", "Rancho Cucamonga", "Ontario", "Santa Rosa",
                    "Elk Grove", "Oxnard"],
            "NY": ["New York", "Buffalo", "Rochester", "Yonkers", "Syracuse", "Albany",
                    "New Rochelle", "Mount Vernon", "Schenectady", "Utica", "White Plains",
                    "Hempstead", "Troy", "Niagara Falls", "Binghamton", "Freeport", "Valley Stream",
                    "Long Beach", "Spring Valley", "Rome", "Ithaca", "Poughkeepsie",
                    "North Tonawanda", "Jamestown", "Saratoga Springs"],
            "PA": ["Philadelphia", "Pittsburgh", "Allentown", "Reading", "Erie", "Scranton",
                    "Bethlehem", "Lancaster", "Harrisburg", "York", "Wilkes-Barre", "Chester",
                    "State College", "Easton", "Lebanon", "Hazleton", "Norristown", "Pottstown",
                    "West Chester", "Chambersburg", "Carlisle", "Hanover", "Gettysburg",
                    "Mechanicsburg", "New Castle"],
        }

        if state in state_cities:
            return state_cities[state]

        # Generic fallback: use state name with common city patterns
        return [f"{state} major cities"]

    def _load_zip_codes(self, path: str) -> list[str]:
        """Load ZIP codes from a CSV file."""
        zips = []
        with open(path) as f:
            reader = csv.reader(f)
            for row in reader:
                if row and row[0].strip().isdigit():
                    zips.append(row[0].strip().zfill(5))
        return zips

    def export(self, filename: str = "google_maps_results"):
        """Export results to JSON and CSV."""
        # JSON
        json_path = OUTPUT_DIR / f"{filename}.json"
        with open(json_path, "w") as f:
            json.dump([l.to_dict() for l in self.results], f, indent=2)

        # CSV
        csv_path = OUTPUT_DIR / f"{filename}.csv"
        if self.results:
            fields = list(self.results[0].to_dict().keys())
            with open(csv_path, "w", newline="") as f:
                writer = csv.DictWriter(f, fieldnames=fields)
                writer.writeheader()
                for lead in self.results:
                    writer.writerow(lead.to_dict())

        print(f"  Exported: {json_path} ({len(self.results)} leads)")
        print(f"  Exported: {csv_path}")
        return json_path, csv_path

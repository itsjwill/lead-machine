"""
Lead Machine - Pipeline Orchestrator

Runs the full discovery → extraction → enrichment waterfall:

1. DISCOVER: Google Maps + Search Engines → raw business list
2. CRAWL: Visit each website → emails, phones, socials
3. EXTRACT: AI reads pages → owner names from unstructured text
4. ENRICH: BBB + Hunter.io + Apollo.io → fill remaining gaps
5. SCORE: Rate each lead HOT / WARM / COLD
6. EXPORT: CSV + JSON + Instantly-ready format
"""
import json
import csv
import time
from datetime import datetime
from pathlib import Path
from typing import Optional
from difflib import SequenceMatcher

from models import Lead, normalize_phone, normalize_domain, normalize_name
from config.settings import OUTPUT_DIR


class Pipeline:
    """
    The full lead generation pipeline.

    Usage:
        pipe = Pipeline(category="title company", states=["OH", "TX"])
        pipe.discover()      # Find businesses
        pipe.crawl()          # Visit websites
        pipe.extract()        # AI extraction
        pipe.enrich()         # BBB + APIs
        pipe.score()          # Rate leads
        pipe.export()         # Save results

        # Or run everything:
        pipe.run()
    """

    def __init__(
        self,
        category: str = "title company",
        states: Optional[list[str]] = None,
        locations: Optional[list[str]] = None,
        zip_file: Optional[str] = None,
        skip_maps: bool = False,
        skip_search: bool = False,
        skip_crawl: bool = False,
        skip_ai: bool = False,
        skip_bbb: bool = False,
        skip_api: bool = False,
        ai_provider: str = "gemini",
    ):
        self.category = category
        self.states = states or []
        self.locations = locations or []
        self.zip_file = zip_file
        self.skip_maps = skip_maps
        self.skip_search = skip_search
        self.skip_crawl = skip_crawl
        self.skip_ai = skip_ai
        self.skip_bbb = skip_bbb
        self.skip_api = skip_api
        self.ai_provider = ai_provider
        self.leads: list[Lead] = []
        self._start_time = None

    def run(self):
        """Run the full pipeline."""
        self._start_time = time.time()
        print(f"\n{'#'*60}")
        print(f"  LEAD MACHINE")
        print(f"  Category: {self.category}")
        print(f"  Coverage: {', '.join(self.states) if self.states else 'Custom locations'}")
        print(f"  Started: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
        print(f"{'#'*60}")

        self.discover()
        self.deduplicate()
        self.crawl()
        self.extract()
        self.enrich()
        self.score()
        self.export()

        elapsed = time.time() - self._start_time
        print(f"\n{'#'*60}")
        print(f"  PIPELINE COMPLETE")
        print(f"  Total leads: {len(self.leads)}")
        print(f"  HOT: {sum(1 for l in self.leads if l.lead_score == 'HOT')}")
        print(f"  WARM: {sum(1 for l in self.leads if l.lead_score == 'WARM')}")
        print(f"  COLD: {sum(1 for l in self.leads if l.lead_score == 'COLD')}")
        print(f"  With DM: {sum(1 for l in self.leads if l.dm_name)}")
        print(f"  With email: {sum(1 for l in self.leads if l.best_email)}")
        print(f"  With phone: {sum(1 for l in self.leads if l.best_phone)}")
        print(f"  Time: {elapsed:.0f}s ({elapsed/60:.1f}m)")
        print(f"{'#'*60}\n")

    # ── Stage 1: Discovery ────────────────────────────────

    def discover(self):
        """Find businesses via Google Maps + search engines."""
        locations = self._build_locations()

        # Google Maps
        if not self.skip_maps:
            from scrapers.google_maps import GoogleMapsScraper
            maps = GoogleMapsScraper()
            if self.zip_file:
                maps.scrape_nationwide(self.category, self.zip_file)
            else:
                maps.scrape_locations(self.category, locations)
            self.leads.extend(maps.results)
            print(f"  → Google Maps: {len(maps.results)} leads")

        # Search Engines
        if not self.skip_search:
            from scrapers.search_engines import SearchEngineScraper
            search = SearchEngineScraper()
            search.search_batch(self.category, locations)
            self.leads.extend(search.results)
            print(f"  → Search Engines: {len(search.results)} leads")

    # ── Stage 2: Deduplicate ──────────────────────────────

    def deduplicate(self):
        """Remove duplicate leads by phone, domain, and name."""
        before = len(self.leads)
        seen_phones = {}
        seen_domains = {}
        seen_names = {}
        unique = []

        for lead in self.leads:
            # Check phone
            phone_key = normalize_phone(lead.phone).replace("(", "").replace(")", "").replace("-", "").replace(" ", "")
            if phone_key and len(phone_key) >= 10:
                if phone_key in seen_phones:
                    seen_phones[phone_key].merge(lead)
                    continue
                seen_phones[phone_key] = lead

            # Check domain
            domain = normalize_domain(lead.website)
            if domain:
                if domain in seen_domains:
                    seen_domains[domain].merge(lead)
                    continue
                seen_domains[domain] = lead

            # Check name (fuzzy)
            name_key = normalize_name(lead.company_name)
            if name_key:
                matched = False
                for existing_name, existing_lead in seen_names.items():
                    if SequenceMatcher(None, name_key, existing_name).ratio() > 0.85:
                        existing_lead.merge(lead)
                        matched = True
                        break
                if matched:
                    continue
                seen_names[name_key] = lead

            unique.append(lead)

        self.leads = unique
        after = len(self.leads)
        print(f"\n  Deduplicated: {before} → {after} ({before - after} removed)")

    # ── Stage 3: Website Crawl ────────────────────────────

    def crawl(self):
        """Visit websites to extract contact info."""
        if self.skip_crawl:
            return
        from scrapers.website_crawler import WebsiteCrawler
        crawler = WebsiteCrawler()
        crawler.enrich_batch(self.leads)

    # ── Stage 4: AI Extraction ────────────────────────────

    def extract(self):
        """Use AI to extract owner info from websites."""
        if self.skip_ai:
            return
        from extractors.ai_extractor import AIContactExtractor
        extractor = AIContactExtractor(provider=self.ai_provider)
        extractor.enrich_batch(self.leads)

    # ── Stage 5: Enrichment ───────────────────────────────

    def enrich(self):
        """Enrich with free tools first, paid APIs only if configured."""
        # Free: BBB owner scraping
        if not self.skip_bbb:
            from enrichers.bbb import BBBEnricher
            bbb = BBBEnricher()
            bbb.enrich_batch(self.leads)

        # Free: Google search + OpenCorporates for owner names
        from enrichers.google_enricher import GoogleEnricher
        google = GoogleEnricher()
        google.enrich_batch(self.leads)

        # Free: Email pattern guessing + SMTP verification
        from enrichers.email_guesser import EmailGuesser
        guesser = EmailGuesser(verify_smtp=True)
        guesser.enrich_batch(self.leads)

        # Paid (optional): Hunter.io + Apollo.io — only if keys are set
        if not self.skip_api:
            from config.settings import HUNTER_API_KEY, APOLLO_API_KEY
            if HUNTER_API_KEY or APOLLO_API_KEY:
                from enrichers.api_enricher import APIEnricher
                api = APIEnricher()
                api.enrich_batch(self.leads)
            else:
                print("\n  Skipping paid APIs (no HUNTER_API_KEY or APOLLO_API_KEY set)")
                print("  All enrichment was done with FREE tools")

    # ── Stage 6: Scoring ──────────────────────────────────

    def score(self):
        """Score all leads."""
        for lead in self.leads:
            lead.score()
        hot = sum(1 for l in self.leads if l.lead_score == "HOT")
        warm = sum(1 for l in self.leads if l.lead_score == "WARM")
        cold = sum(1 for l in self.leads if l.lead_score == "COLD")
        print(f"\n  Scored: {hot} HOT, {warm} WARM, {cold} COLD")

    # ── Stage 7: Export ───────────────────────────────────

    def export(self, prefix: str = ""):
        """Export results in multiple formats."""
        if not prefix:
            cat_slug = self.category.replace(" ", "_")
            state_slug = "_".join(self.states) if self.states else "custom"
            prefix = f"{cat_slug}_{state_slug}"

        timestamp = datetime.now().strftime("%Y%m%d_%H%M")

        # Sort: HOT first, then WARM, then COLD
        score_order = {"HOT": 0, "WARM": 1, "COLD": 2, "": 3}
        self.leads.sort(key=lambda l: score_order.get(l.lead_score, 3))

        # Full JSON
        json_path = OUTPUT_DIR / f"{prefix}_ALL.json"
        with open(json_path, "w") as f:
            json.dump([l.to_dict() for l in self.leads], f, indent=2)

        # Full CSV
        csv_path = OUTPUT_DIR / f"{prefix}_ALL.csv"
        self._export_csv(csv_path, self.leads)

        # Decision makers only (PRECISION list)
        dm_leads = [l for l in self.leads if l.dm_name]
        if dm_leads:
            dm_path = OUTPUT_DIR / f"{prefix}_PRECISION.csv"
            self._export_csv(dm_path, dm_leads)
            print(f"  → Precision list: {dm_path} ({len(dm_leads)} leads with DM)")

        # Instantly-ready format
        instantly_leads = [l for l in self.leads if l.best_email]
        if instantly_leads:
            instantly_path = OUTPUT_DIR / f"{prefix}_INSTANTLY.csv"
            self._export_instantly(instantly_path, instantly_leads)
            print(f"  → Instantly import: {instantly_path} ({len(instantly_leads)} leads)")

        print(f"  → Full export: {csv_path} ({len(self.leads)} total)")
        print(f"  → JSON: {json_path}")

    def _export_csv(self, path: Path, leads: list[Lead]):
        """Export leads to CSV."""
        if not leads:
            return
        fields = [
            "lead_score", "company_name", "dm_name", "dm_title", "dm_email",
            "dm_phone", "phone", "email", "company_email", "website",
            "address", "city", "state", "zip_code", "rating", "review_count",
            "bbb_rating", "facebook", "linkedin", "twitter", "instagram",
            "pain_score", "sources",
        ]
        with open(path, "w", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
            writer.writeheader()
            for lead in leads:
                row = lead.to_dict()
                row["sources"] = ", ".join(row.get("sources", []))
                row["pain_signals"] = ", ".join(row.get("pain_signals", []))
                writer.writerow(row)

    def _export_instantly(self, path: Path, leads: list[Lead]):
        """Export in Instantly.ai import format."""
        with open(path, "w", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=[
                "email", "first_name", "last_name", "company_name",
                "phone", "website", "custom1", "custom2",
            ])
            writer.writeheader()
            for lead in leads:
                name_parts = lead.dm_name.split() if lead.dm_name else ["", ""]
                first = name_parts[0] if name_parts else ""
                last = " ".join(name_parts[1:]) if len(name_parts) > 1 else ""
                writer.writerow({
                    "email": lead.best_email,
                    "first_name": first,
                    "last_name": last,
                    "company_name": lead.company_name,
                    "phone": lead.best_phone,
                    "website": lead.website,
                    "custom1": lead.lead_score,
                    "custom2": lead.dm_title,
                })

    # ── Helpers ───────────────────────────────────────────

    def _build_locations(self) -> list[str]:
        """Build location list from states or custom locations."""
        if self.locations:
            return self.locations

        from config.settings import US_STATES
        locations = []
        for state in self.states:
            state = state.upper()
            # Add state name for broader search
            if state in US_STATES:
                locations.append(f"{US_STATES[state]}")
        return locations

    def load_existing(self, path: str):
        """Load leads from a previous export."""
        p = Path(path)
        if p.suffix == ".json":
            with open(p) as f:
                data = json.load(f)
            self.leads = [Lead.from_dict(d) for d in data]
        elif p.suffix == ".csv":
            with open(p) as f:
                reader = csv.DictReader(f)
                self.leads = [Lead.from_dict(row) for row in reader]
        print(f"  Loaded {len(self.leads)} leads from {path}")

    def save_checkpoint(self, stage: str):
        """Save intermediate results."""
        path = OUTPUT_DIR / f"_checkpoint_{stage}.json"
        with open(path, "w") as f:
            json.dump([l.to_dict() for l in self.leads], f, indent=2)
        print(f"  Checkpoint saved: {path} ({len(self.leads)} leads)")

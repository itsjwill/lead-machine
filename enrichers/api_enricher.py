"""
Lead Machine - API Enrichment Layer

Uses paid/freemium APIs to fill in the gaps:
- Hunter.io: domain → all emails + confidence scores
- Apollo.io: company name → owner name + email + phone (275M contacts)

These are the "last mile" enrichment — used after scraping and AI
extraction to fill remaining holes.
"""
import time
import json
from typing import Optional

import requests

from models import Lead
from config.settings import HUNTER_API_KEY, APOLLO_API_KEY, OUTPUT_DIR


class APIEnricher:
    """
    Enrich leads using Hunter.io and Apollo.io APIs.

    Usage:
        enricher = APIEnricher()
        leads = enricher.enrich_batch(leads)
    """

    def __init__(self):
        self.session = requests.Session()
        self.hunter_available = bool(HUNTER_API_KEY)
        self.apollo_available = bool(APOLLO_API_KEY)

    def enrich_batch(self, leads: list[Lead]) -> list[Lead]:
        """Enrich leads using available APIs."""
        needs_enrichment = [l for l in leads if l.domain and not l.dm_email]
        if not needs_enrichment:
            print("  All leads already enriched.")
            return leads

        available = []
        if self.apollo_available:
            available.append("Apollo.io")
        if self.hunter_available:
            available.append("Hunter.io")

        if not available:
            print("  No API keys configured. Set HUNTER_API_KEY or APOLLO_API_KEY in .env")
            return leads

        print(f"\n{'='*60}")
        print(f"  API Enrichment: {len(needs_enrichment)} leads")
        print(f"  APIs: {', '.join(available)}")
        print(f"{'='*60}\n")

        for i, lead in enumerate(needs_enrichment):
            # Try Apollo first (has names + emails + phones)
            if self.apollo_available and not lead.dm_name:
                result = self._apollo_search(lead)
                if result:
                    self._apply_apollo(lead, result)

            # Then Hunter.io for email discovery
            if self.hunter_available and not lead.dm_email:
                result = self._hunter_domain_search(lead.domain)
                if result:
                    self._apply_hunter(lead, result)

            status = []
            if lead.dm_name:
                status.append(f"DM: {lead.dm_name}")
            if lead.dm_email:
                status.append(f"Email: {lead.dm_email}")
            print(f"  [{i+1}/{len(needs_enrichment)}] {lead.company_name[:35]} → {' | '.join(status) or 'No data'}")
            time.sleep(0.5)

        dm_count = sum(1 for l in needs_enrichment if l.dm_name)
        email_count = sum(1 for l in needs_enrichment if l.dm_email)
        print(f"\n  API found: {dm_count} names, {email_count} emails")
        return leads

    # ── Apollo.io ─────────────────────────────────────────

    def _apollo_search(self, lead: Lead) -> Optional[dict]:
        """Search Apollo.io for decision maker at a company."""
        try:
            # People Search: find owner/CEO by company
            resp = self.session.post(
                "https://api.apollo.io/api/v1/mixed_people/search",
                headers={
                    "Content-Type": "application/json",
                    "Cache-Control": "no-cache",
                    "X-Api-Key": APOLLO_API_KEY,
                },
                json={
                    "q_organization_domains": lead.domain,
                    "person_titles": ["owner", "president", "ceo", "founder", "principal"],
                    "page": 1,
                    "per_page": 3,
                },
                timeout=15,
            )
            if resp.status_code == 200:
                data = resp.json()
                people = data.get("people", [])
                if people:
                    return people[0]  # Best match
        except Exception:
            pass
        return None

    def _apply_apollo(self, lead: Lead, person: dict):
        """Apply Apollo.io person data to a lead."""
        if person.get("name"):
            lead.dm_name = person["name"]
        elif person.get("first_name") and person.get("last_name"):
            lead.dm_name = f"{person['first_name']} {person['last_name']}"

        if person.get("title"):
            lead.dm_title = person["title"]
        if person.get("email"):
            lead.dm_email = person["email"]
        if person.get("phone_numbers"):
            phones = person["phone_numbers"]
            if isinstance(phones, list) and phones:
                phone = phones[0]
                if isinstance(phone, dict):
                    lead.dm_phone = phone.get("sanitized_number", "")
                else:
                    lead.dm_phone = str(phone)
        if person.get("linkedin_url"):
            lead.dm_linkedin = person["linkedin_url"]

        lead.add_source("apollo")

    # ── Hunter.io ─────────────────────────────────────────

    def _hunter_domain_search(self, domain: str) -> Optional[dict]:
        """Search Hunter.io for emails at a domain."""
        try:
            resp = self.session.get(
                "https://api.hunter.io/v2/domain-search",
                params={
                    "domain": domain,
                    "api_key": HUNTER_API_KEY,
                    "limit": 10,
                },
                timeout=15,
            )
            if resp.status_code == 200:
                return resp.json().get("data", {})
        except Exception:
            pass
        return None

    def _apply_hunter(self, lead: Lead, data: dict):
        """Apply Hunter.io data to a lead."""
        emails = data.get("emails", [])
        if not emails:
            return

        # Sort by confidence, prefer personal over generic
        from config.settings import GENERIC_EMAILS
        personal = [e for e in emails if e.get("first_name") and e["value"].split("@")[0].lower() not in GENERIC_EMAILS]
        generic = [e for e in emails if e not in personal]

        # Best personal email (likely the decision maker)
        if personal:
            best = sorted(personal, key=lambda e: e.get("confidence", 0), reverse=True)[0]
            if not lead.dm_email:
                lead.dm_email = best["value"]
            if not lead.dm_name and best.get("first_name"):
                name_parts = [best.get("first_name", ""), best.get("last_name", "")]
                lead.dm_name = " ".join(p for p in name_parts if p)
            if best.get("position") and not lead.dm_title:
                lead.dm_title = best["position"]
            if best.get("linkedin") and not lead.dm_linkedin:
                lead.dm_linkedin = best["linkedin"]

        # Company email
        if generic and not lead.company_email:
            lead.company_email = generic[0]["value"]

        lead.add_source("hunter")

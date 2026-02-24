"""
Lead Machine - Data Models

Single source of truth for lead data structures.
"""
from dataclasses import dataclass, field, asdict
from typing import Optional
import json
import re


@dataclass
class Lead:
    """A business lead with all discoverable contact info."""
    # Identity
    company_name: str = ""
    website: str = ""
    domain: str = ""
    place_id: str = ""           # Google Maps unique ID

    # Location
    address: str = ""
    city: str = ""
    state: str = ""
    zip_code: str = ""
    country: str = "US"
    latitude: float = 0.0
    longitude: float = 0.0

    # Contact
    phone: str = ""
    email: str = ""              # Best email (DM > company)
    company_email: str = ""      # Generic company email

    # Decision Maker
    dm_name: str = ""
    dm_title: str = ""
    dm_email: str = ""
    dm_phone: str = ""
    dm_linkedin: str = ""

    # Social
    facebook: str = ""
    linkedin: str = ""
    twitter: str = ""
    instagram: str = ""

    # Ratings
    rating: float = 0.0
    review_count: int = 0
    bbb_rating: str = ""
    bbb_url: str = ""

    # Scoring
    pain_score: int = 0
    lead_score: str = ""         # HOT / WARM / COLD
    pain_signals: list = field(default_factory=list)

    # Metadata
    sources: list = field(default_factory=list)
    scraped_at: str = ""
    enriched: bool = False

    def to_dict(self) -> dict:
        return asdict(self)

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), indent=2)

    @classmethod
    def from_dict(cls, data: dict) -> "Lead":
        valid_fields = {f.name for f in cls.__dataclass_fields__.values()}
        filtered = {k: v for k, v in data.items() if k in valid_fields}
        return cls(**filtered)

    @property
    def best_email(self) -> str:
        """Return the best available email (DM > company)."""
        return self.dm_email or self.email or self.company_email

    @property
    def best_phone(self) -> str:
        """Return the best available phone (DM > company)."""
        return self.dm_phone or self.phone

    @property
    def has_decision_maker(self) -> bool:
        return bool(self.dm_name)

    def merge(self, other: "Lead"):
        """Merge another lead's data into this one (non-empty fields win)."""
        for f in self.__dataclass_fields__:
            if f in ("sources", "pain_signals"):
                # Merge lists
                existing = getattr(self, f)
                new_items = getattr(other, f)
                for item in new_items:
                    if item not in existing:
                        existing.append(item)
            else:
                current = getattr(self, f)
                incoming = getattr(other, f)
                # Keep incoming if current is empty/zero/falsy
                if not current and incoming:
                    setattr(self, f, incoming)

    def add_source(self, source: str):
        if source not in self.sources:
            self.sources.append(source)

    def score(self):
        """Calculate lead score based on data completeness + pain signals."""
        points = 0
        if self.dm_name:
            points += 25
        if self.dm_email or self.email:
            points += 20
        if self.phone:
            points += 10
        if self.website:
            points += 5
        if self.pain_score > 0:
            points += 30 + (self.pain_score * 5)
        if self.rating and self.rating < 3.5:
            points += 15

        if points >= 50:
            self.lead_score = "HOT"
        elif points >= 25:
            self.lead_score = "WARM"
        else:
            self.lead_score = "COLD"


def normalize_phone(phone: str) -> str:
    """Extract clean 10-digit US phone number."""
    if not phone:
        return ""
    digits = re.sub(r"\D", "", phone)
    if len(digits) == 11 and digits.startswith("1"):
        digits = digits[1:]
    if len(digits) == 10:
        return f"({digits[:3]}) {digits[3:6]}-{digits[6:]}"
    return phone.strip()


def normalize_domain(url: str) -> str:
    """Extract clean domain from URL."""
    if not url:
        return ""
    url = url.lower().strip()
    url = re.sub(r"^https?://", "", url)
    url = re.sub(r"^www\.", "", url)
    url = url.split("/")[0].split("?")[0]
    return url


def normalize_name(name: str) -> str:
    """Normalize company name for matching."""
    if not name:
        return ""
    name = name.lower().strip()
    # Remove common suffixes
    for suffix in [" llc", " inc", " corp", " ltd", " co", " llp", " pllc", " pc", " pa"]:
        name = name.replace(suffix, "")
    # Remove punctuation
    name = re.sub(r"[^\w\s]", "", name)
    return " ".join(name.split())

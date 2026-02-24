"""
Lead Machine - Central Configuration

All settings in one place. Override with environment variables or CLI flags.
"""
import os
from pathlib import Path
from dotenv import load_dotenv

# Load .env from project root
PROJECT_ROOT = Path(__file__).parent.parent
load_dotenv(PROJECT_ROOT / ".env")

# ── API Keys ──────────────────────────────────────────────
GOOGLE_API_KEY = os.getenv("GOOGLE_API_KEY", "")          # Google AI Studio (for Gemini extraction)
HUNTER_API_KEY = os.getenv("HUNTER_API_KEY", "")           # Hunter.io email finder
APOLLO_API_KEY = os.getenv("APOLLO_API_KEY", "")           # Apollo.io contact enrichment
PROXYCURL_API_KEY = os.getenv("PROXYCURL_API_KEY", "")     # LinkedIn via Proxycurl
FIRECRAWL_API_KEY = os.getenv("FIRECRAWL_API_KEY", "")     # Firecrawl /extract

# ── Scraping Settings ─────────────────────────────────────
SCRAPE_DELAY = float(os.getenv("SCRAPE_DELAY", "1.5"))     # Seconds between requests
SCRAPE_TIMEOUT = int(os.getenv("SCRAPE_TIMEOUT", "15"))     # Request timeout
MAX_RETRIES = int(os.getenv("MAX_RETRIES", "3"))
MAX_CONCURRENT = int(os.getenv("MAX_CONCURRENT", "5"))      # Parallel workers
USER_AGENT = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"

# ── Proxy Settings ────────────────────────────────────────
PROXY_URL = os.getenv("PROXY_URL", "")                     # e.g. http://user:pass@proxy:port
PROXY_ROTATE = os.getenv("PROXY_ROTATE", "false").lower() == "true"

# ── Output ────────────────────────────────────────────────
OUTPUT_DIR = PROJECT_ROOT / "output"
OUTPUT_DIR.mkdir(exist_ok=True)

# ── Discovery Defaults ────────────────────────────────────
DEFAULT_SEARCH_ENGINES = ["google", "bing", "duckduckgo"]
GOOGLE_MAPS_RESULTS_PER_QUERY = 120                        # Google Maps cap

# ── Enrichment Settings ───────────────────────────────────
CONTACT_PAGES = ["/about", "/about-us", "/team", "/our-team", "/contact", "/contact-us", "/staff", "/leadership", "/management"]
GENERIC_EMAILS = {"info", "contact", "admin", "office", "hello", "support", "sales", "help", "service", "general", "mail", "enquiries", "inquiries", "reception"}

# ── Decision Maker Titles ─────────────────────────────────
DM_TITLES = [
    "owner", "president", "ceo", "chief executive", "founder", "co-founder",
    "principal", "managing partner", "managing director", "director",
    "general manager", "branch manager", "vice president", "vp",
    "partner", "co-owner", "chairman", "proprietor",
]

# ── Junk Name Filters ────────────────────────────────────
JUNK_WORDS = {
    "title", "agency", "company", "services", "insurance", "escrow",
    "settlement", "closing", "click", "learn", "more", "view", "read",
    "home", "menu", "navigation", "search", "login", "sign", "register",
    "cookie", "privacy", "policy", "terms", "conditions", "copyright",
    "submit", "subscribe", "download", "upload", "share", "follow",
    "facebook", "twitter", "linkedin", "instagram", "youtube",
    "residential", "commercial", "refinance", "purchase", "property",
}

# ── Pain Keywords (for review scanning) ──────────────────
PAIN_KEYWORDS = [
    "voicemail", "couldn't get through", "didn't answer", "unreachable",
    "left message", "never called back", "hard to reach", "always busy",
    "on hold", "won't return calls", "no response", "terrible communication",
    "never answers", "impossible to reach", "waited hours", "no callback",
    "phone just rings", "can't get ahold", "unresponsive", "ghosted",
]

# ── US States for geo-grid ────────────────────────────────
US_STATES = {
    "AL": "Alabama", "AK": "Alaska", "AZ": "Arizona", "AR": "Arkansas",
    "CA": "California", "CO": "Colorado", "CT": "Connecticut", "DE": "Delaware",
    "FL": "Florida", "GA": "Georgia", "HI": "Hawaii", "ID": "Idaho",
    "IL": "Illinois", "IN": "Indiana", "IA": "Iowa", "KS": "Kansas",
    "KY": "Kentucky", "LA": "Louisiana", "ME": "Maine", "MD": "Maryland",
    "MA": "Massachusetts", "MI": "Michigan", "MN": "Minnesota", "MS": "Mississippi",
    "MO": "Missouri", "MT": "Montana", "NE": "Nebraska", "NV": "Nevada",
    "NH": "New Hampshire", "NJ": "New Jersey", "NM": "New Mexico", "NY": "New York",
    "NC": "North Carolina", "ND": "North Dakota", "OH": "Ohio", "OK": "Oklahoma",
    "OR": "Oregon", "PA": "Pennsylvania", "RI": "Rhode Island", "SC": "South Carolina",
    "SD": "South Dakota", "TN": "Tennessee", "TX": "Texas", "UT": "Utah",
    "VT": "Vermont", "VA": "Virginia", "WA": "Washington", "WV": "West Virginia",
    "WI": "Wisconsin", "WY": "Wyoming", "DC": "District of Columbia",
}

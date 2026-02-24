"""
Lead Machine - Free Email Discovery

Replaces Hunter.io ($34/mo) with:
1. Pattern guessing: Given "John Smith" + "acmetitle.com", try
   john@, jsmith@, john.smith@, j.smith@, smith@, etc.
2. SMTP verification: Check which patterns actually exist (no email sent)
3. MX record validation: Verify the domain accepts email at all

100% free. No API keys. No rate limits.
"""
import re
import dns.resolver
import smtplib
import socket
import time
from typing import Optional
from concurrent.futures import ThreadPoolExecutor, as_completed

from models import Lead
from config.settings import GENERIC_EMAILS


# Common email patterns for businesses (ordered by likelihood)
EMAIL_PATTERNS = [
    "{first}@{domain}",                    # john@acme.com (most common for small biz)
    "{first}{last}@{domain}",              # johnsmith@acme.com
    "{first}.{last}@{domain}",             # john.smith@acme.com
    "{f}{last}@{domain}",                  # jsmith@acme.com
    "{first}_{last}@{domain}",             # john_smith@acme.com
    "{f}.{last}@{domain}",                 # j.smith@acme.com
    "{last}@{domain}",                     # smith@acme.com
    "{first}{l}@{domain}",                 # johns@acme.com
    "{last}{f}@{domain}",                  # smithj@acme.com
    "{last}.{first}@{domain}",             # smith.john@acme.com
]


class EmailGuesser:
    """
    Free email discovery via pattern guessing + SMTP verification.

    Usage:
        guesser = EmailGuesser()
        leads = guesser.enrich_batch(leads)
    """

    def __init__(self, verify_smtp: bool = True, timeout: int = 10):
        self.verify_smtp = verify_smtp
        self.timeout = timeout
        self._mx_cache: dict[str, str] = {}

    def enrich_batch(self, leads: list[Lead]) -> list[Lead]:
        """Find emails for leads that have a decision maker name but no email."""
        candidates = [l for l in leads if l.dm_name and not l.dm_email and l.domain]
        if not candidates:
            print("  No leads need email guessing.")
            return leads

        print(f"\n{'='*60}")
        print(f"  Email Guesser (FREE): {len(candidates)} leads")
        print(f"  SMTP Verify: {'ON' if self.verify_smtp else 'OFF'}")
        print(f"{'='*60}\n")

        found = 0
        for i, lead in enumerate(candidates):
            email = self._guess_email(lead)
            if email:
                lead.dm_email = email
                if not lead.email:
                    lead.email = email
                lead.add_source("email_guesser")
                found += 1
                print(f"  [{i+1}/{len(candidates)}] {lead.dm_name} → {email}")
            else:
                # Fallback: at least set a best-guess without verification
                guess = self._best_guess(lead)
                if guess:
                    lead.dm_email = guess
                    lead.add_source("email_guess_unverified")
                    found += 1
                    print(f"  [{i+1}/{len(candidates)}] {lead.dm_name} → {guess} (unverified)")
                else:
                    print(f"  [{i+1}/{len(candidates)}] {lead.dm_name} @ {lead.domain} → No email found")

        print(f"\n  Emails found: {found}/{len(candidates)}")
        return leads

    def _guess_email(self, lead: Lead) -> Optional[str]:
        """Generate email patterns and verify via SMTP."""
        patterns = self._generate_patterns(lead.dm_name, lead.domain)
        if not patterns:
            return None

        # First check if domain has MX records
        mx_host = self._get_mx(lead.domain)
        if not mx_host:
            return None

        if not self.verify_smtp:
            return patterns[0]  # Return best guess without verification

        # Try each pattern via SMTP
        for email in patterns:
            if self._verify_smtp(email, mx_host):
                return email
            time.sleep(0.3)  # Don't hammer the server

        return None

    def _best_guess(self, lead: Lead) -> Optional[str]:
        """Return the most likely email pattern without verification."""
        patterns = self._generate_patterns(lead.dm_name, lead.domain)
        return patterns[0] if patterns else None

    def _generate_patterns(self, name: str, domain: str) -> list[str]:
        """Generate email pattern guesses from a name + domain."""
        if not name or not domain:
            return []

        # Clean the name
        # Remove honorifics
        name = re.sub(r"^(Mr\.?|Ms\.?|Mrs\.?|Dr\.?)\s+", "", name.strip())
        parts = name.split()
        if len(parts) < 2:
            return []

        first = parts[0].lower()
        last = parts[-1].lower()
        f = first[0]
        l = last[0]

        # Clean domain
        domain = domain.lower().strip()

        patterns = []
        for template in EMAIL_PATTERNS:
            email = template.format(first=first, last=last, f=f, l=l, domain=domain)
            patterns.append(email)

        return patterns

    def _get_mx(self, domain: str) -> Optional[str]:
        """Get the mail exchange server for a domain."""
        if domain in self._mx_cache:
            return self._mx_cache[domain]

        try:
            mx_records = dns.resolver.resolve(domain, "MX")
            if mx_records:
                mx_host = str(mx_records[0].exchange).rstrip(".")
                self._mx_cache[domain] = mx_host
                return mx_host
        except (dns.resolver.NoAnswer, dns.resolver.NXDOMAIN,
                dns.resolver.NoNameservers, dns.exception.Timeout):
            pass

        self._mx_cache[domain] = None
        return None

    def _verify_smtp(self, email: str, mx_host: str) -> bool:
        """
        Verify an email exists via SMTP handshake.

        Connects to the mail server, issues RCPT TO, and checks
        if the server accepts the recipient. Does NOT send any email.
        """
        try:
            smtp = smtplib.SMTP(timeout=self.timeout)
            smtp.connect(mx_host, 25)
            smtp.helo("leadmachine.local")
            smtp.mail("verify@leadmachine.local")
            code, _ = smtp.rcpt(email)
            smtp.quit()

            # 250 = email exists, 550 = doesn't exist
            # Some servers return 250 for everything (catch-all)
            return code == 250

        except (smtplib.SMTPException, socket.timeout, socket.error,
                ConnectionRefusedError, OSError):
            return False


class EmailVerifier:
    """
    Verify existing emails are real (MX + SMTP check).

    Usage:
        verifier = EmailVerifier()
        is_valid = verifier.verify("john@acme.com")
    """

    def __init__(self, timeout: int = 10):
        self.timeout = timeout
        self._mx_cache: dict[str, str] = {}

    def verify(self, email: str) -> dict:
        """
        Verify an email address.

        Returns:
            {"email": str, "valid_format": bool, "has_mx": bool, "smtp_exists": bool}
        """
        result = {
            "email": email,
            "valid_format": False,
            "has_mx": False,
            "smtp_exists": False,
        }

        # Format check
        if not re.match(r"^[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}$", email):
            return result
        result["valid_format"] = True

        # MX check
        domain = email.split("@")[1]
        mx_host = self._get_mx(domain)
        if not mx_host:
            return result
        result["has_mx"] = True

        # SMTP check
        try:
            smtp = smtplib.SMTP(timeout=self.timeout)
            smtp.connect(mx_host, 25)
            smtp.helo("leadmachine.local")
            smtp.mail("verify@leadmachine.local")
            code, _ = smtp.rcpt(email)
            smtp.quit()
            result["smtp_exists"] = (code == 250)
        except Exception:
            pass

        return result

    def verify_batch(self, emails: list[str]) -> list[dict]:
        """Verify a batch of emails."""
        results = []
        for email in emails:
            results.append(self.verify(email))
            time.sleep(0.3)
        return results

    def _get_mx(self, domain: str) -> Optional[str]:
        if domain in self._mx_cache:
            return self._mx_cache[domain]
        try:
            mx_records = dns.resolver.resolve(domain, "MX")
            if mx_records:
                mx_host = str(mx_records[0].exchange).rstrip(".")
                self._mx_cache[domain] = mx_host
                return mx_host
        except Exception:
            pass
        self._mx_cache[domain] = None
        return None

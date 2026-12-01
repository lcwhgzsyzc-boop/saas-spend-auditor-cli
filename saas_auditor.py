#!/usr/bin/env python3
"""Find recurring SaaS charges, price creep, and duplicate subscriptions in a bank CSV.

The free edition is deliberately dependency-free: Python 3.10+ standard library
only, no network calls, and no upload of financial data. It reads a credit-card
or bank-export CSV, matches merchant descriptors against a built-in library of
common SaaS vendors, and writes an annual-waste report as CSV + JSON.

Usage:
    python saas_auditor.py statement.csv --out-dir audit
    python saas_auditor.py --demo
    python saas_auditor.py --list-vendors
"""

from __future__ import annotations

import argparse
import csv
import json
import re
import statistics
import sys
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from pathlib import Path
from typing import Iterable, Sequence

VERSION = "1.0.0"
MONEY = Decimal("0.01")
MONTH_FACTOR = {"monthly": Decimal(12), "quarterly": Decimal(4), "annual": Decimal(1)}
CYCLE_MONTHS = {"monthly": 1, "quarterly": 3, "annual": 12}

# Pattern, canonical vendor, category. Ordered from specific to broad.
FINGERPRINTS: tuple[tuple[str, str, str], ...] = (
    (r"\bamazon\s+web\s+services\b|\baws\b", "Amazon Web Services", "Cloud infrastructure"),
    (r"\bvercel\b", "Vercel", "Cloud infrastructure"),
    (r"\bopenai\b|\bchatgpt\b", "OpenAI", "AI tools"),
    (r"\banthropic\b|\bclaude\.ai\b|\bclaude\s+ai\b", "Anthropic", "AI tools"),
    (r"\bgithub\b", "GitHub", "Developer tools"),
    (r"\bgitlab\b", "GitLab", "Developer tools"),
    (r"\bnotion\b", "Notion", "Productivity"),
    (r"\bfigma\b", "Figma", "Design"),
    (r"\bslack\b", "Slack", "Communication"),
    (r"\badobe\b", "Adobe", "Design"),
    (r"\bdigitalocean\b|\bdigital\s+ocean\b", "DigitalOcean", "Cloud infrastructure"),
    (r"\bzoom\b", "Zoom", "Communication"),
    (r"\bhubspot\b", "HubSpot", "CRM & sales"),
    (r"\bstripe\b", "Stripe", "Payments"),
    (r"\bgoogle\s+workspace\b|\bgsuite\b", "Google Workspace", "Productivity"),
    (r"\bgoogle\s+one\b", "Google One", "Storage"),
    (r"\bmicrosoft\s+365\b|\boffice\s+365\b|\bmicrosoft\b", "Microsoft 365", "Productivity"),
    (r"\batlassian\b|\bjira\b|\bconfluence\b", "Atlassian", "Developer tools"),
    (r"\blinear\b", "Linear", "Project management"),
    (r"\basana\b", "Asana", "Project management"),
    (r"\btrello\b", "Trello", "Project management"),
    (r"\bairtable\b", "Airtable", "Databases"),
    (r"\bdropbox\b", "Dropbox", "Storage"),
    (r"\bbox\.com\b|\bbox\s+storage\b", "Box", "Storage"),
    (r"\b1password\b", "1Password", "Security"),
    (r"\blastpass\b", "LastPass", "Security"),
    (r"\bdashlane\b", "Dashlane", "Security"),
    (r"\bbitwarden\b", "Bitwarden", "Security"),
    (r"\bcloudflare\b", "Cloudflare", "Cloud infrastructure"),
    (r"\bnamecheap\b", "Namecheap", "Domains"),
    (r"\bgo\s?daddy\b", "GoDaddy", "Domains"),
    (r"\blinode\b|\bakamai\b", "Akamai Linode", "Cloud infrastructure"),
    (r"\bhetzner\b", "Hetzner", "Cloud infrastructure"),
    (r"\bmongodb\b|\batlas\b", "MongoDB Atlas", "Databases"),
    (r"\bsupabase\b", "Supabase", "Databases"),
    (r"\bfirebase\b", "Firebase", "Databases"),
    (r"\btwilio\b", "Twilio", "Communication APIs"),
    (r"\bsendgrid\b", "SendGrid", "Email"),
    (r"\bmailgun\b", "Mailgun", "Email"),
    (r"\bpostmark\b", "Postmark", "Email"),
    (r"\bresend\b", "Resend", "Email"),
    (r"\bauth0\b", "Auth0", "Identity"),
    (r"\bokta\b", "Okta", "Identity"),
    (r"\bdatadog\b", "Datadog", "Monitoring"),
    (r"\bnew\s+relic\b", "New Relic", "Monitoring"),
    (r"\bsentry\b", "Sentry", "Monitoring"),
    (r"\bpagerduty\b", "PagerDuty", "Monitoring"),
    (r"\bgrafana\b", "Grafana", "Monitoring"),
    (r"\bcircleci\b", "CircleCI", "CI/CD"),
    (r"\btravis\s+ci\b", "Travis CI", "CI/CD"),
    (r"\bnetlify\b", "Netlify", "Cloud infrastructure"),
    (r"\brender\.com\b|\brender\s+hosting\b", "Render", "Cloud infrastructure"),
    (r"\brailway\b", "Railway", "Cloud infrastructure"),
    (r"\bfly\.io\b", "Fly.io", "Cloud infrastructure"),
    (r"\bheroku\b", "Heroku", "Cloud infrastructure"),
    (r"\bplanetscale\b", "PlanetScale", "Databases"),
    (r"\bneon\b", "Neon", "Databases"),
    (r"\bredis\b", "Redis", "Databases"),
    (r"\bnpm\b", "npm", "Developer tools"),
    (r"\bjetbrains\b", "JetBrains", "Developer tools"),
    (r"\bdocker\b", "Docker", "Developer tools"),
    (r"\bpostman\b", "Postman", "Developer tools"),
    (r"\bloom\b", "Loom", "Video"),
    (r"\bcalendly\b", "Calendly", "Scheduling"),
    (r"\bcal\.com\b", "Cal.com", "Scheduling"),
    (r"\btypeform\b", "Typeform", "Forms"),
    (r"\bsurveymonkey\b", "SurveyMonkey", "Forms"),
    (r"\bmailchimp\b", "Mailchimp", "Email marketing"),
    (r"\bconvertkit\b", "Kit", "Email marketing"),
    (r"\bbeehiiv\b", "beehiiv", "Email marketing"),
    (r"\bsubstack\b", "Substack", "Publishing"),
    (r"\bbuffer\b", "Buffer", "Social media"),
    (r"\bhootsuite\b", "Hootsuite", "Social media"),
    (r"\bcanva\b", "Canva", "Design"),
    (r"\benvato\b", "Envato", "Design assets"),
    (r"\bshutterstock\b", "Shutterstock", "Design assets"),
    (r"\bgrammarly\b", "Grammarly", "Writing"),
    (r"\bjasper\b", "Jasper", "AI tools"),
    (r"\bmidjourney\b", "Midjourney", "AI tools"),
    (r"\belevenlabs\b", "ElevenLabs", "AI tools"),
    (r"\bdescript\b", "Descript", "Video"),
    (r"\briverside\b", "Riverside", "Video"),
    (r"\bzapier\b", "Zapier", "Automation"),
    (r"\bmake\.com\b|\bintegromat\b", "Make", "Automation"),
    (r"\bifttt\b", "IFTTT", "Automation"),
    (r"\bwebflow\b", "Webflow", "Website builder"),
    (r"\bframer\b", "Framer", "Website builder"),
    (r"\bsquarespace\b", "Squarespace", "Website builder"),
    (r"\bwix\b", "Wix", "Website builder"),
    (r"\bshopify\b", "Shopify", "E-commerce"),
    (r"\bbigcommerce\b", "BigCommerce", "E-commerce"),
    (r"\bquickbooks\b", "QuickBooks", "Accounting"),
    (r"\bxero\b", "Xero", "Accounting"),
    (r"\bfreshbooks\b", "FreshBooks", "Accounting"),
    (r"\bgusto\b", "Gusto", "Payroll"),
    (r"\brippling\b", "Rippling", "HR & payroll"),
    (r"\bdeel\b", "Deel", "HR & payroll"),
    (r"\bmercury\b", "Mercury", "Banking"),
    (r"\bbrex\b", "Brex", "Banking"),
    (r"\bdocusign\b", "DocuSign", "Documents"),
    (r"\bpandadoc\b", "PandaDoc", "Documents"),
    (r"\bmiro\b", "Miro", "Whiteboard"),
    (r"\blucidchart\b", "Lucidchart", "Whiteboard"),
    (r"\bmonday\.com\b", "Monday.com", "Project management"),
    (r"\bclickup\b", "ClickUp", "Project management"),
    (r"\bsmartsheet\b", "Smartsheet", "Project management"),
    (r"\bharvest\b", "Harvest", "Time tracking"),
    (r"\btoggl\b", "Toggl", "Time tracking"),
    (r"\bclockify\b", "Clockify", "Time tracking"),
    (r"\bsuperhuman\b", "Superhuman", "Email"),
    (r"\bintercom\b", "Intercom", "Support"),
    (r"\bzendesk\b", "Zendesk", "Support"),
    (r"\bfreshdesk\b", "Freshdesk", "Support"),
    (r"\bhelp\s+scout\b", "Help Scout", "Support"),
    (r"\bapollo\b", "Apollo.io", "CRM & sales"),
    (r"\bhunter\.io\b", "Hunter.io", "CRM & sales"),
    (r"\bclearbit\b", "Clearbit", "CRM & sales"),
    (r"\bzoominfo\b", "ZoomInfo", "CRM & sales"),
    (r"\blinkedin\b", "LinkedIn", "Hiring & sales"),
    (r"\bdoodle\b", "Doodle", "Scheduling"),
    (r"\bevernote\b", "Evernote", "Productivity"),
    (r"\botter\.ai\b", "Otter.ai", "AI tools"),
    (r"\bperplexity\b", "Perplexity", "AI tools"),
    (r"\bcursor\b", "Cursor", "AI tools"),
    (r"\bwindsurf\b", "Windsurf", "AI tools"),
    (r"\breplit\b", "Replit", "Developer tools"),
    (r"\bcodemagic\b", "Codemagic", "CI/CD"),
    (r"\bbitrise\b", "Bitrise", "CI/CD"),
    (r"\bhotjar\b", "Hotjar", "Analytics"),
    (r"\bmixpanel\b", "Mixpanel", "Analytics"),
    (r"\bamplitude\b", "Amplitude", "Analytics"),
    (r"\bplausible\b", "Plausible", "Analytics"),
    (r"\bfathom\b", "Fathom Analytics", "Analytics"),
)

HEADER_ALIASES = {
    "date": (
        "date", "transaction date", "posted date", "posting date", "trans date",
        "transaction created", "value date", "booking date", "created at",
    ),
    "description": (
        "description", "merchant", "merchant name", "payee", "name", "details",
        "memo", "narrative", "transaction description", "reference", "transaction",
    ),
    "amount": ("amount", "transaction amount", "amount usd", "amount (usd)", "value"),
    "debit": ("debit", "debit amount", "withdrawal", "withdrawals", "charges", "money out"),
    "credit": ("credit", "credit amount", "deposit", "deposits", "money in"),
    "currency": ("currency", "ccy", "curr", "currency code"),
}

STOP_WORDS = {
    "payment", "purchase", "debit", "card", "visa", "mastercard", "amex", "pos",
    "recurring", "subscription", "autopay", "auto", "pay", "online", "www", "com",
    "inc", "llc", "ltd", "co", "corp", "usa", "us", "the", "and", "for", "of",
    "monthly", "annual", "yearly", "year", "plan", "charged", "charge", "billing",
    "invoice", "order", "ref", "id", "store", "shop", "services", "service",
}

CYCLE_LABEL = {"monthly": "Monthly", "quarterly": "Quarterly", "annual": "Annual"}


@dataclass
class Transaction:
    txn_date: date
    description: str
    amount: Decimal
    currency: str
    source: str
    vendor: str = ""
    category: str = "Uncategorized"
    plan: str = ""
    stream_key: str = ""


@dataclass
class Stream:
    vendor: str
    plan: str
    category: str
    currency: str
    cycle: str
    charges: list[Transaction] = field(default_factory=list)

    @property
    def first_date(self) -> date:
        return min(c.txn_date for c in self.charges)

    @property
    def last_date(self) -> date:
        return max(c.txn_date for c in self.charges)

    @property
    def latest_amount(self) -> Decimal:
        last = max(self.charges, key=lambda c: c.txn_date)
        return last.amount

    @property
    def first_amount(self) -> Decimal:
        first = min(self.charges, key=lambda c: c.txn_date)
        return first.amount

    @property
    def annual_cost(self) -> Decimal:
        return (self.latest_amount * MONTH_FACTOR[self.cycle]).quantize(MONEY)

    def active(self, as_of: date) -> bool:
        window = {"monthly": 45, "quarterly": 120, "annual": 400}[self.cycle]
        return (as_of - self.last_date).days <= window


def money(value: Decimal | None) -> str:
    return f"{value or Decimal('0.00'):.2f}"


def parse_money(raw: str) -> Decimal | None:
    text = (raw or "").strip()
    if not text:
        return None
    negative = text.startswith("(") and text.endswith(")")
    text = text.strip("()").strip()
    if text.upper().endswith(" DR"):
        negative = True
        text = text[:-3]
    text = re.sub(r"(?i)\b(?:usd|eur|gbp|cad|aud|jpy)\b", "", text)
    text = re.sub(r"[^0-9,.\-+]", "", text).strip()
    if not re.search(r"\d", text):
        return None
    if text.count(",") and text.count("."):
        if text.rfind(",") > text.rfind("."):
            text = text.replace(".", "").replace(",", ".")
        else:
            text = text.replace(",", "")
    elif text.count(",") == 1:
        left, right = text.split(",")
        text = f"{left}.{right}" if len(right) == 2 else text.replace(",", "")
    elif text.count(",") > 1:
        text = text.replace(",", "")
    try:
        value = Decimal(text)
    except InvalidOperation:
        return None
    if negative and value > 0:
        value = -value
    return value.quantize(MONEY, rounding=ROUND_HALF_UP)


def parse_date(raw: str) -> date | None:
    text = (raw or "").strip().replace(" ", " ")
    text = re.sub(r"\s+", " ", text)
    text = re.sub(r"\s+(?:\d{1,2}:\d{2}(?::\d{2})?.*)$", "", text)
    formats = (
        "%Y-%m-%d", "%Y/%m/%d", "%d/%m/%Y", "%m/%d/%Y", "%d-%m-%Y",
        "%m-%d-%Y", "%d.%m.%Y", "%b %d, %Y", "%B %d, %Y", "%d %b %Y",
        "%d %B %Y", "%Y%m%d", "%d/%m/%y", "%m/%d/%y",
    )
    for fmt in formats:
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    match = re.match(r"^(\d{1,2})[/.-](\d{1,2})[/.-](\d{4})$", text)
    if match:
        first, second, year = map(int, match.groups())
        if first > 12 >= second:
            try:
                return date(year, second, first)
            except ValueError:
                return None
    return None


def normalize_header(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (value or "").lstrip("﻿").lower()).strip()


def resolve_columns(fieldnames: Sequence[str]) -> dict[str, str]:
    normalized = {normalize_header(name): name for name in fieldnames}
    resolved: dict[str, str] = {}
    for canonical, aliases in HEADER_ALIASES.items():
        for alias in aliases:
            if alias in normalized:
                resolved[canonical] = normalized[alias]
                break
    return resolved


def read_text(path: Path) -> str:
    for encoding in ("utf-8-sig", "utf-8", "cp1252", "latin-1"):
        try:
            return path.read_text(encoding=encoding)
        except UnicodeDecodeError:
            continue
    return path.read_text(encoding="utf-8", errors="replace")


def read_transactions(path: Path) -> tuple[list[Transaction], dict[str, int]]:
    text = read_text(path)
    sample = text[:8192]
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters=",;\t|")
    except csv.Error:
        dialect = csv.excel
    rows = list(csv.DictReader(text.splitlines(), dialect=dialect))
    if not rows:
        raise ValueError(f"{path.name}: CSV has no data rows")
    columns = resolve_columns(rows[0].keys())
    missing = [name for name in ("date", "description") if name not in columns]
    if "amount" not in columns and "debit" not in columns and "credit" not in columns:
        missing.append("amount/debit/credit")
    if missing:
        raise ValueError(f"{path.name}: missing column(s): {', '.join(missing)}")

    transactions: list[Transaction] = []
    stats = {"rows": len(rows), "skipped": 0}
    for row in rows:
        try:
            raw_date = row.get(columns["date"], "")
            txn_date = parse_date(raw_date)
            description = " ".join((row.get(columns["description"], "") or "").split())
            if txn_date is None or not description:
                stats["skipped"] += 1
                continue

            amount_raw = row.get(columns.get("amount", ""), "")
            amount = parse_money(amount_raw) if columns.get("amount") else None
            if amount is None:
                debit = parse_money(row.get(columns.get("debit", ""), ""))
                credit = parse_money(row.get(columns.get("credit", ""), ""))
                if debit not in (None, Decimal("0.00")):
                    amount = abs(debit)
                elif credit not in (None, Decimal("0.00")):
                    # A credit-only line is an inflow, not subscription spend.
                    continue
            if amount is None or amount == 0:
                stats["skipped"] += 1
                continue
            if re.search(r"\b(?:refund|reversal|chargeback|returned)\b", description, re.IGNORECASE):
                stats["skipped"] += 1
                continue
            # Card exports disagree on sign conventions. We only audit outgoing
            # spend, so normalise every retained charge to a positive amount.
            amount = abs(amount)

            currency = "USD"
            if columns.get("currency"):
                raw_currency = (row.get(columns["currency"], "") or "").strip().upper()
                if re.fullmatch(r"[A-Z]{3}", raw_currency):
                    currency = raw_currency
            transactions.append(
                Transaction(
                    txn_date=txn_date,
                    description=description,
                    amount=amount,
                    currency=currency,
                    source=path.name,
                )
            )
        except (KeyError, TypeError, ValueError):
            stats["skipped"] += 1
    return transactions, stats


def fingerprint(
    description: str, library: Sequence[tuple[str, str, str]]
) -> tuple[str, str, str] | None:
    for pattern, vendor, category in library:
        if re.search(pattern, description, re.IGNORECASE):
            return vendor, category, pattern
    return None


def vendor_key(vendor: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", vendor.lower())


def describe_plan(description: str, vendor: str) -> str:
    vendor_tokens = set(re.findall(r"[a-z0-9]+", vendor.lower()))
    tokens = re.findall(r"[a-z0-9]+", description.lower())
    words = []
    for token in tokens:
        if token in vendor_tokens or token in STOP_WORDS:
            continue
        if token.isdigit() and len(token) >= 5:
            continue
        if len(token) == 1:
            continue
        words.append(token)
    if not words:
        return vendor
    text = " ".join(words[:5]).title()
    return text if len(text) >= 2 else vendor


def classify(
    transactions: Iterable[Transaction],
    library: Sequence[tuple[str, str, str]],
) -> tuple[list[Transaction], int]:
    matched: list[Transaction] = []
    for txn in transactions:
        hit = fingerprint(txn.description, library)
        if hit is None:
            continue
        txn.vendor, txn.category, _ = hit
        txn.plan = describe_plan(txn.description, txn.vendor)
        txn.stream_key = f"{vendor_key(txn.vendor)}|{txn.plan.lower()}|{txn.currency}"
        matched.append(txn)
    return matched, len(matched)


def detect_cycle(dates: Sequence[date]) -> str | None:
    if len(dates) < 2:
        return None
    ordered = sorted(dates)
    gaps = [(b - a).days for a, b in zip(ordered, ordered[1:])]
    if not gaps:
        return None
    median_gap = statistics.median(gaps)
    candidates = {
        "monthly": (24, 37, 18),
        "quarterly": (75, 105, 35),
        "annual": (330, 400, 50),
    }
    for cycle, (low, high, tolerance) in candidates.items():
        if low <= median_gap <= high:
            regular = sum(abs(gap - median_gap) <= tolerance for gap in gaps)
            if regular / len(gaps) >= 0.6:
                return cycle
    return None


def is_stable_amount(charges: Sequence[Transaction]) -> bool:
    if len(charges) < 3:
        return True
    amounts = [float(c.amount) for c in charges]
    mean = statistics.fmean(amounts)
    if mean <= 0:
        return False
    cv = statistics.pstdev(amounts) / mean
    return cv <= 0.22


def build_streams(
    transactions: Sequence[Transaction], max_date: date
) -> tuple[list[Stream], list[dict]]:
    grouped: dict[str, list[Transaction]] = defaultdict(list)
    for txn in transactions:
        if txn.amount > 0:
            grouped[txn.stream_key].append(txn)

    streams: list[Stream] = []
    usage_based: list[dict] = []
    for charges in grouped.values():
        charges.sort(key=lambda c: (c.txn_date, c.description))
        cycle = detect_cycle([c.txn_date for c in charges])
        first = charges[0]
        if not cycle:
            continue
        if not is_stable_amount(charges):
            usage_based.append(
                {
                    "vendor": first.vendor,
                    "plan": first.plan,
                    "category": first.category,
                    "currency": first.currency,
                    "charges": len(charges),
                    "first_seen": min(c.txn_date for c in charges).isoformat(),
                    "last_seen": max(c.txn_date for c in charges).isoformat(),
                    "average_amount": round(
                        float(sum(c.amount for c in charges) / len(charges)), 2
                    ),
                    "reason": "Amounts vary too much for a fixed subscription; likely usage-based.",
                }
            )
            continue
        stream = Stream(
            vendor=first.vendor,
            plan=first.plan,
            category=first.category,
            currency=first.currency,
            cycle=cycle,
            charges=charges,
        )
        if stream.active(max_date) or len(charges) >= 12:
            streams.append(stream)
    streams.sort(key=lambda s: (-float(s.annual_cost), s.vendor, s.plan))
    return streams, usage_based


def price_creep_findings(streams: Sequence[Stream], max_date: date) -> list[dict]:
    findings: list[dict] = []
    for stream in streams:
        minimum = 3 if stream.cycle == "monthly" else 2
        if not stream.active(max_date) or len(stream.charges) < minimum:
            continue
        baseline = stream.first_amount
        current = stream.latest_amount
        if baseline <= 0 or current <= baseline:
            continue
        pct = (current - baseline) / baseline
        if pct < Decimal("0.05"):
            continue
        delta = current - baseline
        savings = (delta * MONTH_FACTOR[stream.cycle]).quantize(MONEY)
        severity = "high" if pct >= Decimal("0.15") or savings >= Decimal("120") else "medium"
        previous = sorted(
            [c for c in stream.charges if c.amount < current],
            key=lambda c: c.txn_date,
        )
        changed_on = previous[-1].txn_date.isoformat() if previous else stream.first_date.isoformat()
        findings.append(
            {
                "finding_type": "price_creep",
                "severity": severity,
                "vendor": stream.vendor,
                "plan": stream.plan,
                "category": stream.category,
                "cycle": stream.cycle,
                "currency": stream.currency,
                "occurrences": len(stream.charges),
                "first_seen": stream.first_date.isoformat(),
                "last_seen": stream.last_date.isoformat(),
                "current_amount": float(current),
                "previous_amount": float(baseline),
                "annual_cost": float(stream.annual_cost),
                "potential_annual_savings": float(savings),
                "evidence": (
                    f"Recurring {CYCLE_LABEL[stream.cycle].lower()} charge rose from "
                    f"{baseline:.2f} to {current:.2f} ({pct * 100:.1f}% increase); "
                    f"last lower charge {changed_on}."
                ),
                "recommendation": "Ask for the old price, downgrade, or switch to a cheaper plan.",
            }
        )
    return findings


def duplicate_findings(
    streams: Sequence[Stream], max_date: date
) -> list[dict]:
    findings: list[dict] = []
    by_vendor: dict[tuple[str, str, str], list[Stream]] = defaultdict(list)
    for stream in streams:
        if stream.active(max_date):
            by_vendor[(vendor_key(stream.vendor), stream.currency, stream.cycle)].append(stream)

    for (_, currency, cycle), group in by_vendor.items():
        if len(group) < 2:
            continue
        group = sorted(group, key=lambda s: s.first_date)
        # Pair every later stream with any earlier stream whose billing window overlaps.
        for index, later in enumerate(group):
            for earlier in group[:index]:
                if later.first_date <= earlier.last_date:
                    smaller = min(earlier, later, key=lambda s: s.annual_cost)
                    larger = max(earlier, later, key=lambda s: s.annual_cost)
                    # Different products under one vendor (GitHub Team + Copilot,
                    # Adobe CC + Acrobat) are not duplicates. Similar cost is a
                    # useful, conservative signal that the same plan may be paid twice.
                    if smaller.annual_cost < larger.annual_cost * Decimal("0.55"):
                        continue
                    findings.append(
                        {
                            "finding_type": "duplicate_subscription",
                            "severity": "high" if smaller.annual_cost >= Decimal("100") else "medium",
                            "vendor": later.vendor,
                            "plan": f"{earlier.plan} + {later.plan}",
                            "category": later.category,
                            "cycle": cycle,
                            "currency": currency,
                            "occurrences": len(earlier.charges) + len(later.charges),
                            "first_seen": min(earlier.first_date, later.first_date).isoformat(),
                            "last_seen": max(earlier.last_date, later.last_date).isoformat(),
                            "current_amount": float(smaller.latest_amount),
                            "annual_cost": float(
                                (earlier.annual_cost + later.annual_cost).quantize(MONEY)
                            ),
                            "potential_annual_savings": float(smaller.annual_cost),
                            "evidence": (
                                f"Two active {cycle} plans under {later.vendor}: "
                                f"{earlier.plan} ({earlier.annual_cost:.2f}/yr) and "
                                f"{later.plan} ({later.annual_cost:.2f}/yr)."
                            ),
                            "recommendation": "Confirm the plans are not duplicates; cancel or merge one."
                        }
                    )

    # Same plan charged twice in one calendar month at the same price.
    for stream in streams:
        months: dict[tuple[int, int], list[Transaction]] = defaultdict(list)
        for charge in stream.charges:
            months[(charge.txn_date.year, charge.txn_date.month)].append(charge)
        for (_, _), charges in months.items():
            if len(charges) < 2:
                continue
            charges = sorted(charges, key=lambda c: c.txn_date)
            first = charges[0]
            extras = [
                c for c in charges[1:]
                if abs(c.amount - first.amount) <= Decimal("0.01")
                and (c.txn_date - first.txn_date).days <= 10
            ]
            if not extras:
                continue
            savings = (first.amount * sum(1 for _ in extras) * MONTH_FACTOR[stream.cycle]).quantize(MONEY)
            findings.append(
                {
                    "finding_type": "duplicate_charge",
                    "severity": "high",
                    "vendor": stream.vendor,
                    "plan": stream.plan,
                    "category": stream.category,
                    "cycle": stream.cycle,
                    "currency": stream.currency,
                    "occurrences": 1 + len(extras),
                    "first_seen": first.txn_date.isoformat(),
                    "last_seen": extras[-1].txn_date.isoformat(),
                    "current_amount": float(first.amount),
                    "annual_cost": float(stream.annual_cost),
                    "potential_annual_savings": float(savings),
                    "evidence": (
                        f"{1 + len(extras)} identical {first.amount:.2f} {stream.currency} "
                        f"charges in {first.txn_date:%Y-%m}; likely a duplicate bill."
                    ),
                    "recommendation": "Request a refund for the extra charge from the vendor."
                }
            )
    return findings


def build_summary(
    transactions: Sequence[Transaction],
    streams: Sequence[Stream],
    findings: Sequence[dict],
    usage_based: Sequence[dict],
    max_date: date,
    sources: Sequence[str],
) -> dict:
    active = [s for s in streams if s.active(max_date)]
    annual_by_currency: dict[str, Decimal] = defaultdict(lambda: Decimal("0.00"))
    monthly_by_currency: dict[str, Decimal] = defaultdict(lambda: Decimal("0.00"))
    for stream in active:
        annual_by_currency[stream.currency] += stream.annual_cost
        monthly_by_currency[stream.currency] += (
            stream.latest_amount * MONTH_FACTOR[stream.cycle] / Decimal(12)
        )
    savings_by_currency: dict[str, Decimal] = defaultdict(lambda: Decimal("0.00"))
    for finding in findings:
        savings_by_currency[finding["currency"]] += Decimal(str(finding["potential_annual_savings"]))
    active_vendors = sorted({s.vendor for s in active})

    return {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "sources": list(sources),
        "transaction_rows": len(transactions),
        "saas_transactions": sum(1 for t in transactions if t.vendor),
        "as_of": max_date.isoformat(),
        "active_subscriptions": len(active),
        "active_vendors": active_vendors,
        "annual_run_rate": {k: float(v.quantize(MONEY)) for k, v in sorted(annual_by_currency.items())},
        "monthly_run_rate": {k: float(v.quantize(MONEY)) for k, v in sorted(monthly_by_currency.items())},
        "potential_annual_savings": {
            k: float(v.quantize(MONEY)) for k, v in sorted(savings_by_currency.items())
        },
        "finding_counts": {
            "price_creep": sum(1 for f in findings if f["finding_type"] == "price_creep"),
            "duplicate_subscription": sum(
                1 for f in findings if f["finding_type"] == "duplicate_subscription"
            ),
            "duplicate_charge": sum(
                1 for f in findings if f["finding_type"] == "duplicate_charge"
            ),
        },
        "usage_based_services": len(usage_based),
    }


def subscription_rows(streams: Sequence[Stream], max_date: date) -> list[dict]:
    rows = []
    for stream in streams:
        pct = Decimal("0.00")
        if stream.first_amount > 0 and stream.latest_amount != stream.first_amount:
            pct = ((stream.latest_amount - stream.first_amount) / stream.first_amount * 100).quantize(
                Decimal("0.1")
            )
        rows.append(
            {
                "vendor": stream.vendor,
                "plan": stream.plan,
                "category": stream.category,
                "cycle": CYCLE_LABEL[stream.cycle],
                "currency": stream.currency,
                "occurrences": len(stream.charges),
                "first_seen": stream.first_date.isoformat(),
                "last_seen": stream.last_date.isoformat(),
                "latest_amount": float(stream.latest_amount),
                "annual_cost": float(stream.annual_cost),
                "price_change_pct": float(pct),
                "status": "active" if stream.active(max_date) else "inactive",
                "source_files": ", ".join(sorted({c.source for c in stream.charges})),
            }
        )
    return rows


def write_reports(
    out_dir: Path,
    transactions: Sequence[Transaction],
    streams: Sequence[Stream],
    findings: Sequence[dict],
    usage_based: Sequence[dict],
    max_date: date,
    sources: Sequence[str],
) -> dict:
    out_dir.mkdir(parents=True, exist_ok=True)
    summary = build_summary(
        transactions, streams, findings, usage_based, max_date, sources
    )
    subscriptions = subscription_rows(streams, max_date)

    finding_fields = (
        "finding_type", "severity", "vendor", "plan", "category", "cycle",
        "currency", "occurrences", "first_seen", "last_seen", "current_amount",
        "previous_amount", "annual_cost", "potential_annual_savings", "evidence",
        "recommendation",
    )
    with (out_dir / "saas_audit_report.csv").open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=finding_fields, extrasaction="ignore")
        writer.writeheader()
        for finding in findings:
            writer.writerow(
                {key: (f"{finding[key]:.2f}" if isinstance(finding.get(key), float) else finding.get(key, ""))
                 for key in finding_fields}
            )

    sub_fields = (
        "vendor", "plan", "category", "cycle", "currency", "occurrences", "first_seen",
        "last_seen", "latest_amount", "annual_cost", "price_change_pct", "status",
        "source_files",
    )
    with (out_dir / "saas_subscriptions.csv").open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=sub_fields)
        writer.writeheader()
        for row in subscriptions:
            formatted = dict(row)
            for key in ("latest_amount", "annual_cost"):
                formatted[key] = f"{row[key]:.2f}"
            formatted["price_change_pct"] = f"{row['price_change_pct']:.1f}"
            writer.writerow(formatted)

    payload = {
        "meta": {
            "tool": "saas-spend-auditor-cli",
            "version": VERSION,
            "license": "MIT",
            "privacy": "Local-only. No network requests, telemetry, or uploads.",
        },
        "summary": summary,
        "subscriptions": subscriptions,
        "findings": findings,
        "usage_based": list(usage_based),
    }
    (out_dir / "summary.json").write_text(
        json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    return payload


def print_summary(payload: dict, out_dir: Path, quiet: bool = False) -> None:
    if quiet:
        return
    summary = payload["summary"]
    print("SaaS Spend Auditor")
    print(f"Transactions read     : {summary['transaction_rows']}")
    print(f"SaaS charges matched  : {summary['saas_transactions']}")
    print(f"Active subscriptions  : {summary['active_subscriptions']} across {len(summary['active_vendors'])} vendors")
    for currency, amount in summary["annual_run_rate"].items():
        print(f"Annual run-rate       : {currency} {amount:,.2f}")
    for currency, amount in summary["potential_annual_savings"].items():
        print(f"Potential savings     : {currency} {amount:,.2f}/year")
    counts = summary["finding_counts"]
    print(
        f"Findings              : {counts['price_creep']} price creep, "
        f"{counts['duplicate_subscription']} duplicate subscriptions, "
        f"{counts['duplicate_charge']} duplicate charges"
    )
    for finding in payload["findings"][:8]:
        print(
            f"  [{finding['severity'].upper():6s}] {finding['vendor']} — "
            f"{finding['finding_type'].replace('_', ' ')}: "
            f"{finding['currency']} {finding['potential_annual_savings']:.2f}/yr"
        )
    print(f"CSV report            : {out_dir / 'saas_audit_report.csv'}")
    print(f"Subscriptions CSV     : {out_dir / 'saas_subscriptions.csv'}")
    print(f"JSON summary          : {out_dir / 'summary.json'}")


def month_iter(start_year: int, start_month: int, count: int) -> Iterable[tuple[int, int]]:
    year, month = start_year, start_month
    for _ in range(count):
        yield year, month
        month += 1
        if month == 13:
            year += 1
            month = 1


def generate_demo_csv(path: Path) -> list[tuple[date, str, str]]:
    path.parent.mkdir(parents=True, exist_ok=True)
    rows: list[tuple[date, str, str]] = []

    def add(day: date, description: str, amount: str) -> None:
        rows.append((day, description, amount))

    months = list(month_iter(2025, 1, 14))
    for idx, (year, month) in enumerate(months):
        day = date(year, month, 15)
        add(day, "ADOBE CREATIVE CLOUD", "59.99" if idx >= 8 else "54.99")
        add(day, "ADOBE ACROBAT PRO", "19.99")
        add(day, "NOTION PLUS", "12.00" if idx >= 11 else "10.00")
        add(day, "FIGMA PROFESSIONAL", "15.00")
        if (year, month) == (2025, 9):
            add(date(2025, 9, 16), "FIGMA PROFESSIONAL", "15.00")
        add(day, "GITHUB TEAM", "4.00")
        add(day, "OPENAI CHATGPT PLUS", "20.00")
        if idx >= 3:
            add(day, "ANTHROPIC CLAUDE PRO", "20.00")
        add(day, "VERCEL PRO", "25.00" if idx >= 10 else "20.00")
        add(day, "SLACK PRO", "8.75")
        add(day, "SLACK PRO BUSINESS", "12.50")
        add(day, "ZOOM PRO", "15.99")
        add(day, "HUBSPOT STARTER", "23.00" if idx >= 8 else "20.00")
        add(day, "DIGITALOCEAN", "24.00")
        add(day, "GOOGLE WORKSPACE BUSINESS STARTER", "7.20")
        add(day, "MICROSOFT 365 BUSINESS BASIC", "6.00")
        add(day, "AMAZON WEB SERVICES AWS US EAST", f"{89 + (idx * 73) % 331}.40")
        if idx >= 5:
            add(day, "GITHUB COPILOT", "10.00")

    add(date(2025, 2, 1), "1PASSWORD BUSINESS ANNUAL", "59.88")
    add(date(2026, 2, 1), "1PASSWORD BUSINESS ANNUAL", "71.88")

    # Ordinary card activity, so the detector has to ignore non-SaaS rows.
    add(date(2025, 6, 2), "BLUE BOTTLE COFFEE", "6.50")
    add(date(2025, 7, 9), "CITY PARKING GARAGE", "18.00")
    add(date(2025, 8, 20), "UNITED AIRLINES", "284.30")
    add(date(2025, 9, 30), "WHOLE FOODS MARKET", "92.14")
    add(date(2025, 12, 3), "BLUE BOTTLE COFFEE", "7.25")

    rows.sort(key=lambda item: (item[0], item[1]))
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(["Transaction Date", "Description", "Amount", "Currency"])
        for day, description, amount in rows:
            writer.writerow([day.isoformat(), description, amount, "USD"])
    return rows


def audit_files(
    paths: Sequence[Path],
    out_dir: Path,
    library: Sequence[tuple[str, str, str]] = FINGERPRINTS,
    quiet: bool = False,
) -> dict:
    all_transactions: list[Transaction] = []
    stats: list[dict] = []
    for path in paths:
        rows, file_stats = read_transactions(path)
        all_transactions.extend(rows)
        stats.append({"file": path.name, **file_stats})
    if not all_transactions:
        raise ValueError("No valid transactions found in the supplied CSV file(s).")
    max_date = max(t.txn_date for t in all_transactions)
    saas_transactions, _ = classify(all_transactions, library)
    streams, usage_based = build_streams(saas_transactions, max_date)
    findings = price_creep_findings(streams, max_date)
    findings.extend(duplicate_findings(streams, max_date))
    findings.sort(
        key=lambda f: (
            {"high": 0, "medium": 1, "low": 2}.get(f["severity"], 3),
            -f["potential_annual_savings"],
            f["vendor"],
        )
    )
    payload = write_reports(
        out_dir,
        all_transactions,
        streams,
        findings,
        usage_based,
        max_date,
        [p.name for p in paths],
    )
    payload["meta"]["file_stats"] = stats
    payload["meta"]["fingerprint_count"] = len(library)
    print_summary(payload, out_dir, quiet=quiet)
    return payload


def demo() -> int:
    root = Path(__file__).resolve().parent
    demo_dir = root / "demo_output"
    input_path = demo_dir / "input" / "credit_card_statement.csv"
    generate_demo_csv(input_path)
    payload = audit_files([input_path], demo_dir / "reports")
    summary = payload["summary"]
    counts = summary["finding_counts"]
    issues = []
    if summary["active_subscriptions"] < 10:
        issues.append("not enough recurring subscriptions detected")
    if counts["price_creep"] < 2:
        issues.append("price creep not detected")
    if counts["duplicate_subscription"] < 1:
        issues.append("duplicate subscription not detected")
    if counts["duplicate_charge"] < 1:
        issues.append("duplicate charge not detected")
    savings = sum(summary["potential_annual_savings"].values())
    if savings < 100:
        issues.append("annual savings estimate too low")
    if issues:
        print("[FAIL] Demo validation: " + "; ".join(issues), file=sys.stderr)
        return 1
    print(
        f"[OK] Demo validated: {summary['active_subscriptions']} active subscriptions, "
        f"{counts['price_creep']} price-creep alerts, "
        f"{counts['duplicate_subscription'] + counts['duplicate_charge']} duplicate alerts, "
        f"USD {savings:,.2f}/yr potential savings"
    )
    return 0


def list_vendors() -> int:
    print(f"{len(FINGERPRINTS)} built-in SaaS fingerprints")
    for _, vendor, category in sorted(FINGERPRINTS, key=lambda item: item[1].lower()):
        print(f"  {vendor:24s} {category}")
    return 0


def collect_inputs(raw_paths: Sequence[str], out_dir: Path) -> list[Path]:
    paths: list[Path] = []
    for raw in raw_paths:
        path = Path(raw).expanduser()
        if path.is_dir():
            candidates = sorted(
                p for p in path.rglob("*.csv")
                if out_dir.resolve() not in p.resolve().parents
            )
            paths.extend(candidates)
        elif path.is_file():
            paths.append(path)
        else:
            raise FileNotFoundError(f"Input not found: {path}")
    if not paths:
        raise FileNotFoundError("No CSV files found.")
    return paths


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Find recurring SaaS charges, price creep, and duplicate subscriptions in a CSV."
    )
    parser.add_argument("input", nargs="*", help="Bank/credit-card CSV file or folder of CSVs.")
    parser.add_argument("--out-dir", default="saas_audit_output", help="Report output folder.")
    parser.add_argument("--demo", action="store_true", help="Generate a sample statement and validate the pipeline.")
    parser.add_argument("--list-vendors", action="store_true", help="Print the built-in SaaS fingerprint library.")
    parser.add_argument("--quiet", action="store_true", help="Suppress the console summary.")
    parser.add_argument("--version", action="version", version=f"%(prog)s {VERSION}")
    args = parser.parse_args(argv)

    if args.list_vendors:
        return list_vendors()
    if args.demo:
        return demo()
    if not args.input:
        parser.error("provide one or more CSV files, a folder, or --demo")
    try:
        out_dir = Path(args.out_dir).expanduser().resolve()
        paths = collect_inputs(args.input, out_dir)
        audit_files(paths, out_dir, quiet=args.quiet)
        return 0
    except (OSError, ValueError) as exc:
        print(f"[ERROR] {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())

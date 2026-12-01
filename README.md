# saas-spend-auditor-cli

**Find the SaaS subscriptions hiding in your credit-card CSV — before they renew again.**

[![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![Zero dependencies](https://img.shields.io/badge/dependencies-none-brightgreen)](#requirements)
[![MIT License](https://img.shields.io/badge/license-MIT-blue)](LICENSE)
[![Works offline](https://img.shields.io/badge/network-not%20required-lightgrey)](#privacy)
[![Pro version](https://img.shields.io/badge/Pro-166%20vendors%20%2412-ff90e8)](https://github.com/lcwhgzsyzc-boop/saas-spend-auditor-cli#pro)

`saas_auditor.py` reads a bank or credit-card statement CSV, recognises common SaaS merchant descriptors, reconstructs recurring billing streams, and writes an annual-waste report as CSV + JSON.

It answers four month-end questions in one command:

- What am I actually subscribed to?
- Which plans renew monthly or annually?
- Which charges quietly increased?
- Am I paying for the same service twice?

```bash
python saas_auditor.py statement.csv --out-dir audit
```

No cloud account, no API key, no spreadsheet cleanup. The CSV never leaves your machine.

---

## Why this exists

Small teams do not usually lose money in one dramatic charge. They lose it in $9, $19, and $49 increments:

- A tool was useful for one project, then the project ended. The card kept getting charged.
- A plan moved from $20 to $25 with no email anyone read.
- Two people bought the same team plan under slightly different descriptors.
- An annual renewal arrived eleven months after the only person who used the tool left.

Bank apps show individual transactions. They do not reconstruct subscriptions, compare the first charge with the latest, or notice that two active plans belong to the same vendor.

This CLI does that reconstruction locally.

## Features

- **133 built-in SaaS fingerprints** — AWS, Vercel, OpenAI, Anthropic, GitHub, GitLab, Notion, Figma, Slack, Adobe, DigitalOcean, Zoom, HubSpot, Stripe, Google Workspace, Microsoft 365, Atlassian, Linear, Airtable, Dropbox, 1Password, Cloudflare, Datadog, Sentry, Netlify, Render, Heroku, JetBrains, Postman, Loom, Calendly, Mailchimp, Canva, Zapier, Webflow, Shopify, QuickBooks, Xero, Miro, Monday.com, ClickUp, Zendesk, and more.
- **Flexible CSV input** — comma, semicolon, tab, or pipe delimited; common date and column-name variants; amount, debit/credit, parentheses, currency symbols, and European decimal commas.
- **Recurring detection** — monthly, quarterly, and annual cadences, with a regularity check instead of a naive “same vendor twice” rule.
- **Price creep detection** — compares the first observed charge with the latest and annualises the increase.
- **Duplicate checks** — flags two similar-cost active plans under one vendor, and identical charges in the same month.
- **Usage-based separation** — variable cloud bills are reported separately instead of being mistaken for a fixed subscription.
- **Annual waste estimate** — CSV report, full subscription ledger, and machine-readable JSON.
- **`--demo`** — generates a realistic 14-month card statement, runs the full pipeline, and verifies every finding type.
- **Offline by design** — standard library only; no requests, telemetry, or uploads.

## Requirements

- Python 3.10 or newer.
- No third-party packages.

The demo CSV generator is part of the script, so `--demo` works immediately after download.

## Quick start

```bash
git clone https://github.com/lcwhgzsyzc-boop/saas-spend-auditor-cli
cd saas-spend-auditor-cli
python saas_auditor.py --demo
```

Expected ending:

```text
[OK] Demo validated: 17 active subscriptions, 5 price-creep alerts, 2 duplicate alerts, USD 477.00/yr potential savings
```

The demo writes:

```text
demo_output/
├── input/
│   └── credit_card_statement.csv
└── reports/
    ├── saas_audit_report.csv
    ├── saas_subscriptions.csv
    └── summary.json
```

Then run it on your own export:

```bash
python saas_auditor.py ~/Downloads/statement.csv --out-dir reports/2026-02
```

Or scan a folder of monthly exports:

```bash
python saas_auditor.py statements/ --out-dir reports/q1
```

## CLI reference

| Argument | Required | Default | Description |
|---|---:|---|---|
| `INPUT` | yes* | — | CSV file, or folder scanned recursively for `.csv` files. |
| `--out-dir` | no | `saas_audit_output` | Folder for the reports. |
| `--demo` | no | off | Generate sample data and validate detection. |
| `--list-vendors` | no | off | Print all built-in SaaS fingerprints. |
| `--quiet` | no | off | Suppress the console summary. |
| `--version` | no | — | Print the version and exit. |

\* Not required with `--demo` or `--list-vendors`.

## Input formats

The header row is matched case-insensitively after punctuation is stripped. These common layouts work:

```csv
Transaction Date,Description,Amount,Currency
2026-01-15,OPENAI CHATGPT PLUS,-20.00,USD
2026-01-16,ACME PAYROLL,4500.00,USD
```

```csv
Date,Merchant,Debit,Credit
01/15/2026,ADOBE CREATIVE CLOUD,59.99,
01/31/2026,CUSTOMER PAYMENT,,1200.00
```

Recognised aliases include:

| Field | Common header names |
|---|---|
| Date | `Date`, `Transaction Date`, `Posted Date`, `Posting Date`, `Value Date` |
| Description | `Description`, `Merchant`, `Payee`, `Details`, `Memo`, `Narrative` |
| Amount | `Amount`, `Transaction Amount` |
| Debit / Credit | `Debit`, `Withdrawal`, `Charges` / `Credit`, `Deposit` |
| Currency | `Currency`, `CCY`, `Currency Code` |

If no currency column exists, USD is assumed. Keep one currency per file for the cleanest annual total; the report never adds different currencies together without a rate.

Outgoing charges are normalised to positive amounts regardless of whether your bank exports debits as negative or positive. Credit-only lines are skipped, and descriptions containing `refund`, `reversal`, `chargeback`, or `returned` are excluded so a credit does not distort the cadence.

## What counts as recurring

A vendor stream needs at least two charges with a regular cadence:

| Cadence | Median gap | Minimum charges |
|---|---:|---:|
| Monthly | 24–37 days | 3 |
| Quarterly | 75–105 days | 3 |
| Annual | 330–400 days | 2 |

At least 60% of the gaps must sit near the median. The amount must also be reasonably stable (coefficient of variation ≤ 0.22 for streams with four or more charges). A cloud bill that swings from $80 to $400 is reported as **usage-based**, not as a fixed subscription.

A stream is considered active when its latest charge is within 45 days (monthly), 120 days (quarterly), or 400 days (annual) of the newest transaction in the file.

## How price creep is calculated

The first observed charge is the baseline. If the latest charge is at least **5% higher**, the difference is annualised:

```text
monthly plan:  (latest − baseline) × 12
annual plan:   (latest − baseline) × 1
```

The evidence line names the last charge at the lower price, so you can check the change on the statement. This is intentionally conservative: a one-off overage or a plan upgrade the user chose will still appear, and the recommendation says to review before acting.

## How duplicates are detected

Two independent checks run:

1. **Two active plans under one vendor.** Both streams must bill on the same cadence, overlap in time, and have annual costs within 45% of each other. This avoids flagging GitHub Team + Copilot or Adobe Creative Cloud + Acrobat as duplicates just because the vendor name matches. Similar-cost plans are labelled “possible duplicate” and require human review.
2. **The same charge twice in one calendar month.** Same vendor, same amount within one cent, within ten days. This is the classic double-billing pattern.

The auditor never cancels, disputes, or contacts a vendor. It produces evidence and a recommendation.

## Output

### `saas_audit_report.csv`

One row per finding:

| Column | Meaning |
|---|---|
| `finding_type` | `price_creep`, `duplicate_subscription`, or `duplicate_charge` |
| `severity` | `high`, `medium`, or `low` |
| `vendor`, `plan`, `category` | Normalised service identity |
| `cycle`, `currency` | Billing cadence and currency |
| `first_seen`, `last_seen` | Bounds of the charge stream |
| `current_amount`, `previous_amount` | Latest and baseline amounts |
| `annual_cost` | Current annualised cost of the stream |
| `potential_annual_savings` | Annualised overcharge or removable duplicate |
| `evidence` | Human-readable reason for the flag |
| `recommendation` | Suggested next action |

### `saas_subscriptions.csv`

Every recurring stream, including stable plans that produced no alert: vendor, plan, cadence, occurrence count, first/last date, latest amount, annual cost, price change percentage, status, and source files.

### `summary.json`

The full audit in machine-readable form:

```json
{
  "summary": {
    "transaction_rows": 238,
    "saas_transactions": 233,
    "active_subscriptions": 17,
    "annual_run_rate": {"USD": 3472.92},
    "potential_annual_savings": {"USD": 477.0},
    "finding_counts": {
      "price_creep": 5,
      "duplicate_subscription": 1,
      "duplicate_charge": 1
    }
  }
}
```

It also includes every subscription, every finding, and the usage-based services that were deliberately excluded.

## Privacy

`saas_auditor.py` makes **no network requests**. It reads only the CSV paths you pass, writes only to `--out-dir`, and prints a summary. There are no analytics, accounts, API keys, or cloud uploads.

Statements contain merchant names, locations, and sometimes the last four card digits. Local-only processing is a feature, not a limitation.

## Limitations

- **Merchant descriptors only.** The tool recognises the name printed by the card network. A payment processor may hide the actual vendor (`SP * TOOLCO`), and a very small vendor may not be in the library.
- **No bank connection.** You export a CSV from your bank or card provider. PDF statements and image screenshots are not parsed by the free edition.
- **No login or usage data.** A stable recurring charge is evidence of a subscription, not proof that nobody uses it.
- **Cadence needs history.** A new subscription with one charge cannot be identified as recurring yet. Use at least three monthly exports, or a year for annual plans.
- **Refunds and credits** are ignored for cadence detection. A refund does not erase the original recurring charge.
- **Multi-currency** run-rates are kept separate.
- **Heuristic duplicate matching.** Similar-cost plans under one vendor are a review prompt, not a verdict.

Always inspect the evidence before cancelling. The free edition is a first pass; the Pro edition adds the full vendor link library, a visual dashboard, and a ready-to-send email pack.

## Free vs. Pro

| | Free | Pro |
|---|:---:|:---:|
| Local CSV audit | ✅ | ✅ |
| 133 built-in vendor fingerprints | ✅ | ✅ |
| Recurring, price-creep, duplicate detection | ✅ | ✅ |
| CSV + JSON reports | ✅ | ✅ |
| 166-vendor library + cancellation links | — | ✅ |
| Visual HTML audit dashboard | — | ✅ |
| Monthly spend trend + price alerts | — | ✅ |
| Cancellation / downgrade / refund email pack | — | ✅ |
| Commercial-use license | — | ✅ |

### → [Get SaaS Spend Auditor Pro — $12](https://github.com/lcwhgzsyzc-boop/saas-spend-auditor-cli#pro)

One purchase, no subscription. Includes the Pro CLI, the MIT core, `vendors.json`, the dashboard generator, the email generator, and a commercial-use license.

## Roadmap

- [ ] PDF statement extraction with a local OCR hand-off
- [ ] OFX/QIF import
- [ ] CSV column mapping profiles per bank
- [ ] Optional “last used” annotation from a manual usage log
- [ ] Exchange-rate snapshot for multi-currency run-rates

Open an issue with a **redacted** header row and descriptor format if your bank export is not recognised. Never post account numbers, full card numbers, or real balances.

## Contributing

1. Fork the repository.
2. Add a synthetic CSV test case; never use a real statement.
3. Keep the free edition standard-library only.
4. Run `python saas_auditor.py --demo`.
5. Describe the descriptor pattern that failed.

## License

MIT © 2026 saas-spend-auditor-cli contributors. See [LICENSE](LICENSE).

---

Built for indie developers and small teams who would rather ship than audit twelve subscription renewals by hand.

# Card Wallet

Statement uploads compare recognizable product names and labeled account-number endings with the selected card. Mismatches are flagged in previews and the pending queue, require individual acknowledgment, and are skipped by bulk confirmation. Only the last four digits are retained as identity metadata. Historical or replacement card numbers can differ legitimately; missing identifiers do not establish a match. Existing saved records are not retroactively verified because their original PDFs have been deleted.

A private credit card tracker for Bank of America, Chase, and Capital One.
Address: **https://cards.uuchen.dev**, deployed through Argo CD from `k8s/`.

## Included

- Django 5.2 LTS and Python 3.13, managed with uv and a committed `uv.lock`.
- Username/password login, POST logout, and password changes.
- Administrator-created accounts; public registration is closed.
- A private dashboard and card creation/editing, scoped to the signed-in user.
- Expected statement closing dates inferred from each card's six most recent
  confirmed statements, with short-month handling and no guess without history.
- Light/System/Dark appearance controls on every page, including the public
  preview and sign-in, with a remembered browser preference.
- Optional last four digits, opening date, annual fee in USD, and a manually
  entered next annual-fee date. The wallet also totals known credit limits.
- Private PDF statement uploads with initial parsers for common US consumer
  Bank of America, Chase, and Capital One layouts.
- Editable transaction previews, review confirmation, and
  atomic saves. Original PDFs are deleted after saving or cancellation.
- Saved statement history and protection against importing the same file or
  overlapping statement periods twice for a card.
- A Transactions page with a card selector and 50-row pagination across all saved
  statements for that card. Wallet cards link directly to their activity.
- All-cards/all-months filters, transaction-month filtering, and spending summaries
  computed across all matching records, rather than just the current page.
- A public, read-only Preview App with fictional sample data only.
- A private What If page with 21 cards from eight issuer groups, monthly/custom
  date ranges, source-card filters, reward-category breakdowns, calendar caps,
  editable point values, and prorated ongoing annual fees. Uses current published
  earning rules against imported history; excludes welcome offers and benefit
  credits. Apple Pay, portal booking and selectable-category assumptions are
  explicit. The public What If preview uses a separate fictional household.
- SQLite for local development, with initial database migrations.
- Tests for authentication, ownership isolation, CSRF, PDF extraction, review,
  validation, duplicate imports, and file cleanup.

## Local setup (PowerShell)

Install [uv](https://docs.astral.sh/uv/getting-started/installation/) if needed.
From the repository directory:

```powershell
uv venv --python 3.13
uv sync --locked
$env:DJANGO_DEBUG = "true"
uv run manage.py migrate
uv run manage.py createsuperuser
uv run manage.py runserver 127.0.0.1:8000
```

Open http://127.0.0.1:8000 and sign in with the account you created. There are no
default credentials or sample financial records. The virtual environment and
local database are excluded from Git.

For the initial development session, uv was downloaded to `.tools/uv.exe` because
it was not on PATH. You can substitute `.\.tools\uv.exe` for `uv` in these commands.
That binary is local tooling and is not committed. No virtual-environment
activation is required when using `uv run`.

Use `/admin/` to create additional **non-staff** users. Those users sign in at the
normal login page and receive an empty wallet. The admin manages accounts;
financial models are deliberately not registered in the admin interface.
The server/database administrator can still access stored data.

Environment variables are read from the process; `.env` files are not loaded
automatically. `DJANGO_DEBUG=true` enables the development-only secret and HTTP
cookies. Keep the development server bound to loopback.

## Python workflow

Use uv for all Python environments, dependencies, and commands:

```powershell
uv add <package>
uv add --dev <package>
uv run manage.py check
uv run manage.py test
uv run manage.py makemigrations --check --dry-run
```

Commit `pyproject.toml` and `uv.lock` together. Use `uv pip install` instead of
plain pip for any temporary pip-style installs; add lasting dependencies with
`uv add` so fresh environments remain reproducible.

## Production deployment

GitHub Actions tests the app, builds a container containing source and static
assets only, and pins the published image in `k8s/kustomization.yaml`. The Argo CD
Application lives in the platform repository at `apps/card-wallet.yaml`.

Production uses Gunicorn/WhiteNoise, secure cookies, HTTPS via Cloudflare/Traefik,
and an ingress that overwrites `X-Forwarded-Proto` before Django trusts it. Login
requests are rate limited. Public registration stays closed. The app runs as
non-root with a read-only container filesystem and no service-account token.

One replica uses SQLite on a persistent `/data` volume with a Recreate deployment
strategy. Use PostgreSQL before scaling replicas or significant concurrent writes.
Initialization runs migrations; scheduled jobs clean expired PDF drafts hourly
and make 30 retained, integrity-checked daily SQLite backups. Backups share the
server/PVC failure domain; separate off-server backups are needed for disaster recovery.

Create `card-wallet-secrets` outside Git with `DJANGO_SECRET_KEY` and
`METRICS_BEARER_TOKEN`. Production metrics require that bearer token. Health
probes use `/healthz`. Runtime secrets and private credentials are stored locally
under gitignored `.local/`, outside the Docker build context. Initial restore
accepts an owner-scoped JSON packet over stdin with
`uv run manage.py restore_private_wallet`; it refuses a nonempty deployment.
The personal account is non-staff. Use `uv run manage.py createsuperuser` inside
the pod for a separate administrator if needed. Operators can reset passwords
through Django's management command; public self-service recovery/MFA are not enabled.

Do not commit financial data, uploads, credentials, or database files. Uploaded
PDFs live under `private/statements/`, outside static files. There is no public
media route. Never configure nginx/ingress to serve this directory.

## Import a statement

1. Add your card, then choose **Upload statement** on that card or open
   **Statements** in the navigation.
2. Select the matching card and upload one or more bank-downloaded PDFs for that
   card (up to 12 PDFs / 50 MB combined; 10 MB / 50 pages per PDF). Closing dates
   are extracted independently from each statement's closing-date label or
   statement period. The upload result lists ready previews and individual file
   errors; one unreadable PDF does not discard the other successful previews.
   If a closing date is not recognized, expand **Closing date could not be
   read?** and retry that one PDF with the optional fallback date. A fallback
   cannot be applied to a batch. Scans still need OCR and are not supported yet.
3. Review the statement period, due date, balances, transaction dates,
   descriptions, types, and signed amounts. Correct or exclude rows and use
   **Add transaction** for missing rows. Payments/refunds are negative; purchases,
   fees, and interest are positive. All amounts are USD in this version.
4. Confirm that you have reviewed the transactions and dates. Opening and
   closing balances are optional metadata; balance differences never block saves
   or require a separate acknowledgement.
5. Select **Save transactions and delete PDF**. Statement and transaction records
   are saved together before the private PDF is deleted. **Cancel import and
   delete PDF** discards both the preview and the uploaded PDF.

For a batch, review and confirm each statement separately. The other PDFs remain
in the private review queue until you save, cancel, or they expire. Repeated
copies of the same PDF reuse one preview. Closing-date extraction favors labeled
statement periods over promotional ranges and does not use payment due dates as
closing dates.

Alternatively, choose **Confirm all uploaded statements** from Statements or the
batch upload results. One confirmation page shows the pending statement and
transaction counts, cards, dates, and extraction-warning counts. Confirm once to
save the listed uploads as extracted, without opening each review. The selection
is signed, bound to the current user, and expires after 15 minutes; newly added
uploads are not silently included. Validation and duplicate checks still apply.
Successful statements are saved individually and their PDFs deleted; failed
statements remain available for correction. The app returns to Statements after
saving. Transaction browsing is on **Transactions**, rather than inside each
uploaded statement.

Encrypted PDFs that open normally are handled automatically, including PDFs
with an empty opening password and a separate editing/printing permissions
password. If a PDF requires an opening password, enter it in **PDF password (if
needed)**. The same optional password is tried for all files in the batch;
upload files with different passwords separately. Incorrect or missing passwords
produce individual file errors, without retaining failed uploads.

Passwords exist only in request/process memory and are sent to the extraction
worker over a private stdin pipe. They are not placed in process arguments,
environment variables, database records, session data, or temporary password
files, and are not echoed back into forms. The retained review PDF is the
original encrypted upload; no decrypted PDF copy is written to disk. The normal
save/cancel/expiry deletion policy still applies.

Confirmed annual/membership fee charges populate the card's next expected fee
date, one calendar year after the latest posting date (or transaction date if
posting date is unavailable). Older uploads cannot move the forecast backward.
Excluded rows, refunds, late fees, and unconfirmed previews do not establish this
date. Cards configured with no annual fee do not receive a forecast. Until a
qualifying charge is imported, paid cards show **Awaiting statement**. Forecasts
from old statements may already be in the past; the app does not invent missed
postings. February 29 rolls to February 28 in a non-leap year.

No external AI or document service receives statement contents. The selected
card determines the parser, and the bank name must match the document. PDF text
extraction runs in a child process with a 25-second timeout, page/content limits,
and a memory limit on Unix. It never executes PDF JavaScript or attachments.

Previews expire after 24 hours. Expired previews are removed when the statement
list/upload page is accessed. For unattended expiry and deletion retries,
schedule this command hourly in the eventual deployment:

```powershell
uv run manage.py cleanup_statement_uploads
```

The command also retries deletion for saved drafts and removes unreferenced
PDFs older than 24 hours from the dedicated upload storage. A deletion failure
does not roll back saved financial records or falsely report successful deletion.
The file remains tracked for retry. Server-side deletion never touches the
original file on your computer. Exclude temporary uploads from backups if you
want the same retention policy to apply to backup copies.

Parser tests generate fictional PDFs for representative formats, signs, and year
rollovers. Chase extraction has also been validated locally against supplied
consumer statements; private PDFs and extracted content are not committed.
Chase amounts such as `.99` are supported, and Account Activity is separated from
rewards redemption and interest-rate tables. Re-uploading a PDF refreshes an
outdated parser preview rather than keeping the old extraction. These checks do
not guarantee every bank/product/layout revision. Unsupported layouts fail with
a reviewable error or warnings; extracted data always requires confirmation.

Capital One Venture X layouts have also been checked locally against eleven
provided statements. Their two-date transaction tables span multiple pages;
due-date/account-summary rows are excluded, printed payment/refund signs are
preserved, MOBILE PYMT is classified as a repayment, and MEMBER FEE supports
annual-fee forecasting after confirmation. These checks use private local PDFs;
only fictional regression fixtures are included in the repository.

Chase Amazon/Prime Visa extraction has been checked locally against fourteen
provided statements, including transaction counts, signed amounts, and statement
summary totals. Order-number continuation lines and Shop with Points activity
are excluded from card transactions. Both Amazon Visa and Prime Visa headings
identify the same card family for mismatch checks.

The Saved statements card dropdown defaults to All cards and updates immediately
when changed. Only the signed-in user's cards are available; the pending review
queue stays visible across cards regardless of this saved-history filter.

Bank of America extraction has been checked locally against 36 provided
statements. Separate short reference/account columns are removed before merchant
normalization; store numbers are preserved. Online/mobile payments and PAYMENT -
THANK YOU are repayments, while rewards credits/refunds remain credits. Printed
zero-dollar interest breakdowns are excluded; nonzero interest is retained.
Transaction dates, signed amounts, and category totals were checked independently
against the activity tables and summaries. Missing months are unknown coverage,
not evidence of no activity. No private PDF fixtures are tracked in the repo.

## Spending summaries

Transactions defaults to **All cards** and **All dates**. Filters use the
transaction's calendar month, not the statement closing month, and remain active
when changing pages. Posted dates remain stored for statement processing but are
not displayed in the transaction table.

Set Start date and/or End date to filter an inclusive custom range. Either bound
can be left blank; Show all dates clears the range while retaining the card.
The month dropdown remains a shortcut and replaces a custom range when selected.
Changes apply automatically and filters persist through pagination and category
edits. Spending/category totals cover every matching transaction, not just the
current page. A bounded range averages across all selected calendar months,
including empty ones; partial months count as one month without prorating.

Net spending includes purchases, fees, and interest minus refunds/credits. Card
repayments are excluded. Monthly average divides this total by the calendar-month
span from the first to last non-payment transaction in view, including empty
intervening months. A selected month uses one month. Partial months and missing
imports can affect the estimate; the interface explains the basis.

Categories are local merchant-description estimates, not issuer-provided codes.
Refunds reduce the matching merchant category. Unknown merchants appear under
Other; no external service receives descriptions. The PDF parser preserves the
printed amount sign independently of transaction classification, so merchant
words such as BILL PAYMENT or AUTO PAY cannot invert a purchase amount.

Each non-payment row has a category dropdown that saves immediately. Choosing a
category creates a private, per-user merchant rule, used across that user's cards
for existing transactions, refunds, and future imports. Summary totals update
after saving. Choose **Auto** to remove the rule and restore inference. Known
brands normalize changing transaction references and store locations; unknown
merchants use conservative name/whitespace/phone normalization. The dropdown
identifies the merchant to which the remembered choice applies. Card payment
types and their exclusion from spending are not changed by category rules.

Cards have an editable optional Visa/Mastercard/Discover network. Issuer logos
appear before the card name, and network logos follow the name and last four
digits. Brand assets live under `static/brands/` with source URLs; financial pages
make no requests to external logo servers. Unknown networks remain blank.

## Prometheus metrics

`GET /metrics` (also `/metrics/`) exposes Prometheus text metrics without a Django
login session. It includes `card_wallet_http_requests_total` by method, named
view, and status; `card_wallet_http_request_duration_seconds` by method and named
view; and the Python client's available runtime/process metrics. Scrapes are
excluded from request metrics. No database queries are made to collect metrics;
users, card IDs, merchants, amounts, URL parameters, and query strings are never
used as metric labels. This is operational telemetry, not a database health probe.

Optionally set `METRICS_BEARER_TOKEN` in the server environment to require
`Authorization: Bearer <token>` on scrapes. Leave it unset for unauthenticated
scraping on a trusted network. Restrict the ingress route to your monitoring
network if the main site is public. Production's HTTPS redirect still applies.

Example Prometheus configuration for local development:

```yaml
scrape_configs:
  - job_name: card-wallet
    metrics_path: /metrics
    static_configs:
      - targets: ['127.0.0.1:8000']
    # If METRICS_BEARER_TOKEN is configured:
    # authorization:
    #   type: Bearer
    #   credentials_file: /etc/prometheus/secrets/card-wallet-token
```

Use a target reachable from Prometheus (a container's `127.0.0.1` refers to that
container). Counters reset when the server restarts. For multiple worker processes,
set `PROMETHEUS_MULTIPROC_DIR` to an existing writable directory **before** starting
Python, and empty that dedicated directory between application runs. The endpoint
then aggregates worker metrics using the official client's multiprocess collector;
runtime/process collectors are unavailable in that mode. See the
[Prometheus Python client deployment instructions](https://prometheus.github.io/client_python/multiprocess/).

## Benefits overview

The private `/benefits/` page lists published category earning rates for recognized
wallet cards and separates statement credits from portal credits and partner
discounts. Issuer source links and a review date accompany the catalog. Current
public terms may differ from legacy account terms; allowance overrides are
supported. Prime membership, BofA choice category/relationship bonuses, welcome
offers, and enrollment are not inferred from statements.

Category search filters immediately. One top card is displayed per category;
clicking its category expands the other cards and their category/base rates.
Cash-back rates are compared with estimated points/miles returns using visible,
editable cents-per-point values (default 1 cent). A point multiplier is never
labeled as guaranteed cash back. Conditional membership/cap terms still apply;
ties prefer unconditional cash back, then card name.

Credit usage is manual and private to each card owner. Credits default to Unused
without overwriting existing usage. Each benefit has Unused,
Partly used, and Fully used selections; partial usage takes an amount. Unused/full
save in place without scrolling; partial usage has a Save button. An optional
recurring expiration date follows the next account anniversary for annual travel
credits and first of the next month for monthly credits. That date is an exclusive
reset boundary; a new recurring period starts unused. Used credits show Renews on.
Unused TSA/Global Entry credits show N/A; after use, the editable used-on date
determines the next four-year eligibility date. No dates are required for quick
tracking. DoorDash's single-use promo forfeits the unused
remainder after redemption. Optional allowance/date settings can override account
terms; expired/future explicit periods show an unverified balance. No automatic
statement-credit matching or issuer balance connection is implied. Saving replaces
that credit's previous tracking entry. Changing a card product changes its match.

## Parser readiness

The parsers have passed local independent transaction-date/amount/count and
summary-total checks against supplied bank-downloaded layouts. FX conversion
notes no longer cause false unreadable
row warnings. Source-supported date warnings are retained, and mismatched account
endings still require individual acknowledgment. Credit-balance statements may have no payment due.
These checks validate the supplied bank-downloaded layouts, not every bank PDF.

## Planned next steps

1. **Statement coverage:** validate additional real-world bank layouts; add CSV
   imports/exports and OCR if requested. Structured database records remain the
   internal storage format.
2. **Expected activity:** estimate each card's monthly statement closing date,
   track missing uploads, and distinguish closing dates from payment due dates.
3. **Recurring charges:** flag matching merchant, amount, and card in consecutive
   months with approximately monthly timing; allow confirmation and corrections.
   Missing statements must not imply that a subscription stopped.
4. **Annual fees:** detect historical fee postings and forecast renewal dates,
   with editable dates and amounts for waivers or changes.
5. **Benefits and rewards:** category rates/caps, expiring credits, welcome-bonus
   progress, point balances, redemption comparisons, and sourced bonus listings.
6. **Recommendations:** additional value over the user's current wallet using
   actual spending and adjustable valuations.

Each user's statements, transactions, benefits, and recommendations must remain
isolated on the server. Future bank connections are optional; statement uploads
are the initial spending-data source.

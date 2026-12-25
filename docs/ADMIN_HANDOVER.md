# Bitezy | Admin module handover

**Owner:** Rahul Sunda · **Branch:** `rahul/admin-completion`
**Repository:** https://github.com/akashjhajharia123-ui/food-delivery-app
**Prepared:** 25 December 2026 · **Status:** Admin milestone implementation prepared; final checks and PR review outstanding.

## 1. Scope and operating model

Bitezy is a simulated food-delivery learning application. There is one pickup kitchen, restaurant names are meal labels, and payments and messaging are simulated. No restaurant entity, zones, deals, coupons, paid providers or real settlement services were introduced. The existing MongoDB collections and contracts are reused. This is a local development MVP, not a certification of production security or financial correctness.

Three roles share the FastAPI backend: Akash (customer), Rahul (admin), Kanishk (partner). The admin application runs on Next.js and uses the shared cookie-based authentication. Backend routers enforce the admin role against the current database user. The UI is not a substitute for backend authorization.

## 2. Feature checklist and honest limitations

| Area | Implemented/admin behavior | Remaining integration or decision |
|---|---|---|
| Dashboard | Live order/status/approval/complaint/deposit counts, recent orders, daily period summaries, delivered bill totals, wallet refunds | Gross delivered billing is not profit/net revenue; production monitoring and scale not evaluated |
| Catalogue | Meal, combo, category, cuisine editing, stock, archive and image upload; labels only | Existing legacy raw catalogue API has basic validation; new UI uses typed portal endpoints |
| Orders | Accept, preparation estimate, preparing, ready, cancellation, deadline worker, verified wallet refunds, assignment visibility, release before pickup and fresh OTP after review | Shared pickup/delivery/claim concurrency and the integration-preview branch need joint regression. Legacy placed orders without deadlines remain manually handled |
| Partners | Review linked documents, approval/rejection with explanations, reopen corrected application, blocking guard, active delivery/rating/cash/earnings summaries | Kanishk must confirm corrected application/resubmission flow and field conventions on the combined branch |
| Customers | Search/list, details, paginated history, block/unblock, deletion request intake/review checks/notifications | Final deletion or anonymization not automated; team must approve retention, settlement, identity and audit policy |
| Finance | Deposit submit verification, mismatch/reference correction, partner cash ledger, earnings visibility, wallet credit/debit retry keys, order refund reconciliation | Current partner deposit deducts cash on submission, not verification. Confirm never deducts twice. Team must agree on moving deduction timing, cash limit enforcement, earned pay formula, settlement statuses and failure recovery. No real payments |
| Support | Customer/partner complaints, evidence review, refund caps and partial/full wallet credit, nonfinancial decisions, review hiding/restoring, notifications | Partner reporting UI and customer notification rendering need combined branch verification. Replacement records a decision, not an automatic new order |
| Settings | One pickup, customer fees, partner rates/cash limit, timeout, OTP radius, complaint window, version guard, reason/audit and seed preservation | Partner rates stored but not applied by existing hardcoded earnings. Cash limit is monitored, not enforced at claim. Demo GST remains fixed; any policy changes need team review |
| Security/audit | Server role checks, admin origin guard on mutating admin paths, no-store, reduced credential exposure, logout revocation, paginated history, transactional order transitions and audit, legacy file/type checks | Origin guard is defense-in-depth, not a replacement for secure deployment/authentication. Existing partner delivery financial writes are not fully transactional. Some legacy paths and catalogue portal writes still have separate audit writes. No penetration/load test or production authorization review performed |
| Testing | Separate MongoDB fixture, real API regression tests and an added browser smoke test | Run final tests locally and both customer/partner browser journeys on combined branch; record actual results before PR approval |

## 3. Source map

| Path | Responsibility |
|---|---|
| `admin-frontend/app/page.tsx` | Admin sign-in and operational views |
| `admin-frontend/app/dashboard.tsx` | Metrics and period reports |
| `admin-frontend/app/lib.ts` | Shared frontend API wrapper |
| `admin-frontend/tests/login.test.mjs` | Real browser sign-in/dashboard/settings/audit/sign-out smoke test |
| `backend/app/routers.py` | Existing shared routes, order workflow, compatible admin aliases |
| `backend/app/admin_portal.py` | Admin overview, catalogue, partner details, registered subroutes |
| `backend/app/admin_operations.py` | Transactional money, order and account actions |
| `backend/app/order_timeout.py` | Deadline worker, cancellation, refund and conflict alerts |
| `backend/app/partner_review.py` | Linked document checks |
| `backend/app/customer_review.py` | Customer directory, orders and deletion readiness |
| `backend/app/admin_finance.py` | Cash deposit, ledger and earnings reconciliation |
| `backend/app/admin_support.py` | Complaint/evidence and review moderation |
| `backend/app/admin_media.py` | Authorized file/media review and alert acknowledgement |
| `backend/app/admin_settings.py` | Validated configuration and history |
| `backend/app/admin_security.py` | Admin-only browser-origin guard, safe projections and audit read API |
| `backend/app/customer_app.py` | Shared customer checkout, snapshot and cancellation integration |
| `backend/app/main.py` | Router registration, CORS, timeout worker, admin boundary |
| `backend/app/db/seed.py` | Initializes settings only if missing |
| `docs/ADMIN_OPERATIONS.md` | Detailed milestone business rules and history |

## 4. Admin API map (relative to /api/v1)

Use the existing OpenAPI at `http://127.0.0.1:8002/docs` for parameters. All admin paths require an active admin session; login/logout share the existing auth routes. Calls return the common success/error envelope, except raw file downloads.

| Method/path | Function |
|---|---|
| GET /admin/portal/overview, /admin/portal/metrics | Dashboard |
| GET /admin/orders | Order list and partner summary (no OTP hash) |
| POST /admin/orders/{id}/{accept,preparing,ready} | Audited transition |
| POST /admin/ops/orders/{id}/{cancel,unassign,reissue-delivery-otp} | Guarded admin decisions |
| GET /admin/portal/partners/{id} | Partner application and performance |
| POST /admin/ops/accounts/{id}/{approve,reject,reopen,block,unblock} | Account decisions |
| GET /admin/portal/customers and /admin/portal/customers/{id} | Customer directory/history |
| GET /admin/portal/requests | Account deletion request queue |
| GET /admin/portal/finance/{overview,records} | Finance view and reconciliation |
| POST /admin/cash/{id}/{confirm,mismatch,correct} | Deposit decisions |
| POST /admin/ops/wallet-adjust, /admin/ops/refunds/{id} | Simulated wallet operations |
| GET /admin/portal/complaints and /admin/portal/complaints/{id} | Support queue/detail |
| POST /admin/portal/complaints/{id}/resolve | Nonfinancial resolution |
| GET /admin/portal/reviews | Review moderation queue |
| GET/PATCH /admin/settings | Platform configuration |
| GET /admin/portal/settings/history | Settings audit history |
| GET /admin/portal/audit-history?q=&page=1 | Searchable, paginated sanitized audit snapshots |
| GET /admin/audit-logs | Legacy bounded audit listing (sanitized) |

Use the precise detail endpoints rather than raw collection access. The old explorer provides counts/indexes and only limited catalogue samples; it no longer returns user, order, OTP, outbox or other private samples. The admin fake outbox exposes message metadata only, not private content. Do not insert credentials, verification codes, or unnecessary personal information into audit reasons. The admin browser guard uses the configured CORS origin list and same API origin; nonbrowser clients still require a valid cookie. Logout revokes previous admin tokens, including other open sessions for that account; customer and partner logout behavior is unchanged.

## 5. Local setup (Windows PowerShell)

Use the repo root `D:\Installers\Bitezy\food-delivery-app`. Keep the local `.env`, `admin-frontend/.env.local` and outside-repo `docker-compose.local.yml` private. Use the existing setup values; do not post them in chat or commit them. The current local ports are API 8002, MongoDB 27018, admin frontend 3001. Ensure the configured CORS origins include the exact admin origin `http://127.0.0.1:3001`. Use localhost consistently with the cookie host.

```powershell
cd D:\Installers\Bitezy\food-delivery-app
git branch --show-current
docker compose -f docker-compose.yml -f ..\docker-compose.local.yml up -d --build mongo api
docker compose -f docker-compose.yml -f ..\docker-compose.local.yml ps
Invoke-RestMethod http://127.0.0.1:8002/api/v1/health
```

If the server is starting, wait and retry; inspect `docker compose ... logs --tail=100 api` on failure. Do not delete the Mongo volume. The existing seed command initializes demo data but should not be run against real data. Mongo replica set transactions are required.

In another PowerShell terminal:

```powershell
cd D:\Installers\Bitezy\food-delivery-app\admin-frontend
npm.cmd ci
npm.cmd run dev
```

If port 3001 is already in use, reuse the running Bitezy server or stop that server from its own terminal. Open http://127.0.0.1:3001. Use the development admin credentials from your local environment.

## 6. Verification: evidence and commands

**Reported by Rahul:** the previous combined admin regression passed 63 tests, Milestone 7 passed all seven settings tests in 26.99 seconds, Next.js typecheck and build passed, and the Settings screenshot showed stored values. This is 70 reported passes across those runs, not proof that the latest complete suite is green. Milestone 8 adds eight API tests and one browser smoke test; they have not been executed on the Windows Docker environment at preparation time.

Run these commands from the repo root:

```powershell
docker compose -f docker-compose.yml -f ..\docker-compose.local.yml run --rm --no-deps -e DB_NAME=food_delivery_test api sh -c "python -m pip install --no-cache-dir -r requirements-dev.txt && python -m pytest tests/test_admin_security.py -v --tb=short"

docker compose -f docker-compose.yml -f ..\docker-compose.local.yml run --rm --no-deps -e DB_NAME=food_delivery_test api sh -c "python -m pip install --no-cache-dir -r requirements-dev.txt && python -m pytest tests -q --tb=short"
```

The test fixture drops and reseeds only `food_delivery_test`. Never point the tests at a production database. The new end-to-end test creates real API records for checkout and order lifecycle, uses a test-fixture approved partner (separate onboarding work), reads a simulated recipient OTP, delivers, validates cash deposit submission/confirmation, submits a complaint, refunds once despite retry, and reconciles the stored order. It does not launch teammate frontends.

Verify the frontend independently:

```powershell
cd admin-frontend
npm.cmd run typecheck
npm.cmd run build
```

Optional browser smoke test with the API and UI already running on localhost (the test makes normal login/logout audit entries; signing out revokes prior admin sessions):

```powershell
npx.cmd playwright install chromium
$env:BITEZY_ADMIN_TEST_EMAIL = Read-Host "Local demo admin email"
$secret = Read-Host "Local demo admin password" -AsSecureString
$env:BITEZY_ADMIN_TEST_PASSWORD = [System.Net.NetworkCredential]::new("", $secret).Password
try { npm.cmd test } finally {
    Remove-Item Env:BITEZY_ADMIN_TEST_EMAIL, Env:BITEZY_ADMIN_TEST_PASSWORD -ErrorAction SilentlyContinue
    Remove-Variable secret -ErrorAction SilentlyContinue
}
```

If the Playwright browser download is not available, use installed Chrome by setting `$env:BITEZY_TEST_BROWSER = "chrome"` before `npm.cmd test`. The smoke test fails explicitly without the local credentials. It never embeds a secret in the source or performs financial/configuration operations.

Manual cross-role acceptance checklist (joint with Akash/Kanishk; use only disposable/demo accounts):
- [ ] Sign in each role from its own browser context; cross-role admin access returns 401/403.
- [ ] Place wallet and COD orders; admin accepts, prepares, makes ready; confirm existing deadlines survive settings changes.
- [ ] Partner uses the real application flow, uploads documents, receives rejection/reopens/reapplies/gets approved; confirms claim/release integration.
- [ ] Trigger OTP failure, issue a new code to the same recipient, verify old code fails; complete delivery.
- [ ] Repeat a deposit and refund; verify ledger has one movement and audit reflects decisions; review cash mismatch and correction.
- [ ] Customer complaint evidence, review hide/restore and resolution notifications appear correctly.
- [ ] Attempt deletion with open orders/refund; verify blockers. Final deletion behavior remains a team decision.
- [ ] Settings edits persist, expired/stale edits conflict, audit view shows before/after, and no credentials appear in admin inspector.
- [ ] Verify rate calculation and cash limit in partner branch only after Kanishk implements enforcement.
- [ ] Collect full test output, browser smoke output, and screenshots without credentials.

## 7. Priority integration decisions

1. **Akash + Rahul:** reconcile customer pickup/complaint changes, order acceptance timeout and legacy orders. Shared account-block/checkout races require customer status rechecks within the shared transaction.
2. **Kanishk + Rahul:** ensure available-order queue and partner release behavior matches admin unassignment; coordinate OTP failure/reissue and document resubmission/reapproval. Partner claim should atomically check current account status and uncompleted work.
3. **Kanishk + Rahul:** make partner delivery status, cash collection, earnings and notifications atomic/idempotent. Existing delivery path updates order then financial records separately; failures can leave mismatches. Reconcile against test ledger, never guess missing amounts.
4. **Team:** adopt agreed deposit timing (target: debit on verified deposit versus legacy submit debit), pay formula including distance snapshots, cash caps/settlements, tips/refund policy, and deletion/redaction/retention. Do not silently change shared database contracts.
5. **Team:** verify branch conflicts and full UI integration. The integration-preview branch was observed diverged from main; the partner code changes shared routers, deps, design and main. Do not merge it blindly into main. Use a temporary joint integration branch and review the overlapping edits together.
6. **Security/production:** local demo is not internet-ready. Before deployment use HTTPS/secure cookies, narrowly configured origins, appropriately scoped database credentials, private files, secret rotation, storage lifecycle, robust logging/alerts and a security review. Do not run the developer db explorer or mongo-express publicly.

## 8. Git and pull request gate

Fetch and compare before opening a PR. At preparation time GitHub still reported `rahul/admin-completion` ahead of main by only one commit (dashboard); subsequent changes were known from Rahul's local test output. Confirm locally that all milestones have been committed and pushed. Stage only reviewed project files, not patch downloads, temporary files, `.env`, private uploads or secrets.

```powershell
git status --short
git fetch origin --prune
git log --oneline origin/main..HEAD
git diff --check
git diff --cached --stat
git diff --cached --name-only
```

After tests are green, commit and push `rahul/admin-completion`. Open a **draft PR** targeting main:
https://github.com/akashjhajharia123-ui/food-delivery-app/compare/main...rahul/admin-completion?expand=1

Suggested PR title: **feat(admin): complete Bitezy admin operations and security hardening**

Describe milestones, actual test output, database compatibility, changed admin response projections and the unresolved shared integration items. Ask Akash and Kanishk to review cross-role API changes and confirm the integration checklist. Do not merge main on Rahul's own authority. Final handover requires review and successful final tests, not just an open PR.

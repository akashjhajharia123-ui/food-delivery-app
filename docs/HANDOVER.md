# Bitezy developer handover

**16 December 2026 · Initial code reviewed at `e09ae06` · Public repository**

**17 December 2026 update.** Akash owns customer, Rahul owns admin and Kanishk owns delivery partner. Each handles their area from screens to tests. See the [team plan](ROADMAP.md#5-team-workflow-and-unresolved-choices) for branch updates since this audit.

Start with the [welcome screen](../README.md#customer-welcome-screen). The browser demo runs on its own. The server cannot start yet. See [known problems](#e-known-problems) before changing any database. This handover changes documentation only.

## A. Project summary

Bitezy is a three-person learning project. The minimum viable product (MVP) is the first useful version of a food ordering app. Budget is ₹0. Use simulated text messages (SMS), email and payments. Never use real customer information, card details or money.

| Role | Responsibility |
| --- | --- |
| Customer | Browse as a guest, sign in, order meals, track delivery, review and get help. |
| Delivery partner | After approval, claim ready orders, collect from one location and complete handover. |
| Admin | One admin manages meals, preparation, partner approvals, money records and support. |

Restaurant names are **labels on meals**. Different labels can share a cart and order. The admin sets one pickup address for future orders. Each order keeps its own copy.

The frontend is the screen the customer uses. The backend is the server that checks rules and reads or writes MongoDB. An API is the set of requests the screen can send to that server. A MongoDB collection holds related records called documents.

Read [customer flow](customer-flow.md) and [request OTP](request-otp.md) for the detailed plans. OTP means one-time password. The [earlier catalogue](../explorer/customer-api/index.html) lists 66 proposed operations, not 66 working APIs. Its [OpenAPI file](../explorer/customer-api/customer-v1.openapi.json) describes requests in a format development tools can read. Prefer the later decisions below when they differ.

## B. Decision log

Dates refer to the project chat, saved checklist or Git history. **By 16 December** means the decision was recorded by the handover date and its exact approval date is unknown. Do not infer earlier dates from Git. All five initial commits were imported or made on 16 December. Where the team gave no reason for a checklist vote, the vote itself sets scope. No extra motive is assumed.

### Data design and scope · by 16 December 2026

| Decision | Reason or consequence |
| --- | --- |
| Remove `restaurants`, separate restaurant menus, owner and kitchen accounts | One admin runs one catalogue and prepares a combined pickup. Search meals by name and category. Keep the source label on each meal and bill. |
| Remove `deals`, `coupons` and `coupon_uses` | Closing deals and coupon rules were explicitly dropped to keep the first checkout simpler. The later customer vote also declined both. |
| Remove `zones` | Avoid zone management in the MVP. The team declined restoring area restrictions. No maximum delivery distance was agreed. |
| Embed food and partner reviews in `orders` | Each review belongs to a delivered order. Keep one food review per order. A moderator can hide abusive content with a recorded reason. |
| Embed password recovery in `users` | Recovery already has an account. Use a single-use reset link, not a reset OTP. Keep the protected reset value and expiry on that user. Never put an automatic deletion timer on the entire user. |
| Store combos in `menu_items` | A combo is sold like a meal at a single price. Shared categories and cuisines stay separate so the admin can edit them centrally and order categories. |
| Embed refund or replacement decisions in `complaints` | One support case holds its outcome. Record actual wallet movements separately. Keep alert state with the affected record and use `notifications` for delivery. |
| Keep `wallet_transactions`, `cash_ledger` and `partner_earnings` separate | Customer balance, cash owed to the business and pay owed to the partner answer different questions. A proposed merger was never approved. Use integer paise for money. |
| Reintroduce `otp_codes` and add `rate_limits` | A new mobile visitor has no account yet. Separate temporary verification and rolling request counts avoid abandoned user documents and allow limits across phone numbers. Planned total is 18 collections. |

### Customer checklist · saved 8 December 2026

This summary covers the 67 [customer questions](../explorer/customer-review.html) and four [follow-ups](../explorer/customer-follow-ups.html). These are product choices. The raw local answers are excluded. They do not prove implementation.

| Area | Included | Declined or deferred |
| --- | --- | --- |
| Account and addresses | Profile editing, verified contact changes, password change, saved and default addresses, home address switcher, data download and account deletion requests | Real reset emails, dragging a map pin, area restrictions. The later vote restored downloads after the earlier no. |
| Discovery | Time and fee estimates, quick filters, remembered vegetarian mode, cuisine pages, portions, bestseller labels, clearing searches, spelling tolerance, Hindi and English dish aliases, nutrition and health filters, sold-out labels | Restaurant-name search and listings, restaurant favourites, Hindi interface, voice search, paid placement, personalised or AI suggestions |
| Meals and cart | Save favourite meals, sizes, options, add-ons, item notes, combos, allergy note, no cutlery and automatic cart merge | Minimum-spend discounts, combo suggestions, choosing which cart to keep, group cart links, shared payments |
| Checkout | Full cash on delivery (COD), full demo wallet or test UPI (India’s payment system), tips, scheduled orders, pickup with ready notice and hold time | Split payments, switching COD to UPI later, a separate customer pickup code |
| Recipients | Saved recipients, demo tracking messages, gift messages, hide prices for recipients or in host mode, prepaid leave-at-door choice | Unattended completion with GPS and a photo alone. The recipient must still provide the handover code. |
| Orders | Reorder, filter history by date or restaurant label, original bill and downloadable tax invoice, partner name and phone during active delivery, separate partner rating | Live map, lock-screen status, showing delivery proof photos, late-preparation cancellation exception, auto-cancellation alternatives |
| Support | Active-order help, in-app order chat with admin/preparation and partner, complaint and refund status, replacement, partner conduct reports and financial disputes up to 30 days | Separate support inbox with reopening, chatbot and human handoff |
| Extras | Demo inbox for verification and messages | Deal alerts, wallet top-ups, cashback, referrals, gift cards, paid memberships, marketing opt-in and theme switching |

### Operational rules · by 16 December 2026

- **Customer.** Login required to order. The server must recheck stock, options, quantities, fees and prices at checkout. Reject client-supplied totals. Allow cancellation until admin acceptance. Notify on status changes and show preparation estimate, pickup and delivery history. Accept ordinary complaints within two hours of delivery, with an optional photo. Keep this separate from the longer financial dispute window. Approved full or partial refunds go to the demo wallet, including eligible cash orders. Show reasons for rejection.
- **Admin.** Show pending orders, approvals, complaints and deposits. Manage categories, cuisine, meals, photos, options and stock without losing sold-out items. Set fees, default pickup, acceptance timeout, partner rates and cash limit centrally. Copy prices, options, addresses and quoted earnings onto each order to preserve history. Automatically cancel unaccepted orders at timeout. Allow admin cancellation with a reason before pickup. Notify affected users and return prepaid wallet funds once.
- **Partner.** Register with contact, password, vehicle and verification documents. Require approval. Give rejected applicants reasons and allow reapplication. Approved online partners choose ready orders. First successful claim wins. Show pickup, area, distance, pay and cash due before acceptance. Reveal precise customer details only during active delivery. Allow directions, multiple active deliveries, release or admin reassignment before pickup, and problem reporting. Going offline stops new work.
- **Handover.** Partner marks pickup and explicitly confirms exact cash received, zero for wallet orders. Require a separate delivery OTP, a private photo and a location within 200 metres of the delivery address. Five incorrect delivery codes pause handover and alert admin, who can issue a new code. This is separate from the mobile login block.
- **Reconciliation.** Track cash held and deposit references. Admin confirms deposits or flags mismatches. At the cash limit, block further COD claims only. Show completed deliveries, base pay, distance pay and tips. Keep accepted pay quotes when admin changes rates.
- **Oversight.** Record reasons for blocks, unblocks, manual wallet changes and moderation. Admin resolves partner issues, notifies partners and checks open orders and refunds before deleting an account. Keep an action history for review. These rules make exceptions traceable.

### Authentication and API decisions · by 16 December 2026

- Keep both email/password and mobile OTP for customers. Email-only access excludes mobile-only customers. Mobile-only access removes the linked email alternative. Verify an added email by link and a new phone by code. A delivery contact alone never grants sign-in. Reject linking an identifier already used by another account. No automatic account merging. Keep account existence private until verification. New mobile users confirm their name before account creation.
- For the ₹0 demo use random codes and the restricted dummy inbox. Reject fixed codes and real SMS fees. The browser walkthrough is temporary. Use the [OTP specification](request-otp.md) for limits and timings. Require a browser-generated UUID (a random identifier). Retry creation once if absent or malformed, then show a friendly error. Reject the weaker missing-ID fallback. A browser ID can be reset, so also enforce phone and network limits. Defer CAPTCHA, a human check, during local development.
- Use a rolling hour instead of resetting on the clock hour to avoid a burst at the boundary. Declined device-only limits because multiple devices could target one number. During cooldown show the wait without consuming sends. A sending limit allows verification of an existing valid code. Blocks never restart from rejected requests.
- **Latest resend rule wins.** Issue a fresh code and five minutes per deliberate resend. Keeping the old expiry penalised delayed messages. Extending the same code prolonged its lifetime. A hybrid threshold was too complicated. Automatic retries reuse the request identifier to avoid duplicate SMS. Phone plus server-selected purpose identifies the active challenge. A separate verification ID was declined.
- On confirmed delivery failure, invalidate the failed code, allow retry after ten seconds and do not count it as sent. Keep separate abuse protection. Store each successful simulated SMS for 24 hours to debug duplication without permanent history. Keep limits until all restrictions expire. Never log full phone numbers or codes.
- Plan one shared customer API, then admin and partner APIs. Work from customer actions instead of assigning one API per collection. Use the 15 fields from the planning exercise — name, path, method, purpose, access, input, validation, business rules, database work, success, errors, security, additional actions, retry behaviour and tests. Use manual checks and automated tests.
- GET reads, POST starts an action, PUT replaces a complete record, PATCH edits permitted fields and DELETE removes a resource. Deleting an already absent item from the caller’s cart should succeed. Protect order and payment retries against duplicates. Never let a profile update edit roles, balances or internal account flags.
- One home request plus separate browsing requests reduces initial calls without downloading everything. Wait for the first cart item before creating a guest cart. Persist it seven days from the last edit. Merge identical lines to avoid duplicate rows. Keep guest searches separate for privacy. Search after two characters and a 300 ms pause to reduce requests. Exact matches precede related ones within availability groups. Show unavailable meals last with ordering disabled. Defer ratings and preparation speed in ranking until there is reliable meal-level data.

### Interface and collaboration · 16 December 2026

- **MealLane → Bitezy** in `e09ae06`. MealLane was a placeholder. The team chose the shorter, playful name. Brand availability has not been checked.
- **Update (login screens branch):** redesigned to curry-leaf green `#1e5b46` on `#eef1ec` with one turmeric accent `#f0b23a`, Anek Latin (wide) for headings and Inter for text. The old look below is kept for history.
- Earlier look was warm cream with tomato red and food photography. Dark orange and green illustration directions were alternatives. The implementation uses cream `#fffbf3`, red `#d93618`, Bricolage Grotesque for the wordmark and headings and Inter for controls and body text. Fonts are bundled. See [styles](../frontend/app/globals.css).
- On desktop, the layout places the meal photos on the left and a pizza illustration with entry buttons on the right. At 760 pixels or narrower the photo moves above the controls. Mobile is primary, email secondary and guest browsing visible. Keep the demo explanation visible while credentials are simulated. The welcome screen came first so the team could see the customer experience while planning the APIs.
- The team chose a public GitHub learning repo so reviewers can see progress. Leave credentials, customer data and local exports out. The team wants gradual explanations, small reviewed steps and regular commits. A Git commit is a saved project change.

## C. What works right now

Checks on the original Mac, 16 December 2026. **Everything outside the tested items below is draft, not run.** A successful page load does not test any API operation.

| Command or check | Observed result |
| --- | --- |
| `cd frontend`, then `npm install --prefer-offline --no-audit --no-fund` and the project font and Playwright installs | Dependencies installed locally. A fresh clone with `npm ci` was not tested. |
| `npm run build`, `npm run typecheck`, `npm run start` inside frontend | Production build and type checks passed. Local preview started. Next.js ignored the unrelated parent lockfile. Type checking passed again at handover. |
| `npm test` with that server running and Google Chrome installed | 4 passed, 0 failed, including handover rerun. Playwright, a browser test tool, checked widths 1440, 390, 320 and 820 pixels. It exercised the carousel, help dialog, guest search and clear, email preview, incorrect and correct demo codes and return to welcome. |
| `docker compose up -d` then `docker compose ps -a` | Partial start. MongoDB healthy, explorer and Mongo Express running. Key setup helper exited successfully. API container created but stopped before launch because port 8000 was occupied. |
| `docker compose exec -T mongo mongod --version` and a read-only database shell check | MongoDB 7.0.48. Verified group name `rs0` and 16 live collection names. No records, active validation rules or live indexes were audited. |
| `curl -fsS -o /dev/null -w '%{http_code}'` followed by each local page URL | HTTP 200 (success) on port 3000 and on port 8082 at `/`, `/customer-api/` and `/customer-api/customer-v1.openapi.json`. An earlier temporary static server also served these three explorer paths. |
| Direct Uvicorn and isolated Docker API commands in D | Both failed to import `app.main`. No successful backend request. |
| Earlier source checks | Python sources compiled as text, API JSON parsed and local documentation paths were checked. These checks cannot confirm database or API behaviour. |

Verified collection names in `food_delivery` are `users`, `menu_items`, `cuisines`, `categories`, `carts`, `orders`, `wallet_transactions`, `cash_ledger`, `partner_earnings`, `complaints`, `notifications`, `fake_outbox`, `settings`, `audit_logs`, `data_requests` and `files`.

**Draft, not run** — real sign-in, account linking, OTP limits and retries, database migrations, seed data creation, API permissions, persistent carts, live search, checkout, payment, delivery, refunds, admin and partner workflows, and full browser-to-database tests. The local demo code and fixed email identity prove no ownership.

## D. How to run locally

Observed on Apple Silicon (arm64), macOS 26.6.2, Python 3.14.10, Node.js 26.5.0, npm 11.17.0, Docker client and engine 29.9.3, Docker Compose 5.7.1. The host Uvicorn 0.40.0 uses a different Python, 3.14.6. The Docker setup specifies Python 3.12 and MongoDB 7. Docker Compose runs the services described in [docker-compose.yml](../docker-compose.yml). Uvicorn runs the FastAPI web server.

Start in a new directory outside other Git projects. Each command block below assumes the repository root unless stated otherwise.

```sh
git clone https://github.com/akashjhajharia123-ui/food-delivery-app.git
cd food-delivery-app
```

### Terms used in the setup

A port is a numbered connection on the machine. A container runs one service in an isolated environment. A Docker volume keeps data between container restarts. A schema describes permitted database fields. A validator checks those rules. An index speeds up lookups and can prevent duplicates. A browser cookie is a small value the browser saves and sends back to the server. A token is temporary proof of a prior action such as signing in.

### Browser demo only

No database or environment file is needed. Install Node.js and Google Chrome for browser tests.

```sh
cd frontend
npm ci
npm run typecheck
npm run build
npm run start
```

Open [Bitezy](http://127.0.0.1:3000/). In a second terminal run `cd frontend` and `npm test`. For live editing, stop the preview with Ctrl+C and use `npm run dev` instead. Only the production preview was tested.

### Environment and database

Start Docker Desktop. For a new checkout, create a private local settings file once.

```sh
cp -n .env.example .env
```

Replace placeholders locally before starting services. Do not overwrite an existing installation’s credentials. Match the host connection details to the MongoDB login. Compose builds its own internal connection for the API. Use separate local credentials per developer. Never publish this file, its contents, database backups or a fully expanded Compose configuration.

Environment variable names only:

- `MONGO_URL`, `DB_NAME`, `MONGO_ROOT_USERNAME`, `MONGO_ROOT_PASSWORD`
- `MONGO_EXPRESS_USERNAME`, `MONGO_EXPRESS_PASSWORD`
- `JWT_SECRET`, `JWT_EXPIRE_MINUTES`, `COOKIE_SECURE`
- `ADMIN_EMAIL`, `ADMIN_PASSWORD`, `SEED_DEMO_USERS`

```sh
docker compose up -d mongo explorer mongo-express
docker compose ps -a
```

The helper prepares MongoDB’s internal key file. MongoDB uses a single-member replica set, a database group that allows related writes to succeed or fail together. Wait for healthy status. No working sample-data loader has been confirmed.

| Local port | Use |
| --- | --- |
| 27017 | MongoDB |
| 8081 | [Mongo Express](http://127.0.0.1:8081/), a database management page using its own local login |
| 8082 | [Example explorer](http://127.0.0.1:8082/) and [API catalogue](http://127.0.0.1:8082/customer-api/), independent of live records |
| 3000 | Customer demo |
| 8000 | Planned FastAPI service, currently blocked |

For a read-only explorer without Docker, use `python3 -m http.server 8082 --bind 127.0.0.1 --directory explorer` with port 8082 free. This mode cannot save survey responses. Port 8083 was only suggested for a future inbox. No separate inbox server exists.

### Backend startup commands and current failures

**These reproduce the setup. There is no working backend startup yet.** Check the port before attempting the full stack.

```sh
docker ps --filter publish=8000
docker compose up -d
docker compose ps -a
docker compose logs --tail 30 api
```

On the original Mac, another project named `notes-api` owns the port. Docker reported `Bind for 0.0.0.0:8000 failed: port is already allocated`. Do not stop that project without its owner’s agreement. To check the import without binding a host port, after MongoDB starts, use:

```sh
docker compose run --rm --no-deps -e PYTHONDONTWRITEBYTECODE=1 api
```

The direct host test used the installed Uvicorn from the backend directory:

```sh
cd backend
PYTHONDONTWRITEBYTECODE=1 uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Both isolated and host runs returned exactly:

```text
ERROR:    Error loading ASGI app. Could not import module "app.main".
```

For a future fresh host setup, after restoring the entry point and choosing a free port, run from the repository root. This setup is **draft, not run**. A virtual environment keeps Python packages separate. The explicit environment file matters because the app otherwise looks in the working directory.

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r backend/requirements.txt
.venv/bin/python -m uvicorn app.main:app --app-dir backend --env-file .env --host 127.0.0.1 --port 8001
```

Port 8001 is an example alternative for a future host run. It is not configured in Compose.

## E. Known problems

> **Update (Step 1, branch `claude/step1-foundation`):** items 1 (startup file, sample data, tests), 2 (`otp_codes` retirement), 6 (guest access, `/api/v1`, response shape) and 7 (deals and coupons) are fixed. The admin can now update `default_pickup_address`. Search no longer writes history on reads. The remaining items are still open.

These findings come from the startup checks and code review. Backend behaviour below is **draft, not run** unless specifically observed above.

1. **Startup.** [Dockerfile](../backend/Dockerfile) expects `backend/app/main.py` and an application named `app`. That file is missing. The port collision is a separate problem. A sample-data loader and backend test suite are missing too. The setting for demo users alone will not create them.
2. **Database setup can drop collections.** In [indexes.py](../backend/app/db/indexes.py), `RETIRED` still includes `otp_codes`. Setup stops for populated retired collections and can drop empty ones. Review the list and prepare a migration (safe conversion of existing records) before running setup. Never run it against a shared database as a first step.
3. **Mobile-only users fail.** [design.py](../backend/app/db/design.py) requires email and a protected password value. [deps.py](../backend/app/core/deps.py) assumes every user has email. There is no unique login phone rule, no `phone_verified_at` field and no corresponding checkout check. Make uniqueness apply only to present login identifiers. Keep delivery contacts separate. Changing definitions alone will not replace existing MongoDB indexes (lookup and uniqueness rules).
4. **Authentication.** Login currently expects email and password. Mobile verification, secure linking and the planned flow for pending email verification are missing. The login proof stored in a browser cookie defaults to seven days. The admin code field exists but login does not enforce it. [secure_fields.py](../backend/app/core/secure_fields.py) derives message encryption from the login signing secret. Separate those duties before real use.
5. **Timers and inbox.** The source gives all fake messages seven days instead of 24 hours for OTPs. TTL means automatic deletion of a whole document after a time limit. The signed-in inbox looks up email, so a new mobile visitor cannot use it. The browser sample inbox bypasses the server entirely.
6. **Guest access and API shape.** [routers.py](../backend/app/routers.py) protects home, meals and search with a customer login requirement. Guests would receive HTTP 401 (sign-in needed). There is no mounted `/api/v1` prefix or consistent success/error format. Use `success`, `message`, `data` for success and `success`, `error_code`, `message` with optional `retry_after` for errors.
7. **Old features.** Remove `DealInput`, `create_deal`, home deal reads, coupon catalogue permissions, `coupon_code`, discount calculation and coupon-use writes from [schemas.py](../backend/app/schemas.py) and routes. No new collection should be created to rescue an obsolete route.
8. **Search and carts.** Search writes on every GET, keeps up to ten entries against a five-entry validator, and hides sold-out items. The login merge concatenates lists. The basic cart read always assumes a guest. A separate current-cart route behaves differently. The seven-day deletion index currently covers customer carts too. Guest ID lifetime and cart edits need to stay in sync.
9. **Order and delivery.** Admin settings cannot update the pickup field required for checkout. Timeout field names disagree. The bill code allows partial wallet input despite the full-payment rule. Packaging and distance pricing are incomplete. Test UPI is missing. Delivery photo is optional and marked non-private in the draft, location checks depend on available coordinates, and cash confirmation and quoted earnings need implementation. Delivery, cash and earnings writes can finish separately. Test recovery from partial failures.
10. **Remaining gaps.** The demo only filters three local examples. Customer account export was approved later but the database only describes deletion requests. Admin and partner screens, remaining customer journeys, real API connections and tests are outstanding. The demo OTP has none of the planned server-side protections.

## F. Open questions

All items here are **not decided**. Recommendations are not approvals.

- Is a distance cap needed in a later version? No geographic restriction is currently approved. The delivery handover radius is unrelated.
- Keep the seven-day login cookie or use shorter sign-ins with renewal and per-device logout? Is the current ten-character email password minimum final? Do admins require a second code? Partner and admin mobile sign-in has not been approved. Clarify whether adding a login method requires confirming the existing one again.
- After mobile verification, how should the server remember the phone until name confirmation? Suggested option A is a signed single-use proof valid for ten minutes in an HttpOnly cookie (browser scripts cannot read it). Record consumption on the server to prevent reuse. This is a proposal. Do not create a permanent user before confirmation.
- Decide where to store retry results and how to count simultaneous requests only once. Decide exact error status numbers, how to secure the pre-login demo inbox and how to handle repeated failed message delivery.
- Can shoppers select several values inside one filter? Different filter types can already be combined by design. Exact ranking weights, price scaling and ties remain open. The 60/25/15 split is proposed only.
- Confirm delivery partner checklist additions. No saved second-round partner answers were found. Decide how to store export and chat records, and how the hold period and scheduled orders work.
- Choose the permanent local API port, reviewers and merge conditions. The README suggests a branch per feature and pull requests (requests to review changes). The original import went directly to main. GitHub reported no protection on main during this audit.

## G. Proposed development order

1. Repair startup and port mapping. Connect MongoDB on launch, close it cleanly, mount the versioned routes, standardise responses and open only safe guest browsing. Remove old deals and coupons. Fix the retired list before setup. Add sample records and pytest (automated Python tests) against a disposable test database.
2. Prepare and test mobile-compatible user records, verified phone uniqueness, optional email uniqueness, verification dates and the two planned collections. Check existing records before changing rules. Correct timers and separate inbox encryption from login signing.
3. Implement `POST /api/v1/auth/otp/request` against the agreed specification. Test timing boundaries, simultaneous clicks, privacy and delivery failures.
4. Implement `POST /api/v1/auth/otp/verify` and confirmed new-user registration after resolving the temporary proof question. Test linked accounts and duplicate prevention.
5. Add a shared frontend request helper, proposed as `frontend/lib/api.ts`. Replace the simulated mobile screens with real server requests. Preserve the design. Continue email, guest browsing, checkout, support, admin and partner work in small reviewed steps.
6. Run end-to-end checks from browser through database. Update the API catalogue, explorer and documentation as each step lands. Include tests and a clear commit with each step. One giant final test pass would hide where errors began.

## H. Outside this repository

- The original Mac has this checkout inside an unrelated Awaaz2Action repo, in its `food-app/` directory. That parent still sees an untracked nested directory. No parent files were edited during this handover. Clone Bitezy separately on another machine. The local branch `codex/initial-import` tracks GitHub `main`. Its push setting and author email are local to this checkout.
- GitHub visibility changed from private to public by request. Two teammate write invitations were issued. Acceptance was not verified for this handover. Never use a public repository to share credentials.
- Docker Desktop keeps named volumes for MongoDB data and its internal key outside Git. Compose created or reused the food app containers and network. The failed API container remained in Created state during the audit. The unrelated notes service was left alone. Removing volumes can erase local data.
- The preview was started on the Mac. Browser tests used installed Chrome. Temporary screenshots and photo previews were written under the system temporary directory, including `/tmp/bitezy-preview/`, `/tmp/welcome-*.png`, `/tmp/food-photo-previews.png` and an alternate food image. These are unnecessary for a new clone.
- No project-specific global install or global configuration change was recorded. GitHub CLI, Docker, Python, Uvicorn, Chrome and Node were already available when checked. System-wide history before the project is unverified. npm installed project packages inside `frontend/` and may have populated its normal user cache.
- Inside the checkout but outside Git are local credentials, saved checklist answers, exported HTML/PDF copies, dependencies and build caches. Source pages and the decision summary are tracked. The original planning chat, spreadsheets and sample archive were reference material, not startup dependencies.

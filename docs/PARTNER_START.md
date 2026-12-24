# Bitezy partner app · First working feature

A delivery partner can sign in, go online, see privacy-filtered ready orders, reserve one and release it before pickup. Use fictional information only.

For new and returning applicants, follow the [Day 2 registration guide](PARTNER_DAY2.md).

## How the feature works

1. The page in `partner-frontend/app/page.tsx` collects the partner's email and password. Next.js forwards these to the existing FastAPI login. Only an approved partner gets a partner session. The local Next.js route keeps a separate browser cookie so customer and admin sessions stay separate.
2. Go online asks the browser for a fresh location. FastAPI checks the coordinates, then saves the point in longitude, latitude order in the existing user document. Turning sharing off removes the point and pauses offers. Going offline also stops sharing in the app. An existing assignment remains visible.
3. The backend selects unassigned ready orders, starting with the earliest ready time. It returns up to 50 previews with the pickup line, item count, payment, cash due and any existing pay quote. It leaves out customer information and verification data. Cash held plus the new amount due must fit the configured limit. Prepaid wallet orders are still eligible at the limit.
4. When a rider taps Accept order, the app samples location again. MongoDB runs the reservation as a transaction, a group of changes that either all succeed or all fail. Updating the rider record serializes competing requests from that rider. Updating the order only while it remains unassigned protects against two different riders taking it. The order stays ready and gains a partner ID.
5. Release order requires a reason. The backend checks ownership and pickup status. It saves the reason to the audit log and clears the assignment together. Customer-facing order history contains the event without the private reason.

## Run the partner frontend

Start the existing local FastAPI service and MongoDB replica set following the root README. A replica set is the MongoDB configuration needed for the multi-record transaction. Use a test account that is already approved. The browser fixture below can create one on a disposable database.

From the project root in PowerShell, run

```powershell
Set-Location partner-frontend
npm ci
npm run dev
```

Visit http://127.0.0.1:3002. If your local API uses port 8002, set `$env:BITEZY_API_URL = "http://127.0.0.1:8002/api/v1"` in the frontend terminal before starting Next.js. The default is port 8001. The frontend server forwards only the listed operations to FastAPI, so the shared browser origin settings do not need editing.

## Test with a disposable database

Use an isolated MongoDB replica set on 127.0.0.1. Never use a shared database for the test suite. From the backend directory, use a Python virtual environment and install both requirements files. The repository's pytest fixture drops food_delivery_test. The partner browser fixture requires an empty bitezy_partner_browser_test and refuses other names. It creates a fictional approved rider and one order. It never clears existing records.

In one PowerShell terminal from the project root, after setting TEST_MONGO_URL to the disposable replica set connection string, run

```powershell
Set-Location backend
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt -r requirements-dev.txt
.\.venv\Scripts\python.exe -m pytest -q
$env:MONGO_URL = $env:TEST_MONGO_URL
$env:DB_NAME = "bitezy_partner_browser_test"
$env:JWT_SECRET = [guid]::NewGuid().ToString("N") + [guid]::NewGuid().ToString("N")
$env:PARTNER_TEST_EMAIL = "rider@example.com"
$env:PARTNER_TEST_PASSWORD = [guid]::NewGuid().ToString("N")
.\.venv\Scripts\python.exe -m tests.partner_browser_fixture
$api = Start-Process .\.venv\Scripts\python.exe -ArgumentList "-m","uvicorn","app.main:app","--port","8001" -PassThru
Set-Location ..\partner-frontend
npm ci
npx playwright install chromium
npm run typecheck
npm run build
$web = Start-Process npm.cmd -ArgumentList "start" -PassThru
# Wait for both servers to be ready before running the test.
npm test
```

Stop any other app on the same ports before starting this test. The browser test uses the temporary credentials inherited from the terminal. CHROMIUM_PATH may point to an existing Chromium executable. Use a new disposable database instance for a fresh fixture. Stop the two test servers when done.

## Checks and limits

On Linux with Python 3.12, MongoDB 7.0.48, Node 24 and headless Chromium, 33 backend tests passed. The Next.js build, TypeScript check and both browser journeys passed. Browser tests cover a simulated location, order acceptance, pausing, offline display, release, sign-out, theme persistence and width checks at 320, 390 and 1024 pixels. Windows setup commands have not been run here.

This first feature samples coordinates at specific actions. It does not constantly track GPS or prove that a submitted location is genuine. The backend uses the last shared location until cleared. If the tab is closed, a location may remain saved. On network loss, the open page retains its current summary in memory. Reloading offline is outside this milestone.

The shared checkout does not yet supply a safe delivery area or a reliable earnings quote. Agree on area, distance, rates and quote timing with Akash and Rahul before enabling those fields and additional sort modes. The shared seed still uses ₹25 and ₹6/km. The agreed partner plan uses ₹30, ₹5/km and a ₹10 peak bonus. No rates were changed.

Mobile login, contact verification, document-level approval, pickup, navigation, on-demand OTP, private delivery proof, financial settlement, support and notifications are follow-up work. The old pickup and delivery endpoints still have the earlier OTP, GPS and photo behavior. The new interface does not call them. Day 2 adds two optional fields to the partner data definition. The customer and admin flows are unchanged.

## Register a pending partner

In the local FastAPI docs, use POST /api/v1/auth/register with name, email, a test password of at least 10 characters, and role partner. Expect HTTP 201, pending status and online false. Incomplete vehicle data is omitted because the validator requires type and number whenever vehicle is present. The account has no approval or delivery privileges. Duplicate email returns 409. The admin approval rules for vehicle details still need team coordination.

## Next session

**Checkpoint on 19 December 2026.** Branch `feature/partner-registration` builds on `780dbef`, which includes the merged admin portal. Commit `4ba3011` added the partner dashboard, availability and order reservations. Commit `d92c254` fixed registration by omitting incomplete vehicle data. The Windows walkthrough used a local API on 8002 and MongoDB on host port 27018. Swagger returned HTTP 201 for a fictional partner. The new pending record was visible in Compass. No credentials or local overrides belong in Git.

**Next task for Kanishk.** Review the saved application and private document links with Rahul. Agree on how to display incomplete applications separately from submissions, decide when a licence is needed, and coordinate approval with the new vehicle field. Keep the pending test account. Do not manually activate it.

| Owner | Decisions to settle before integration |
| --- | --- |
| Rahul and Kanishk | The admin approval check requires vehicle type and number. The partner design asks only whether a vehicle is available. Agree how to determine licence requirements, review individual documents, record rejection reasons and support replacements. |
| Akash and Kanishk | Agree on verified phone and email linking, permissions for pending accounts, the safe delivery area shown before claiming, and how the recipient receives the delivery code. |
| All three | Agree on a single active assignment, distance and pay quotes, on-demand delivery codes, private proof access and the effect of unconfirmed deposits on COD eligibility. |

### Current boundaries

- **Implemented** — email login for approved partners, availability, current-day totals, safe order previews, COD limit checks, one active assignment, first successful claim, and release with an audit reason. No separate user or order collections.
- **Handover planned** — send the code on request at the door. No delivery GPS radius or timer. Three resends with a 30-second gap, a fresh code per resend and admin help after five failed attempts. Use live camera proof and swipe confirmation for cash. Existing pickup and delivery routes still follow earlier rules.
- **Money planned** — use the agreed rate once shared pricing is settled, preserve the accepted quote and avoid duplicate cash and earnings records. Pending deposits should reduce outstanding cash only after admin confirmation. Payouts are simulated weekly.
- **Later screens** — directions links, active-order calling, rolling seven-day partner history, notifications, general support, issue reporting, account requests and average rating. Keep historical records in the shared database.

### Review checklist

1. Run the backend tests against an isolated replica set, then the partner browser test using the disposable fixture above.
2. Confirm two riders cannot claim one order and one rider cannot claim two. Test an order at the cash limit, one above it and a prepaid order.
3. Verify no recipient details appear before acceptance and release reasons stay in the audit log.
4. Confirm pending registration works without vehicle fields and does not grant access to delivery work.

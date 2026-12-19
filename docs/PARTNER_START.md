# Bitezy partner app · First working feature

A delivery partner can sign in, go online, see privacy-filtered ready orders, reserve one and release it before pickup. Use fictional information only.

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

On Linux with Python 3.12, MongoDB 7.0.48, Node 24 and headless Chromium, 28 backend tests passed. The Next.js build, TypeScript check and browser journey passed. Browser tests cover a simulated location, order acceptance, pausing, offline display, release, sign-out, theme persistence and width checks at 320, 390 and 1024 pixels. Windows setup commands have not been run here.

This first feature samples coordinates at specific actions. It does not constantly track GPS or prove that a submitted location is genuine. The backend uses the last shared location until cleared. If the tab is closed, a location may remain saved. On network loss, the open page retains its current summary in memory. Reloading offline is outside this milestone.

The shared checkout does not yet supply a safe delivery area or a reliable earnings quote. Agree on area, distance, rates and quote timing with Akash and Rahul before enabling those fields and additional sort modes. The shared seed still uses ₹25 and ₹6/km. The agreed partner plan uses ₹30, ₹5/km and a ₹10 peak bonus. No rates were changed.

Registration, mobile login, pending access, document-level approval, pickup, navigation, on-demand OTP, private delivery proof, financial settlement, support and notifications are follow-up work. The old pickup and delivery endpoints still have the earlier OTP, GPS and photo behavior. The new interface does not call them. No shared schema, customer or admin code was changed.

## Register a pending partner

In the local FastAPI docs, use POST /api/v1/auth/register with name, email, a test password of at least 10 characters, and role partner. Expect HTTP 201, pending status and online false. Incomplete vehicle data is omitted because the validator requires type and number whenever vehicle is present. The account has no approval or delivery privileges. Duplicate email returns 409. The admin approval rules for vehicle details still need team coordination.

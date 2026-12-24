# Bitezy · Food delivery MVP

We’re building one food ordering app for customers, delivery partners and an admin. Customers search for meals and can combine items from different restaurant labels in one order. The admin manages the catalogue and prepares the whole order at a single pickup location.

**New developer?** Start with the [handover](docs/HANDOVER.md) for the decision log, tested commands, known failures and next steps.

See the [progress and roadmap](docs/ROADMAP.md) for completed work, the next 22 steps and a walkthrough for all three roles.

## Delivery partner milestone · 20 December 2026

Kanishk's [partner setup and handover](docs/PARTNER_START.md) covers the separate Next.js application on port 3002, FastAPI routes and disposable test setup. Start in [partner-frontend](partner-frontend/) for screens and [partner_availability.py](backend/app/partner_availability.py) for the order rules.

Approved test partners can sign in by email, share location, go online, see ready orders without customer details, reserve one order and release it with a reason before pickup. The dashboard shows recorded earnings, deliveries today and cash held. Registration through the API creates a pending, offline account. Approval still requires the existing admin workflow.

New applicants can now open [Apply](http://127.0.0.1:3002/apply), save their details, resume by email, submit sample documents and check pending or rejected status. See the [onboarding walkthrough](docs/PARTNER_DAY2.md). Final admin approval of the simplified vehicle record still requires coordination. The [handover](docs/PARTNER_START.md#next-session) lists the decisions to agree with Akash and Rahul before changing shared data or permissions. Older plans describing multiple simultaneous deliveries and a 200 m handover check differ from the current partner design.

## Customer welcome screen

![Bitezy welcome screen with mobile, email and guest entry points](docs/welcome.png)

To run the [Next.js frontend](frontend/), install Node.js and npm, then run these commands from the project root.

```sh
cd frontend
npm ci
npm run build
npm run start
```

Open [the welcome screen](http://127.0.0.1:3000/). By default, the frontend runs on its own. Enable connected customer login below to use FastAPI and MongoDB.

- **Mobile** accepts a sample Indian phone number. Request a code and read it in the **Demo inbox**. New customers can save their name or choose **Skip for now**. Connected mode saves the name in MongoDB. The order API requires a name before accepting an order. The checkout screen is still pending.
- **Email** lets you try registration, verification, login and password recovery with test data.
- **Guest** opens the catalogue without login.

### Connected customer login

Use fictional emails and phone numbers only. Anyone who can use this demo can request a reset link for a demo customer. Anyone with access to the local demo can request a code for a test number. This does not verify ownership of a real phone. Keep the demo private and never enable this inbox on a public server.

1. Follow the backend setup below. In the project .env set DEMO_SMS_ENABLED=true and supply a separate random OTP_SECRET. Recreate the API after configuration changes with `docker compose up -d --no-deps api`. Run `docker compose exec api python -m app.db.indexes` to apply the 18 collection definitions.
2. Set NEXT_PUBLIC_MOBILE_API=true in frontend/.env.local and rebuild and restart the frontend. Use http://127.0.0.1:3000 so the browser and API use the same host. The default API is http://127.0.0.1:8001/api/v1.
3. Request a code, open Demo inbox in that browser and enter the six digits. A signed browser cookie limits the inbox to the latest active request. The login session lasts seven days by default. Refreshing returns you to the menu. Sign out to end the browser session.

4. For email signup, choose Use email instead, then Create account. Open Demo inbox in the same browser to verify within 24 hours. Re-registering an unfinished account replaces the pending link. Existing active credentials stay unchanged. Passwords need at least eight characters, must fit in 72 UTF-8 bytes and cannot be on the demo common-password list.
5. Forgot password issues a single-use customer reset link for 15 minutes. Only the newest link works. Resetting creates a new session and invalidates previous sessions. Email and SMS delivery are simulated. The two configuration flags above enable both customer login methods.

Connected mode reads the MongoDB catalogue for guests and customers. Search supports multiple words, category browsing, vegetarian filtering and price sorting. Use Add to build a cart and Cart to review its meal subtotal or clear it. Guest cart transfer and checkout remain pending. Run node --test tests/catalogue.test.mjs from frontend against the local seeded app. For a browser-only walkthrough set NEXT_PUBLIC_MOBILE_API=false and rebuild.

### Check the frontend

The 24 checks in `npm test` use the browser-only mode. Run them from frontend with Chrome installed and the browser-only server running. For connected checks, point a separate frontend build at a disposable test API using NEXT_PUBLIC_API_URL and enable the demo inbox. Set MOBILE_TEST_URL to that frontend URL and run `node --test tests/*-api.test.mjs`. This creates three test customers and checks email recovery, name saving, skipping, session restoration, inbox isolation and sign-out.

## Review the project

| Area | What’s here |
| --- | --- |
| [Customer decisions](docs/customer-flow.md) | Current plan for sign-in, guest carts, search and filters |
| [Mobile OTP request](docs/request-otp.md) | Request and response examples, limits, database changes and test cases |
| [Database explorer](explorer/index.html) | Interactive reference for 18 collections with example documents |
| [Customer API catalogue](explorer/customer-api/index.html) | Earlier draft covering 66 proposed operations, also available as [OpenAPI JSON](explorer/customer-api/customer-v1.openapi.json) |
| [Backend](backend/app/routers.py) | Draft FastAPI routes for account, customer, partner and admin operations |
| [Database definitions](backend/app/db) | MongoDB connection, collection rules and indexes |

## Run the explorer locally

From the repository directory, run the following with Python 3 installed.

```sh
python3 -m http.server 8082 --bind 127.0.0.1 --directory explorer
```

Open the [MongoDB explorer](http://127.0.0.1:8082/) or [customer API catalogue](http://127.0.0.1:8082/customer-api/). Press Ctrl+C to stop the server. Both pages use sample data. This preview serves static files only. Saving feature review answers requires the separate explorer service.

## Development status

The team foundation combines the backend startup work and redesigned login screens. The budget is ₹0. Use simulated messages and payments.

- **Backend starts.** `backend/app/main.py` exists. Every route lives under `/api/v1`. Replies use one shape: `{"success": true, "message", "data"}` or `{"success": false, "error_code", "message", "retry_after"?}`. Interactive API docs open at `/docs`.
- **Guests can browse.** `/api/v1/customer/home`, `/customer/meals` and `/customer/search` work without signing in. Search shows sold-out meals at the bottom and no longer saves history on every read.
- **Old features removed.** Deal and coupon code is gone. `otp_codes` is no longer marked for retirement, so setup keeps it.
- **Sample data.** `python -m app.db.seed` loads a pickup address, fees, 6 categories, 5 cuisines and 10 meals (one combo, one sold out). Safe to run many times.
- **Tests.** Backend tests run against a separate `food_delivery_test` database.
- **Mobile login.** The database supports phone-only customers. The [OTP request and verification endpoints](docs/request-otp.md) use MongoDB and issue a seven-day login cookie by default. Set a separate random OTP_SECRET of at least 32 characters in your local .env. The explorer shows all 18 collections using illustrative data.
- **Still pending.** Guest cart transfer, account linking and checkout screens. Other backend routes are drafts, not run end to end.

## Run the backend

The API listens on `127.0.0.1:8001` on your Mac (`API_PORT` in `.env`), because port 8000 is often used by other projects.

```sh
cp .env.example .env              # then replace every placeholder value
docker compose up -d mongo api    # MongoDB + FastAPI
docker compose exec api python -m app.db.indexes   # collections, rules and indexes
docker compose exec api python -m app.db.seed      # sample data and admin
```

Open <http://127.0.0.1:8001/api/v1/health> or the API docs at <http://127.0.0.1:8001/docs>.

## Run the backend tests

Tests need a MongoDB replica set. They use the `food_delivery_test` database and delete it before each test.

```sh
cd backend
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt -r requirements-dev.txt
TEST_MONGO_URL="mongodb://<user>:<password>@localhost:27017/?directConnection=true&replicaSet=rs0&authSource=admin" pytest
```

## Working together

**Team ownership agreed on 17 December 2026.** Each owner handles screens, backend APIs, database interactions, tests and documentation for their area.

| Owner | Area | Responsibilities |
| --- | --- | --- |
| Akash | Customer | Sign-in, discovery, cart, checkout, payments, tracking, reviews and support |
| Rahul | Admin | Dashboard, catalogue, settings, preparation, partner approval, complaints, refunds and deposits |
| Kanishk | Delivery partner | Registration, availability, claiming orders, pickup, handover, earnings and cash deposits |

See the [team plan](docs/ROADMAP.md#5-team-workflow-and-unresolved-choices) for shared decisions and suggested starting tasks.

Use [commit history](https://github.com/akashjhajharia123-ui/food-delivery-app/commits/main/) to review progress. The suggested process is a branch per feature, tests with each change and a pull request for review. Reviewers and merge rules are still open.

Keep local configuration in `.env`. The [example](.env.example) contains placeholders. Each developer should use their own local values. The repository excludes local credentials, review answers, uploads and generated exports.

## Photo credits

The featured meal photos are bundled locally under the [Unsplash License](https://unsplash.com/license). The menu names, restaurant labels and prices are illustrative.

- [Margherita pizza by Hameen Reynolds](https://unsplash.com/photos/margherita-pizza-slice-with-fresh-basil-j5cNKJSio5w)
- [Chicken biryani by Mario Raj](https://unsplash.com/photos/a-white-bowl-filled-with-rice-and-meat-ysmeQt1dzcw)
- [Cheeseburger by Adam Bartoszewicz](https://unsplash.com/photos/a-cheeseburger-with-a-sesame-seed-bun-vdkyWisomns)

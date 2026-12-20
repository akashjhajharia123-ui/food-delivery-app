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

Open [the welcome screen](http://127.0.0.1:3000/). The prototype runs independently of MongoDB and FastAPI.

- **Mobile** accepts a sample Indian phone number. Request a code and read it in the **Demo inbox**.
- **Email** lets you try registration, verification, login and password recovery with test data.
- **Guest** opens a sample menu with three meals.

Sign-in uses a simulator in the browser. Use test data only. Real server-side mobile verification and MongoDB-backed registration still need implementation.

### Check the frontend

With the app running on port 3000, run `npm test` from `frontend/` in a second terminal with Google Chrome installed. The [Playwright tests](frontend/tests/login.test.mjs) run 5 login journeys (welcome, mobile OTP sign-up, OTP lock, email sign-in with forgot and reset, email sign-up with verification) at four screen sizes, 20 checks in all.

### Login screens and the mock API

All screens call the backend only through [`frontend/app/lib/api.ts`](frontend/app/lib/api.ts). Until the FastAPI auth endpoints exist, it answers from a stand-in in [`mock-server.ts`](frontend/app/lib/mock-server.ts) that follows the same rules (5-minute OTP, 30-second resend, 5 wrong codes lock for 15 minutes, 10-minute registration ticket, 15-minute single-use reset link) and the same reply shapes. Codes and links appear in the **Demo inbox** at the bottom of the panel. Keep the simulator enabled for the full login walkthrough. The API client has a real-server setting, but several planned login routes do not exist yet. Use `npm run typecheck` to check TypeScript and `npm run build` for a production build.

## Review the project

| Area | What’s here |
| --- | --- |
| [Customer decisions](docs/customer-flow.md) | Current plan for sign-in, guest carts, search and filters |
| [Mobile OTP request](docs/request-otp.md) | Request and response examples, limits, database changes and test cases |
| [Database explorer](explorer/index.html) | Interactive reference for 16 collections with example documents |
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
- **Tests.** 12 backend tests pass against a separate `food_delivery_test` database.
- **Still pending.** Mobile-only accounts and the OTP collections (Step 2), the OTP request and verify APIs (Steps 3–4), and connecting the screens (Step 5). Other backend routes are drafts, not run end to end.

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

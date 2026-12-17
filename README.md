# Bitezy · Food delivery MVP

We’re building one food ordering app for customers, delivery partners and an admin. Customers search for meals and can combine items from different restaurant labels in one order. The admin manages the catalogue and prepares the whole order at a single pickup location.

**New developer?** Start with the [handover](docs/HANDOVER.md) for the decision log, tested commands, known failures and next steps.

See the [progress and roadmap](docs/ROADMAP.md) for completed work, the next 22 steps and a walkthrough for all three roles.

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

- **Mobile** opens a sample number. Select **Send demo code**, then **Open demo inbox**. Enter those six digits to see the menu.
- **Email** uses a read-only sample account. The preview does not collect passwords.
- **Guest** goes straight to the sample menu. Try searching for pizza, biryani or burger.

These flows demonstrate the screens. A browser-generated demo code cannot verify a real number. No accounts, authenticated sessions or orders are created. The API rules in the planning documents still need backend implementation.

### Check the frontend

With the app running on port 3000, run `npm test` from `frontend/` in a second terminal with Google Chrome installed. The [Playwright tests](frontend/tests/welcome.test.mjs) exercise all three paths at four screen sizes. Use `npm run typecheck` to check TypeScript and `npm run build` for a production build.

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

Checked on 16 December 2026. The budget is ₹0. Use simulated messages and payments.

- **Working locally.** The welcome screen and three-meal browser demo passed four Chrome tests. Build and TypeScript checks passed. The explorer and customer API catalogue loaded on port 8082.
- **Database.** The local MongoDB service was healthy with 16 collections. The proposed `otp_codes` and `rate_limits` collections are still missing. Review the [database setup warning](docs/HANDOVER.md#e-known-problems) before running any setup script.
- **Backend blocked.** Another local service owns port 8000. Even with that port bypassed, Uvicorn cannot import the missing `backend/app/main.py`. See the [startup commands and failures](docs/HANDOVER.md#d-how-to-run-locally).
- **Draft, not run.** Server authentication, linked accounts, live carts, checkout, payments, delivery, support and admin or partner workflows. Old deal and coupon code remains. No real orders have been verified.
- **Next.** Repair and test the backend foundation before changing the database, implementing mobile verification and connecting the screens. Use the [handover](docs/HANDOVER.md) and [OTP plan](docs/request-otp.md) when the earlier API catalogue differs.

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

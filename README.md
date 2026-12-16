# Food delivery MVP

We’re building one food ordering app for customers, delivery partners and an admin. Customers search for meals and can combine items from different restaurant labels in one order. The admin manages the catalogue and prepares the whole order at a single pickup location.

## Customer welcome screen

![MealLane welcome screen with mobile, email and guest entry points](docs/welcome.png)

This [Next.js frontend](frontend/) uses **MealLane** as a working name. Run these commands from the project root with Node.js and npm installed.

```sh
cd frontend
npm ci
npm run dev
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

- We have planned the customer login flow and the first OTP request API. The newer decisions in `docs/` supersede the earlier examples in the catalogue where they differ.
- The customer welcome screen and a sample menu are ready to review. The next development step is connecting the mobile form to a working OTP request endpoint.
- The explorer currently shows 16 collections. Two more, `otp_codes` and `rate_limits`, are planned.
- The backend is incomplete. Its Dockerfile references `app.main:app`, and the application entry point is missing. The routes still need integration and end-to-end testing. Some drafts include earlier ideas such as coupons and closing deals that we removed from the MVP.
- The demo will simulate SMS, email and payments locally. The project does not send real money or messages.

## Working together

Use [commit history](https://github.com/akashjhajharia123-ui/food-delivery-app/commits/main/) to review progress. For each feature, create a branch, commit the change with its tests and open a pull request describing what you checked.

Keep local configuration in `.env`. The [example](.env.example) contains placeholders. Each developer should use their own local values. The repository excludes local credentials, review answers, uploads and generated exports.

## Photo credits

The featured meal photos are bundled locally under the [Unsplash License](https://unsplash.com/license). The menu names, restaurant labels and prices are illustrative.

- [Margherita pizza by Hameen Reynolds](https://unsplash.com/photos/margherita-pizza-slice-with-fresh-basil-j5cNKJSio5w)
- [Chicken biryani by Mario Raj](https://unsplash.com/photos/a-white-bowl-filled-with-rice-and-meat-ysmeQt1dzcw)
- [Cheeseburger by Adam Bartoszewicz](https://unsplash.com/photos/a-cheeseburger-with-a-sesame-seed-bun-vdkyWisomns)

# Food delivery MVP

We’re building one food ordering app for customers, delivery partners and an admin. Customers search for meals and can combine items from different restaurant labels in one order. The admin manages the catalogue and prepares the whole order at a single pickup location.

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
- The next customer screen offers **Continue with mobile**, **Continue with email** and **Continue as guest**. The customer interface and mobile OTP service still need to be built.
- The explorer currently shows 16 collections. Two more, `otp_codes` and `rate_limits`, are planned.
- The backend is incomplete. Its Dockerfile references `app.main:app`, and the application entry point is missing. The routes still need integration and end-to-end testing. Some drafts include earlier ideas such as coupons and closing deals that we removed from the MVP.
- The demo will simulate SMS, email and payments locally. The project does not send real money or messages.

## Working together

Use [commit history](https://github.com/akashjhajharia123-ui/food-delivery-app/commits/main/) to review progress. For each feature, create a branch, commit the change with its tests and open a pull request describing what you checked.

Keep local configuration in `.env`. The [example](.env.example) contains placeholders. Each developer should use their own local values. The repository excludes local credentials, review answers, uploads and generated exports.

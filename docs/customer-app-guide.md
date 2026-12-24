# Customer app guide: what to learn, in what order

This is the map of everything on the customer side of Bitezy. Learn it **one stop per day**. Each stop links to a detailed doc with *what, why, how, files, security, tests and an interview answer*.

**For GPT:** read the linked doc for the stop the learner is on. Teach one concept at a time in simple English, with a Swiggy or Zomato example, and ask one question after each concept before moving on.

| Day | Stop | What you'll understand | Doc |
|---|---|---|---|
| 1 | Sign in | Mobile code (OTP) and email sign-in, httpOnly cookies, guests, linking both to one account | [request-otp.md](request-otp.md), [customer-flow.md](customer-flow.md), [account-linking.md](account-linking.md) |
| 2 | Menu and search | Public browsing, search rules, veg filter, sold-out at the bottom | [customer-flow.md](customer-flow.md) |
| 3 | Meal details | Sizes and add-ons stored inside the meal; the server checks every choice | [meal-details.md](meal-details.md) §1–4 |
| 4 | Cart | Identical lines merge atomically, the 50 limit, editing lines safely | [meal-details.md](meal-details.md) §5 |
| 5 | Guest cart → account | Merge once in a transaction, why it lives in the cart code | [cart-merge.md](cart-merge.md) |
| 6 | Addresses | Default = first in the list, the 15 km area, compare-and-set | [customer-app.md](customer-app.md) §1 |
| 7 | Checkout bill | Server-side pricing, delivery by distance, GST, tip outside the bill | [customer-app.md](customer-app.md) §2.1–2.2 |
| 8 | Placing the order | Idempotency key, one transaction, snapshots | [customer-app.md](customer-app.md) §2.3–2.4 |
| 9 | Tracking and cancel | Status timeline, cancel only while `placed`, wallet refund | [customer-app.md](customer-app.md) §3–5 |
| 10 | Help and account | The 2-hour complaint window, data export, deletion request (DPDP-style) | [customer-app.md](customer-app.md) §6–7 |
| 11 | Extras, part 1 | Hindi names and spelling tolerance, recent searches, veg mode, cuisines, bestsellers, favourites, reorder | [customer-extras.md](customer-extras.md) §1–3 |
| 12 | Extras, part 2 | Scheduled and gift orders, allergy note, leave at door, payment disputes, photos, tax invoice | [customer-extras.md](customer-extras.md) §4–6 |
| 13 | Final pieces | Delivery time estimates, deliver-to switcher, changing contacts safely, help during an order, the gift tracking link, nutrition filters | [customer-final.md](customer-final.md) |
| 14 | Tests | How each rule is proven: pytest plus Playwright browser tests | each doc's Tests section |
| 15 | Interview practice | Say each doc's interview answer out loud and answer its follow-up questions | each doc's last section |

## The five ideas that come up again and again

1. **Never trust the browser.** It sends what the customer picked; the server decides what's allowed and what it costs.
2. **Atomic updates.** One database operation (`$inc` with a condition) or one transaction, so two clicks or two tabs can't break anything.
3. **Idempotency.** The same request twice gives the same result, never a second order or a second refund.
4. **Snapshots.** An order remembers names and prices as they were, so old receipts never change.
5. **Don't confirm what isn't yours.** Other people's orders give 404, and account existence stays private.

## Where the code is

```
backend/app/routers.py        menu, search, meal details, cart, cart merge   (shared file)
backend/app/customer_app.py   addresses, checkout, orders, cancel, wallet, help, account
backend/tests/                test_meal_customization.py, test_cart_merge.py, test_customer_app.py, test_customer_extras.py,
                              test_account_linking.py, test_customer_final.py, test_full_delivery.py
frontend/app/catalogue.tsx    menu, cart, screen switching
frontend/app/meal-sheet.tsx   meal details sheet
frontend/app/customer/        checkout, orders, account, address form
frontend/tests/               meal-details, customer-journey, customer-extras, account-linking, customer-final (browser tests)
```

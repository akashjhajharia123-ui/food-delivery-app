# Customer app: checkout, orders, help and account

**Built on branch `claude/customer-meal-details`. Owner: Akash (customer side).**
Earlier parts: [meal details](meal-details.md) and [cart merge](cart-merge.md). Learning order: [customer app guide](customer-app-guide.md).

Everything here uses the **shared collections and order statuses exactly as they are**:
`placed → accepted → preparing → ready → picked_up → delivered`, or `cancelled`.
No database rule was changed. The admin moves orders forward (Rahul) and the partner delivers (Kanishk). The customer side only reads those changes.

All customer routes live in **`backend/app/customer_app.py`**. The older draft versions of these routes were removed from `routers.py`; admin and partner routes weren't touched.

---

## 1. Addresses

**What the customer sees:** Home, Work or Other; an area; house and street; landmark; "use as default". Edit, delete, make default. At most 10.

**Why an area list instead of a map pin?** A map pin was declined in the checklist. The delivery fee still needs a map point, so each area in the list (`AREAS` in `frontend/app/lib/api.ts`) has coordinates, for example *Powai – IIT Bombay*.

**Rules (server):**
- The address must be within **15 km** of the Powai kitchen, otherwise 422.
- **The first address in the list is the default.** "Make default" moves it to the front. No extra field was added to `users`.
- "Make default" only saves if the list hasn't changed since it was read (a compare-and-set check), so two tabs can't scramble it.

| Endpoint | Does |
|---|---|
| `GET /customer/addresses` | List, with `is_default` |
| `POST /customer/addresses` | Add (`make_default` puts it first) |
| `PATCH /customer/addresses/{id}` | Edit |
| `POST /customer/addresses/{id}/default` | Make default |
| `DELETE /customer/addresses/{id}` | Delete |

Stored in `users.addresses` (the existing field), each address in the shared `ADDRESS` shape: `label`, `line`, `landmark`, `location` (GeoJSON point `[longitude, latitude]`).

---

## 2. Checkout and placing an order

**What the customer sees:** delivery address, items with their choices, instructions, "No cutlery", tip (none, ₹20, ₹30 or ₹50), cash on delivery or demo wallet, and the full bill. The button reads "Place order · ₹X".

### 2.1 The bill is always worked out by the server

`build_checkout()` reads the **cart** and the **current menu**, never prices from the browser:

| Line | How |
|---|---|
| Meals | `check_customization()` for each line (the same check as add-to-cart) × quantity |
| Packaging | `settings.fees.packaging_paise` × lines (0 now) |
| Delivery | `max(min_delivery_paise, km × delivery_per_km_paise)`. km = straight-line distance from the kitchen |
| Platform fee | `settings.fees.platform_paise` (₹5) |
| GST | 5% of meals (the GST rate on restaurant food) |
| **Total** (`bill.total_paise`) | sum of the above |
| Tip | **outside the bill**: `order.tip_paise`. It goes to the partner. Rahul's refund code already caps refunds at `bill.total_paise`, which excludes tips |
| To pay | total + tip |

A sold-out meal, a combo with a sold-out part, or a size the admin has deleted stops checkout with a clear 409 message naming the meal.

### 2.2 "Prices changed": the customer always sees the real total first

The browser sends `expected_total_paise`, the total the customer saw. If the server's total is different (the admin changed a price a moment ago), the order is **refused with 409** and the screen reloads the bill. The customer never pays an amount they didn't see.

### 2.3 Never two orders: the idempotency key

The screen creates one random `Idempotency-Key` per checkout. If the network drops and the customer taps again, the server finds the order already saved with that key (`orders.client_key`) and returns it (`replayed: true`) instead of making a second one. Without the header, the request is rejected (422).

### 2.4 One transaction

```
atomic(work):                                  ← admin_operations.atomic, same helper Rahul uses
  1. already have an order with this key? → return it
  2. build the bill again from the cart        ← fresh read inside the transaction
  3. total ≠ expected? → 409 "Prices changed"
  4. wallet? → balance_change(-payable)        ← refuses if the balance is too low
               + wallet_transactions debit (reason order_payment, key order:<order_no>)
  5. insert the order (snapshot of names, prices, choices, address, pickup point)
  6. delete exactly the cart we priced         ← a changed cart → 409, rolls everything back
  7. notification "Order placed"
```

If any step fails, **nothing** is saved: no money taken, no half order, and the cart stays. Two simultaneous attempts can't both succeed, because only one can delete the cart.

**Payment shape** (the shared `PAYMENT` rule):
- wallet → `{method: wallet, wallet_used_paise: total + tip, to_collect_paise: 0, status: paid}`
- cash → `{method: cod, wallet_used_paise: 0, to_collect_paise: total + tip, status: pending}`

**Snapshot:** the order stores each meal's name, unit price, choices, add-ons, note and (for combos) the meals inside. Later menu changes never change an old order.

| Endpoint | Does |
|---|---|
| `POST /customer/checkout/preview` | The bill for the chosen address, tip and payment method, plus wallet balance |
| `POST /customer/orders` (header `Idempotency-Key`) | Place the order |

---

## 3. Orders and tracking

**What the customer sees:** "In progress" and "Past orders"; on an order, a six-step timeline with times, "Ready in about N min" once accepted, the partner's name and a Call link **only while it's on the way**, the delivery code message, and the bill.

The order page checks for changes every 15 seconds while the order is active (no live map; that was declined).

| Endpoint | Does |
|---|---|
| `GET /customer/orders` | `{active, past}` summaries |
| `GET /customer/orders/{id}` | Full order (no secret fields), `can_cancel`, `complaint_open_until`, partner details only during `picked_up`, the customer's help requests |

Another customer's order always gives 404, so the app never confirms that an order exists if it isn't yours.

---

## 4. Cancelling

**Rule (from the checklist):** the customer can cancel **until the kitchen accepts** (status `placed`). After that, they use Help.

One transaction: status `placed → cancelled` (conditional, so it can't race with the admin accepting), a history entry, then for wallet orders the full amount paid goes **back to the wallet** (`wallet_transactions` credit, reason `refund`, key `customer-cancel:<order id>`), then a notification. Pressing Cancel twice returns the same result and refunds only once.

`POST /customer/orders/{id}/cancel` with an optional `{reason}`.

---

## 5. Demo wallet and updates

- `GET /customer/wallet`: balance plus the last 50 entries (payments, refunds, admin adjustments). Wallet top-ups were declined in the checklist; money only comes in through refunds and admin adjustments.
- `GET /customer/notifications`: the latest 50 and an unread count. `POST /customer/notifications/read` marks them all read. Opening Account marks them read.

---

## 6. Help (complaints)

**Rules (from the checklist):** report a problem **within 2 hours of delivery** (`settings.complaint_window_hrs`). The 2 hours are counted from the *delivered* entry in the order history, not from the last time the order was edited. One open report per order. Types: missing item, wrong item, food quality, very late, delivery partner behaviour, other.

The admin decides: a refund to the wallet, a replacement, or a rejection with a reason (Rahul's `refund_complaint`). The customer sees the result on the order page.

`POST /customer/complaints` `{order_id, type, description}` · `GET /customer/complaints`

Photos aren't built yet (the checklist allows an optional photo).

---

## 7. Account: profile, your data, deletion

- **Name:** `PATCH /customer/profile` (existing).
- **Download my data:** `GET /customer/account/export`. It builds one JSON file on the spot: profile, addresses, orders, wallet, help requests, updates and deletion requests. Passwords, secret hashes and idempotency keys are left out. Nothing extra is stored. The shared `data_requests` collection only allows the type `delete`, so the export doesn't need a request record.
- **Delete my account:** `POST /customer/account/deletion` creates a `data_requests` entry `{type: delete, status: pending, due_at: +30 days}`. You can't request it while an order is active, and only one open request is allowed at a time. The admin completes it.

---

## 8. Screens (frontend)

| File | Screen |
|---|---|
| `frontend/app/catalogue.tsx` | Menu, cart and the switch between screens. Signed-in customers get **Orders** and **Account** buttons. The cart shows **Checkout**, or **Sign in to order** for guests (their cart comes with them) |
| `frontend/app/customer/checkout.tsx` | Checkout |
| `frontend/app/customer/address-form.tsx` | Add or edit an address |
| `frontend/app/customer/orders.tsx` | Orders list, order page, timeline, cancel, help form |
| `frontend/app/customer/account.tsx` | Profile, addresses, wallet, updates, data download, deletion request |
| `frontend/app/customer/customer.css` | Styles (same colours as the menu) |
| `frontend/app/lib/api.ts` | `account.*` API calls, types, `AREAS`, `money()`, `showTime()` |

The server sends times in UTC without a time-zone mark. `showTime()` reads them as UTC, so the screen shows Indian time correctly.

---

## 9. Tests

**Backend:** `backend/tests/test_customer_app.py` has 13 tests. 68 backend tests pass in total.
Addresses and the 15 km check; the bill maths; a cash order with snapshot, empty cart and notification; the snapshot surviving a price change; the idempotent retry; "prices changed"; a sold-out meal; wallet payment and refund on cancel (including a double cancel); low wallet balance; no cancel after acceptance; other customers getting 404; help only within 2 hours, one open report, and too late; export and deletion request; guests getting 401.

**Browser:** `frontend/tests/customer-journey.test.mjs`, at phone and desktop width. A guest adds a pizza, taps "Sign in to order", signs in by mobile code from the demo inbox, finds the cart carried over, adds the first address, picks a tip and no cutlery, places a cash order, sees the timeline, cancels it, finds it under past orders, opens Account, downloads their data and requests deletion.

```sh
docker compose exec -e DEMO_SMS_ENABLED=false api pytest -q
cd frontend && APP_URL=http://127.0.0.1:3000/ node --test tests/customer-journey.test.mjs   # app + backend running
```
The browser test creates a test customer and order in whatever database the backend uses, so prefer a throwaway database.

---

## 10. Notes for Rahul and Kanishk (shared parts, nothing changed)

**Kanishk (partner):**
- **Fixed on 21 Dec (in this PR):** `partner_pickup` used `customer_user["email"]`, which crashed for mobile-only customers *after* the order was already marked picked up, so no delivery code was ever sent. It also never set `otp_attempts`, so delivery's `otp_attempts < 5` check could never pass. Now one update sets the status, the code's hash and `otp_attempts: 0`. The code goes to the gift recipient's phone, otherwise the customer's phone, otherwise their email. The test `backend/tests/test_full_delivery.py` runs the real chain (customer → admin accept/prepare/ready → partner claim, pickup, deliver with the code) with no simulated steps.
- Partner sign-up on `main` saves `partner.vehicle: {}`, which the database rejects. Your PR #3 already removes it.
- `order.tip_paise` is the customer's tip for the partner. It isn't in `bill.total_paise`.

**Rahul (admin):**
- New customer orders have `status: placed` and a `status_history` entry with an `event` text. Your accept, preparing, ready and cancel actions work unchanged.
- Your accept action sets `prep_time_min`. The customer page shows "Ready in about N min" from it.
- `data_requests` (type `delete`, status `pending`) now arrive from customers. The admin side needs a way to complete or reject them.
- The help types the customer can pick are: `missing_item`, `wrong_item`, `quality`, `late`, `partner_conduct`, `other`.

**Decisions still open (team):**
- **Test UPI** was in the checklist, but the shared `PAYMENT` rule only allows `wallet` or `cod`. Adding `upi` needs a change to the shared shape, so it's left for a team decision.
- **"Verified mobile before ordering"** (customer flow) isn't enforced yet. Email customers can't add and verify a phone until account linking is built.
- Built later: favourites, reorder, ratings, scheduled and gift orders, recipients, allergy note, leave at door, payment disputes, complaint photos, tax invoice. See [customer-extras.md](customer-extras.md). Still open: pickup orders and order chat.

---

## 11. Explaining it in an interview

> "Checkout is server-authoritative. The browser sends only an address id, payment method, tip and the total the customer saw. The server rebuilds the bill from the cart and the live menu: option prices, distance-based delivery fee and 5% GST. If the total differs from what the customer saw, it refuses with 'prices changed', so nobody pays an amount they didn't see. Placing an order is one MongoDB transaction: debit the wallet with a conditional update, write the ledger entry, insert an order snapshot, delete the exact cart that was priced and notify. Any failure rolls everything back. An Idempotency-Key header makes retries return the same order, and deleting the priced cart means two simultaneous submits can't both win. Cancellation is allowed only while the order is still `placed`, and it refunds wallet payments in the same transaction."

Likely follow-up questions:
- *Why is the tip outside the bill?* It belongs to the partner, and refunds are capped at the bill. A food refund shouldn't take back the partner's tip.
- *What stops a double charge?* The idempotency key, the conditional wallet update (balance ≥ amount) and the transaction.
- *Why compare the expected total?* Prices can change between opening checkout and pressing the button. The customer must confirm the new amount.
- *Why does another customer get 404, not 403?* A 403 would confirm that the order exists.

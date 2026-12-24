# Customer side: final pieces

**Built on branch `claude/customer-meal-details` (PR #4). Owner: Akash.**
These complete the customer checklist, apart from the three items that need the whole team (section 7). The earlier parts are [customer-app.md](customer-app.md), [customer-extras.md](customer-extras.md) and [account-linking.md](account-linking.md).

## 1. Delivery time estimates

- **Menu:** a "Deliver to" bar for signed-in customers with a green **30–40 min** label for the chosen address.
- **Checkout:** "Arrives in about 30–40 minutes" (or the scheduled time).
- **Order page:** "Expected 8:23 pm – 8:33 pm" while the order is active.
- **How it's calculated** (`eta_range()` in `customer_app.py`): kitchen time (20 min, or the `prep_time_min` the admin sets on accept) + 5 min handover + about 4 min per km, rounded up to 5 minutes and shown as a 10-minute range. These are simple demo assumptions, written as named constants so they're easy to tune.
- `GET /customer/delivery-estimate` gives the time and fee for the default address (or `?address_id=`). `checkout/preview` adds `eta_min`, and the order adds `arrive_between`.

## 2. "Deliver to" address switcher

The menu bar lists the saved addresses. Choosing one makes it the default, through the existing `POST /customer/addresses/{id}/default`, so checkout and the estimate follow it. It refreshes every time the menu is shown, so an address added at checkout appears straight away.

## 3. Change password, mobile or email

- **Password:** Account → Change password, using the existing `/auth/change-password`. It signs out the customer's other devices, because it raises `token_version`.
- **Mobile or email already verified:** a **Change** link. The new one must be verified again (code or link), **and the current password is required** when the account has one, so someone using an unattended signed-in phone can't take over the account. Mobile-only accounts have no password; for them, the code to the new number is the proof.
- The old address or number keeps working until the new one is verified, so there's never a moment with no way to sign in.

## 4. Help during an active order

While an order is on its way, the order page offers **Very late** or **Something else**. The 2-hour window for food problems and the 30-day window for payment problems are unchanged.

## 5. Tracking page for the gift recipient

- When an order has a recipient, the recipient's demo text includes a **private link**: `/track/<random token>`.
- Anyone with the link sees, without signing in: the gift message, the six-step progress, the items, and the cash to pay if any. **Prices are hidden** when the sender chose "Hide prices".
- It never shows the sender's name, phone or address.
- Only a **SHA-256 hash** of the token is stored (`orders.tracking_token_hash`). The token itself exists only in the recipient's text. It's removed from every customer, export and order response.
- `GET /track/{token}` (public, 404 for anything unknown).

## 6. Nutrition filters

- Sample meals now carry `nutrition: {calories, protein_g}`, approximate values for a regular serving in `seed.py`.
- The menu shows **Under 500 kcal** and **High protein (20 g+)** filters *whenever any meal has nutrition data*. The meal sheet shows "About 390 kcal · 8 g protein".
- **Rahul:** the admin meal form doesn't have these fields yet. Adding `nutrition.calories` and `nutrition.protein_g` there makes the filters work for new meals too. It's an optional field, so nothing breaks without it.

## 7. Still team decisions (not built)

| Item | Needs |
|---|---|
| Test UPI | the shared payment rule allows only `wallet` or `cod` |
| Pickup orders | an order type that the admin and partner flows understand |
| Order chat | admin and partner screens on the other side |

## 8. Tests

- Backend `backend/tests/test_customer_final.py`, 6 tests: estimates on the menu, checkout and order; changing a verified mobile (wrong or missing password refused); changing email, after which the new email signs in and the old one doesn't; help while active; the recipient's tracking link (no sign-in, no prices, unknown links 404, the token never in customer responses); nutrition data. **93 backend tests pass in total.**
- Browser `frontend/tests/customer-final.test.mjs`: nutrition filter and meal-sheet calories, the arrival estimate at checkout, a gift order with hidden prices, the expected time on the order page, a "Very late" report, the deliver-to bar with its estimate, then the recipient opening the tracking page in a fresh browser with no prices shown. It needs `TRACK_TOKEN_SCRIPT`, so use a throwaway database. **All 12 browser tests pass.**

## 9. Interview answer (tracking link)

> "The recipient gets a capability link: a random 24-byte token in the URL. We store only its hash, so a database leak doesn't expose live links. The public endpoint looks up by hash and returns a reduced view: no sender details or address, and no prices if the sender hid them. It's the same idea as password-reset links: unguessable, hashed at rest, and only as powerful as it needs to be."

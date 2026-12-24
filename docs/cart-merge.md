# Guest cart moves into the account on sign-in

**Built on branch `claude/customer-meal-details`. Owner: Akash (customer side).**

Rahul browses as a guest and puts a Large pizza and a biryani in his cart. Then he signs in. His cart must not vanish: those items move into his account cart. If his account cart already had a Large pizza, the two combine into one line with quantity 2.

## 1. Rules

| Situation | Result |
|---|---|
| Guest cart, empty account cart | All guest lines move into the account |
| Same meal with the same choices in both | One line; the quantities add up (capped at 50) |
| Same meal with different choices | Two separate lines |
| Merge already done | Never happens again: the guest cart is deleted in the same step |
| Admin or delivery partner signs in | No merge (only customers have carts) |
| More than 100 lines | Extra guest lines are dropped (the cart allows 100 lines) |

Two lines are "the same" when the meal, the choices, the add-ons and the note match. Choices and add-ons are compared in sorted order.

## 2. Where it happens, and why there

**Decision:** the merge runs **in the cart code**, not in the sign-in code.

Bitezy has several ways to sign in: mobile OTP, email and password, the email verification link, password reset and password change. That sign-in code is shared with the admin login (Rahul's area). Putting a merge into every one of those routes would mean touching shared code in five places, and a new sign-in route added later would silently skip the merge.

Instead, `merge_guest_cart()` in `backend/app/routers.py` runs whenever a **signed-in customer's** cart is read (`GET /customer/cart/current`) or changed (add, edit) while the browser still has a `guest_id` cookie. After signing in, the app loads the cart straight away, so in practice the merge happens immediately, whichever way the customer signed in. No frontend change was needed.

**Email login** (`POST /auth/login`) already had an older merge from the first backend draft. It simply joined the two lists, so 1 Large + 2 Large became two separate Large lines, and it wasn't all-or-nothing. It now calls the same `merge_guest_cart()`. That's the only line changed in the login route.

## 3. How it works

```
1. Delete the guest_id cookie from the browser.
2. Start a MongoDB transaction:
   a. find_one_and_delete the guest cart        ← taking it and deleting it is one step
   b. read the customer's cart
   c. combine the lines in Python (same key → add qty, max 50; new key → append)
   d. save the customer's cart (create it if missing)
3. Commit. If anything fails, nothing changes: the guest cart isn't lost and isn't half-merged.
```

**Why a transaction?** Steps a–d touch two documents. Without a transaction, a crash after deleting the guest cart but before saving the customer's cart would lose the guest's items. MongoDB transactions need a replica set, which Bitezy already runs (`rs0`). The OTP code uses transactions the same way.

**Why it can't merge twice:** the guest cart is deleted inside the transaction. If two requests arrive at the same moment, only one can delete it. The other finds nothing to merge.

**Collections:** only `carts`. A guest cart has `guest_id`, a customer cart has `user_id` (the schema allows exactly one of the two). Guest carts also expire after 7 days of no changes (TTL index on `updated_at`).

## 4. Security notes

- The merge only runs for an **active customer** with a valid sign-in token, whose `token_version` still matches.
- The guest cookie is `httpOnly`, so page JavaScript can't read or change it.
- Shared computer: if someone else left items in a guest cart on the same browser, they move into the next person who signs in there. Swiggy and Amazon behave the same way. The customer sees the items in their cart before checkout and can remove them.

## 5. Tests (`backend/tests/test_cart_merge.py`)

- A guest adds 2 lines, then signs up: the account has both lines, the guest cart is gone, the guest cookie is gone, and reading the cart again doesn't duplicate anything.
- The account has a Large pizza. The customer logs out, adds 2 Large and 1 Regular as a guest, and logs back in: the result is Large × 3 and Regular × 1.
- A guest adds a Large pizza, signs in and adds a Large pizza again: one line, quantity 2 (the merge also runs on add).

Run: `docker compose exec -e DEMO_SMS_ENABLED=false api pytest -q`

## 6. Explaining it in an interview

> "Guests get an httpOnly cookie and a cart keyed by `guest_id`. When the customer signs in, the next cart read or write sees both a valid customer token and a guest cookie. It runs a MongoDB transaction that `find_one_and_delete`s the guest cart, combines identical lines into the customer's cart with quantities capped at 50, and saves it. Because the delete is inside the transaction, the merge is all-or-nothing and can only happen once, even with concurrent requests. I put it in the cart layer instead of each login route, so every sign-in method gets it automatically and the shared auth code stays untouched."

Likely follow-up questions:
- *Why not merge in the login endpoint?* There are five sign-in routes and they're shared with admin. One place in the cart layer covers all of them, including future ones.
- *What if the transaction fails?* Nothing changes. The guest cart is still there and the merge is tried again on the next cart request.
- *Why delete the cookie?* So the browser stops pointing at a guest cart that no longer exists.

# One account, two ways to sign in

**Built on branch `claude/customer-meal-details` (PR #4). Owner: Akash (customer sign-in).**

A customer who signed up by **email** can add a **mobile number**, and a customer who signed up by **mobile** can add an **email** (with a password). After that, either method signs in to the *same* account. Before ordering, every customer must have a **verified mobile**, so the rider can reach them (from [customer-flow.md](customer-flow.md)).

Admin and partner sign-in are untouched.

## 1. What the customer sees

- **Account → Profile:** the mobile number with a green "Verified" label, or a box to add one. The email, or a box to add one (plus a password if the account has none).
- **Checkout:** if the mobile isn't verified, a "Verify your mobile number" panel appears and **Place order** stays disabled until it's done. It's a one-time step.
- **Demo inbox:** a button shows the simulated text or email. Nothing is really sent.

## 2. Rules (all checked by the server)

| Rule | How |
|---|---|
| Adding a mobile needs a 6-digit code | expires in **5 minutes**, used once |
| Wrong codes | 5 tries, then **blocked for 15 minutes** |
| Asking for codes | **30 seconds** between sends, at most **5 an hour** |
| Adding an email needs a one-time link | expires in **24 hours**, used once |
| Mobile-only customers adding an email | must choose a password (8+ characters, not a common one), so email sign-in works |
| Name needed before adding an email | the email account shape requires a name |
| A number or email already on another account | **not revealed until the customer proves they own it** (code or link); then refused with 409, and **the accounts are never merged** |
| Ordering | `POST /customer/orders` refuses without `phone_verified_at`; `checkout/preview` returns `mobile_verified` so the screen can ask first |

## 3. Where it's stored, and why not in `otp_codes`

The shared `otp_codes` rule only allows the purpose `mobile_login`. Changing it would mean editing the shared database rules. Instead, the pending step lives on the customer's own user record:

```text
users.pending_phone = { phone, code_hash, expires_at, attempts, sends[], blocked_until? }
users.pending_email = { email, token_hash, password_hash, expires_at, sends[] }
```

- Codes and links are stored only as an **HMAC hash** (keyed with `OTP_SECRET`), never in plain text. The simulated message in `fake_outbox` is **encrypted**.
- On success, one conditional update sets `phone` + `phone_verified_at` (or `email` + `email_verified_at` + `password_hash`) and removes the pending part. The conditional match on the same hash means a code can't be used twice.
- **Uniqueness** comes from the existing unique indexes on `users.phone` and `users.email`. Trying to take someone else's number raises `DuplicateKeyError`, which becomes a 409.
- The shared user rule already allows an account with **both** a verified phone and an email/password (the email branch of the rule matches, the phone-only branch doesn't), so no rule changed.

## 4. Endpoints

| Endpoint | Does |
|---|---|
| `GET /customer/account/contact-status` | phone (and whether it's verified), email, whether a password exists, pending items |
| `POST /customer/account/phone` `{phone}` | send a code |
| `POST /customer/account/phone/verify` `{code}` | add the verified mobile |
| `POST /customer/account/email` `{email, password?}` | send a link |
| `POST /customer/account/email/verify` `{token}` | add the email (and password) |
| `GET /customer/account/demo-inbox` | local demo only: the simulated text or link for this customer |

## 5. Tests

- Backend `backend/tests/test_account_linking.py`, 6 tests: add and verify a mobile (including the cooldown and one-time use), 5 wrong codes block it, a number on another account is refused only after the code and never merged, a mobile customer adds an email and then signs in with it, ordering needs a verified mobile, and the demo inbox works only in local demo mode. **87 backend tests pass in total.**
- Browser `frontend/tests/account-linking.test.mjs`: an email customer is stopped at checkout, verifies a mobile with the demo code and orders. A mobile customer adds an email with a password, confirms it from the demo inbox, signs out and signs back in **with the email**.

## 6. Interview answer

> "Customers can link both identifiers to one account. Linking is a proof-of-possession flow: a 6-digit code for a phone, a one-time link for an email. Both are stored as HMAC hashes with expiry, attempt limits and send cooldowns. We don't reveal whether an identifier belongs to someone else until the customer proves they own it, and even then we refuse rather than merge, because automatic merging is how account takeovers happen. Uniqueness is enforced by unique indexes, so even two simultaneous attempts can't both succeed. Checkout requires a verified mobile, because delivery depends on reaching the customer."

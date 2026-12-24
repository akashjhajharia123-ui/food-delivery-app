# Integration preview: customer + admin + partner together

**Branch `claude/integration-preview`.** It is PR #4 (customer side, which already contains PR #2) merged with PR #3 (Kanishk's partner app), on top of `main` (Rahul's admin). It's a **preview to test against**, not a branch to merge: the real path is still #2 → #4 → #3 into `main`.

## Result

- **Backend:** 98 tests pass. 1 test is a recorded known failure, explained below.
- **Frontends:** the customer, admin and partner apps all pass the TypeScript check.
- **One full delivery through real endpoints** (`backend/tests/test_three_roles.py`):
  1. A partner applies in Kanishk's app: start, profile, documents.
  2. A customer orders cash on delivery.
  3. Rahul's admin moves it through accept → preparing → ready.
  4. The partner signs in, goes online with location, sees and claims the order (Kanishk's rules), picks it up and delivers with the code.
  5. The partner is told the cash to collect.

## What had to change to combine them

| File | Change | For |
|---|---|---|
| `backend/app/main.py` | keep both new routers (`customer_app` and `application`) | merge conflict |
| `backend/app/routers.py` | keep Kanishk's `partner.*(availability.…)` routes. Drop the old partner routes he replaced and the old draft customer checkout code (moved to `customer_app.py`). Keep the pickup fix | merge conflict |
| `backend/app/partner_application.py` | `register(..., request, response)` and add `request: Request` to `start` (PR #2 changed `register`'s signature) | Kanishk |
| `backend/app/core/deps.py` | `public_user` now passes the partner record through `document()` | **bug, see 1** |
| `backend/tests/test_full_delivery.py` | going online sends a location (Kanishk's rule) | test |

## Bugs found only when the three are combined

### 1. An approved partner couldn't sign in (fixed in this preview)
After Kanishk's sign-up, the partner record holds document IDs (`ObjectId`). The shared login reply (`public_user` in `backend/app/core/deps.py`) returned the partner record as-is, so turning it into JSON **crashed every partner login**. This was reproduced on PR #3 alone. Fix: one line, serialising it like every other reply. **Kanishk:** please add this line to PR #3.

### 2. Rahul's admin can't approve partners from Kanishk's app (not fixed: needs Rahul and Kanishk to agree)
- Rahul's `approve` (`/admin/ops/accounts/{id}/approve`) refuses unless the partner has `partner.vehicle.type` **and** `partner.vehicle.number` (plus documents).
- Kanishk's sign-up only stores `partner.vehicle_available` (yes/no), never `vehicle.type` / `vehicle.number`.
- So **no partner who signs up in the partner app can ever be approved.** It's recorded as an expected failure (`xfail`) in `test_three_roles.py`, so it shows up until it's fixed.
- Two ways to fix it, pick one:
  - **(A) Recommended:** Kanishk's profile step also asks for the vehicle type (bike, scooter, bicycle) and registration number when `vehicle_available` is true. That's what a real rider app asks.
  - **(B)** Rahul's approve accepts `vehicle_available` instead.

### 3. Already known and fixed in PR #4
Pickup crashed for mobile-only customers and delivery could never complete (`otp_attempts` was never set). See `docs/customer-app.md` section 10.

## Still to test after the real merges
- Clicking through all three apps in browsers at the same time: customer orders, admin screen accepts, partner app delivers. The tests above go through the same server endpoints those screens call, but not through the screens.
- Partner app screens for the new optional order fields (recipient, gift, hide prices, scheduled time, allergy note): see the table in `docs/customer-extras.md` section 7.

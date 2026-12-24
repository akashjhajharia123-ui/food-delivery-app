# Bitezy progress and roadmap

**16 December 2026 · Baseline [928bdec](https://github.com/akashjhajharia123-ui/food-delivery-app/commit/928bdec)**

**Start here.** We can demonstrate the welcome screen. We cannot yet register a customer on the server or place an order. The first development task is to get the server running against a separate test database. This is a proposed sequence, not a delivery date or a change to approved features.

## 1. What we have done

| Work | Evidence and boundary |
| --- | --- |
| Product scope | [Decision log](HANDOVER.md#b-decision-log) records the three roles, customer checklist and additional choices. One admin, one pickup point per order, meal-first search and multiple restaurant labels per cart. The second partner checklist remains open. |
| Data design | [Interactive explorer](../explorer/index.html) and [database definitions](../backend/app/db/design.py) cover 16 collections. The audit verified their names in local MongoDB. A collection is a group of related records. The explorer shows examples. It does not read the live database. |
| Customer API planning | We grouped the work by customer actions. The [catalogue](../explorer/customer-api/index.html) has 66 proposals across 9 areas. We covered all 15 planning points for [requesting a one-time password](request-otp.md). The code that verifies a login is separate work. |
| Customer journey | We planned guest access, sign-in options, carts, merging, search history, ranking, availability and combined filters. The next filter question is in section 2 below. |
| Server drafts | Python FastAPI route files cover parts of login, customer, partner and admin work. They have not successfully started together. Old decisions still appear in the code. |
| Customer interface | The [Next.js welcome screen](../frontend/app/page.tsx) runs locally with a food carousel, sample mobile code, read-only email account and guest search across three meals. MealLane became Bitezy. There is no real account, password collection, order or payment in this walkthrough. |
| Verification | The build and TypeScript checks passed. Four automated Chrome tests passed at widths of 320, 390, 820 and 1440 pixels. The explorer, API catalogue and its JSON file loaded. See [test evidence and startup failures](HANDOVER.md#c-what-works-right-now). |
| Team setup | Public GitHub repository, two collaborator invitations issued, README, screenshots and handover shared through Git. Invite acceptance, individual ownership and review rules remain unconfirmed. |

### Where to find earlier changes

| Commit | What it introduced |
| --- | --- |
| [454ee2d](https://github.com/akashjhajharia123-ui/food-delivery-app/commit/454ee2d) | Local database setup and backend drafts |
| [76d6b17](https://github.com/akashjhajharia123-ui/food-delivery-app/commit/76d6b17) | Explorer, review forms and early API catalogue |
| [96050e8](https://github.com/akashjhajharia123-ui/food-delivery-app/commit/96050e8) | Customer journey, OTP rules and implementation gaps |
| [60ff891](https://github.com/akashjhajharia123-ui/food-delivery-app/commit/60ff891) | Interactive welcome prototype and browser tests |
| [e09ae06](https://github.com/akashjhajharia123-ui/food-delivery-app/commit/e09ae06) | Bitezy branding |
| [928bdec](https://github.com/akashjhajharia123-ui/food-delivery-app/commit/928bdec) | Verified handover, local setup and unresolved questions |

## 2. Where the learning discussion stopped

We covered sections 1–6 of the mentor’s guide using our own examples. We discussed how the screen, API (the requests an app can send to a server) and database fit together, how to group APIs, sign-in, the 15-point specification and the five main HTTP methods. HTTP methods describe actions such as reading or editing data.

**Resume section 7 at customer journey step 12.1.** Different filters can be combined. Can someone also select both Indian and Italian within the cuisine filter? The proposal is either cuisine together with every other selected condition, such as vegetarian and under ₹300. No vote was recorded. Continue from filters through customisation, cart, payment, fulfilment, review and complaint.

| Guide sections still to cover systematically | What the team should produce |
| --- | --- |
| 8–9 | For each operation, list who may use it, whose data they can access, which records it reads or changes and what happens when two requests arrive together. |
| 10–12 | Agree on success and error formats, repeat-request handling, money rules and valid order status changes. Reuse the first OTP plan as an example. |
| 13–15 | Decide how much data to return per page, measure response time, avoid breaking older clients and write tests against the agreed request and response format. |
| 16–18 | Review coding conventions, split server responsibilities into small files and agree the implementation order. |
| 19–20 | Maintain an architecture overview, feature and API lists, exact request/response examples, business rules, data map, permissions table and test checklist. Record dependencies and reasons for changes. Cover customer first, then admin, then partner. |

For each new API, document its name, address, method, purpose, access, input, checks, rules, database changes, success, failure, security, extra actions, repeated requests and tests. Mark it implemented only after running it successfully.

## 3. Development sequence

All steps below are future work. Use the [handover commands](HANDOVER.md#d-how-to-run-locally). Keep messages, money and test identities simulated. The project budget is ₹0.

### Phase 1 — Make the server usable

| Step | Work | Finished when |
| --- | --- | --- |
| 1 | Agree a free port. Leave the unrelated notes service on 8000 alone. Restore the missing FastAPI startup file, connect MongoDB at startup and close it at shutdown. | A fresh start works. The health check confirms database access. Stopping and starting again works. |
| 2 | Put routes under the common path `/api/v1`. Standardise success and error replies. Make home, meal list and search public. Remove deal and coupon code from input models, catalogue, billing and order creation. | Guests can read the catalogue. Private requests still require sign-in. Old discounts cannot change a bill. |
| 3 | Review the retired collection list before database setup. Add a separate test database, repeatable sample records and automated Python tests. | The team can run tests twice without touching personal data or duplicating samples. |

### Phase 2 — Prepare accounts and implement sign-in

| Step | Work | Finished when |
| --- | --- | --- |
| 4 | Allow mobile-only customers. Add verified phone dates and enforce unique login identifiers only when present. Review existing data before updating database rules. | Two different phone-only customers can register. Duplicate verified phone or email ownership is refused. Delivery contacts do not grant login access. |
| 5 | Add `otp_codes` and `rate_limits`. Update the explorer from 16 to 18 collections after verifying the change. Correct automatic cleanup for OTP messages and guest carts. Separate message encryption from login signing. | Expired codes fail immediately. Removing old messages does not reset active restrictions or delete a customer cart. |
| 6 | Implement the [OTP request plan](request-otp.md) and a restricted local inbox that works before login. | A deliberate resend issues a fresh code. Automatic retries avoid duplicate messages. Limits, failed delivery and overlapping waits pass tests. |
| 7 | Verify codes once. Decide how to carry verified phone ownership to the name screen. Create a new account only after name and confirmation. Sign returning customers into their existing accounts. | Expired, incorrect and reused codes fail. Two simultaneous confirmations create one account. |
| 8 | Connect the mobile UI to the server, then add email registration, verification links, password login, reset, logout and safe account linking. | Refreshing the page preserves a valid login. Logout works. Both verified methods open the same profile. A real mobile number is never contacted in this demo. |

**First working milestone.** Use a test phone to request a code, read it in the local inbox, verify it, confirm a name, sign out and return. Check MongoDB for exactly one customer. The current browser demo cannot pass this test.

### Phase 3 — Build the customer journey

| Step | Work | Finished when |
| --- | --- | --- |
| 9 | Add profile editing, verified contact changes, saved and default addresses, recipient details, favourites and account requests. | A customer sees only their own data and must verify a mobile number before ordering. |
| 10 | Load home sections together. Add View All, categories, cuisines, typing delay, recent searches, spelling variants, filters, stock labels, ranking and estimated fees and times. | A pizza search matches dishes and categories. The restaurant label alone never makes garlic bread a match. Sold-out items appear last and cannot be ordered. |
| 11 | Add meal details, portions, choices, add-ons, notes, combos and cart editing. Merge guest and account carts. | Identical lines combine. Different options stay separate. Guest edits restart the seven-day timer. Viewing does not. **Built on `claude/customer-meal-details`; see [meal details](meal-details.md) and [cart merge](cart-merge.md).** |
| 12 | Calculate the bill on the server. Check quantities, prices, add-ons and stock. Support full demo wallet, cash on delivery or test UPI payment. Save copies of meal details, totals and addresses. | Changing a price in the browser cannot change the bill. Repeating checkout produces one order and at most one charge. Old receipts remain unchanged after edits.  **Built on `claude/customer-meal-details` with cash on delivery and the demo wallet; test UPI needs a team decision (the shared payment rule allows only wallet or cod). See [customer app](customer-app.md).** |
| 13 | Build status history, notifications, pre-acceptance cancellation, original bill, reordering, reviews, complaint photos and resolution tracking. | A customer sees each change on their own order. Cancellation restores applicable wallet funds once. Verify the full journey again after phases 4 and 5. |

### Phase 4 — Admin system

| Step | Work | Finished when |
| --- | --- | --- |
| 14 | Write the admin API list and permissions. Build the dashboard, catalogue management, stock controls, fees, pickup address, preparation time, timeout and partner rates. | The admin can change future settings without rewriting old orders. Customers and partners cannot perform admin actions. |
| 15 | Accept, prepare and mark orders ready. Handle timeouts, cancellation before pickup, reassignment, partner approval and document corrections. | A mixed-label order is ready at one address. An unapproved partner cannot claim it. |
| 16 | Add issue queues, refund and replacement decisions, manual wallet changes, deposits, blocks, review moderation, deletion checks and action history. | Each decision records who acted and why. Retrying a refund or deposit cannot move money twice. |

### Phase 5 — Delivery partner

| Step | Work | Finished when |
| --- | --- | --- |
| 17 | Review outstanding partner choices. Specify APIs for registration, vehicle details, documents, approval, availability and ready orders. | Only approved online partners can claim work. Preview shows area, distance, earnings and cash due. Exact customer details are limited to active assignments. |
| 18 | Support multiple assignments, first-claim wins, release before pickup, directions, pickup, issue reporting and notifications. | Two partners claiming the same order produce one assignment. Releasing it returns it to the ready list. |
| 19 | Confirm handover with a separate delivery code, private photo, distance check and exact cash confirmation. Record earnings, tips, cash held, limits and deposits. | Test the 200-metre boundary and five failed delivery codes. An admin can issue a fresh code. A partner at the cash limit can still take wallet orders. Totals reconcile. |

### Phase 6 — Complete the agreed scope and demonstrate it

| Step | Work | Finished when |
| --- | --- | --- |
| 20 | Check every accepted item against the [customer checklist summary](HANDOVER.md#customer-checklist--saved-8-december-2026). Include scheduled orders, pickup, gift and host options, allergies, no cutlery, nutrition, chat, invoices, export and disputes. | Each agreed option has a test result or a clearly recorded remaining task. Ask the team before cutting scope. |
| 21 | Test all three roles together, access boundaries, retries, simultaneous requests, lost connections and failed payments. Check small phones, keyboard use and slow connections. | Complete the walkthrough below from a clean test database. No secret or real personal information appears in screenshots or logs. |
| 22 | Refresh the explorer, API catalogue, README and handover. Include setup steps, sample data instructions, test results and known limitations. | A fourth person can clone the repo, start the demo and repeat the walkthrough without the original laptop. Public hosting is a separate decision. |

## 4. Final demonstration to rehearse

1. Browse as a guest, search for pizza and add different labels to the same cart.
2. Sign in using the demo inbox. Check that the cart merges once and price changes are shown before confirmation.
3. Choose a saved address, place a wallet order and repeat the submission. Confirm one debit and one order.
4. As admin, accept, estimate preparation and mark ready. As an approved partner, claim it and collect the whole order at one pickup point.
5. Complete the handover near the recipient using the delivery code and private photo. Verify the customer timeline and partner earnings.
6. Submit a review and a complaint. Approve a partial refund once and verify the wallet history.
7. Repeat with cash, confirm collection and settle the deposit. Separately test a timed-out prepaid order and verify the automatic refund.

## 5. Team workflow and unresolved choices

**Final division · 17 December 2026.** Each person owns the screens, APIs, database interactions, tests and documentation for their role. See the [responsibility table](../README.md#working-together).

| Owner | Suggested first task | How to check it |
| --- | --- | --- |
| Akash · Customer | Compare the mobile sign-in screens with the OTP plan. List the real server calls still missing. | Trace one new customer from phone entry to name confirmation. Identify which steps still use simulated data. |
| Rahul · Admin | Check how an admin changes stock and the default pickup address. | A sold-out meal cannot be ordered. A new pickup address applies only to future orders. |
| Kanishk · Delivery partner | Review approval, online status and claiming ready orders. | Two approved partners try to claim the same order. Only one succeeds. |

### Shared work

- Use a single backend and one shared data design. Everyone can run their own local test database. The three roles use the same order record in `orders`.
- Agree together before changing shared field names, permissions, login code, API formats, fees, refunds or order status rules. Check who else uses a field before editing it.
- Rehearse one shared order. Akash places and tracks it, Rahul accepts and prepares it, and Kanishk claims and delivers it. Check that all three views show the same order number and status.
- Keep the [handover](HANDOVER.md), [customer flow](customer-flow.md) and [OTP plan](request-otp.md) available to all three developers. Record changes in Git so separate AI chats can follow the same decisions.

### Starting point for the next review

As of 17 December, two branches contain work outside main. [Login screens](https://github.com/akashjhajharia123-ui/food-delivery-app/tree/claude/login-screens) passed 20 browser tests using simulated responses. [Backend foundation](https://github.com/akashjhajharia123-ui/food-delivery-app/tree/claude/step1-foundation) passed 12 tests with a disposable database. Review these changes before rebuilding any part of them. The two suites ran separately. Real mobile sign-in across both layers remains unverified.

Reviewers and merge conditions remain open. The suggested process is one branch per task and review by a teammate before merging. A branch is a separate line of work. Merging brings approved changes into the shared version.

For every completed step, record the tested command, result, remaining gap and GitHub commit. Review changes before combining them with main. Keep local configuration and personal data out of Git.

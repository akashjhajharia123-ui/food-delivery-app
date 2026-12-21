# Customer extras

**Built on branch `claude/customer-meal-details` (PR #4). Owner: Akash (customer side).**
This doc covers everything added after the [core customer app](customer-app.md). Learning order: [customer app guide](customer-app-guide.md).

No shared rule was changed. Each new order field is **optional**, so Rahul's and Kanishk's code keeps working; section 7 lists what they should show.

---

## 1. Finding food faster

### 1.1 Hindi/English names and spelling mistakes (`GET /customer/search`)
- **Aliases:** each query word is widened to its group: `aloo / alu / potato / batata`, `murgh / chicken`, `anda / egg`, `chowmein / noodles`, `biriyani / biryani`, `panir / paneer` and so on (the `ALIASES` list in `backend/app/routers.py`). "potato burger" finds *Aloo Tikki Burger*; "anda chowmein" finds *Egg Hakka Noodles*.
- **Spelling tolerance:** only if nothing matches exactly, every meal name is compared word by word with Python's `difflib` (similarity ≥ 0.78). "margerita" finds *Margherita Pizza*; "panner" finds *Paneer Tikka Pizza*. "sushi" still finds nothing, so it doesn't invent matches.
- **Why exact first?** Fuzzy matching on everything would bring in noisy results. It's a fallback only.

### 1.2 Recent searches (5)
- Saved only when the customer **submits** a search (Enter) or **opens or adds** a meal from the results. Typing alone saves nothing.
- Repeats move to the top, ignoring letter case. Only the latest 5 are kept. "Clear" removes them.
- **Signed in:** stored in `users.recent_searches`, a field that already existed with a limit of 5 (`GET/POST/DELETE /customer/searches`).
- **Guest:** stored in this browser only (`localStorage`) and **cleared when they sign in**, as the customer flow says.

### 1.3 Remembered veg mode
"Veg only" stays on next time: in `users.veg_mode` when signed in (`GET/PATCH /customer/preferences`), or in the browser for guests.

### 1.4 Cuisines, bestsellers and meal photos
- **Cuisine filter:** `/customer/home` now returns `cuisines`, and `/customer/meals?cuisine=<id>` filters by one.
- **Bestseller label:** the 3 meals with the most units in **delivered** orders over the last 30 days (a MongoDB aggregation: `$match → $unwind items → $group → $sort → $limit`).
- **Meal photos:** when Rahul uploads a photo in admin, `GET /customer/meals/{id}/photo` serves it. It serves only files marked `meal_photo` and `private: false`, never complaint photos or partner documents. Meals without a photo keep the illustrated cards.

---

## 2. Favourites, reorder and history

- **Favourites:** a heart on each card (signed-in customers), plus a "Favourites" filter chip. Stored in `users.favourite_meal_ids`, which already existed. `$addToSet` means no duplicates; the limit is 100. `GET /customer/favourites`, `PUT` / `DELETE /customer/favourites/{meal_id}`.
- **Order again** (`POST /customer/orders/{id}/reorder`): puts the same meals with the same size, add-ons and note back in the cart, through `put_line_in_cart()`, the same helper the Add button uses, so identical lines merge and the 50 limit applies. Meals that are sold out, removed, or whose options changed are **skipped and listed**, never added with an old price.
- **History filters:** `GET /customer/orders?restaurant=Basil%20%26%20Brick&from=2026-12-01&to=2026-12-21` (dates are inclusive days). The response includes the customer's restaurant labels for the dropdown.

---

## 3. Ratings

The rating API already existed (`POST /customer/reviews`, from the first backend). Rahul can hide and restore reviews. Now the order page shows it:
- After delivery: **Rate the food** (1–5 stars plus optional text). **Rate your delivery partner** appears only if a partner delivered it.
- One rating of each kind per order (`food_review`, `partner_review` on the order). The order response says `can_review_food` / `can_review_partner`.

---

## 4. Checkout options

All optional. The server checks them in `check_extras()` for both the preview and placing the order.

| Option | Rule | Saved on the order as |
|---|---|---|
| Allergy note | up to 200 characters | `allergy_note` |
| Schedule for later | 45 min to 2 days ahead, delivery between 11 am and 11 pm India time | `scheduled_for` (UTC) |
| Ordering for someone else | name + 10-digit Indian mobile (stored as +91…); they get a **demo** text with the order number and gift message | `recipient {name, phone}` |
| Save recipient | the latest 5, newest first, no duplicates by phone; delete in Account | `users.saved_recipients` |
| Gift message | up to 200 characters; needs a recipient | `gift_message` |
| Hide prices | needs a recipient; the recipient's copy shows no prices | `hide_prices` |
| Leave at the door | **wallet (prepaid) orders only**; the handover code is still required (checklist rule) | `leave_at_door` |

**Why only prepaid for leave-at-door?** There's nobody to hand cash to.
**Why store `scheduled_for` in UTC?** All times are stored in UTC; the screen converts to India time.

---

## 5. Help: payment disputes and photos

- New problem type **Payment or refund problem** (`payment`). It can be raised **within 30 days** of delivery *or* cancellation. Food and delivery problems keep the 2-hour window. The two windows are separate, as the checklist says.
- **Photos:** after sending a report, up to **3** PNG or JPEG photos (5 MB each) via `POST /customer/complaints/{id}/photos`.
  - The type is checked from the file's **first bytes** (its "magic number"), not its name, so a renamed `.exe` is rejected.
  - Stored in GridFS with `files.metadata = {kind: complaint_photo, private: true}`. Only the admin can view them, through Rahul's existing `/admin/media/files/{id}`.
  - Bytes are uploaded first, then linked to the complaint in a transaction (GridFS can't be part of a transaction). This is the same pattern Rahul uses for meal photos.

---

## 6. Tax invoice

`GET /customer/orders/{id}/invoice` (delivered orders only) returns the invoice data. The **Tax invoice** button shows it with **Print or save as PDF** (the browser's print, so no PDF library and ₹0).

- Invoice number `INV-<order no>`; seller name, address and sample GSTIN/FSSAI, clearly marked as **demo, not valid for tax**.
- GST is split into **CGST 2.5% + SGST 2.5%** (an intra-state sale in Maharashtra). If the paise don't divide evenly, SGST takes the extra paisa, so the two always add up to the GST.
- The tip is shown as *not part of the invoice*, because it goes to the partner.

---

## 7. Notes for Rahul and Kanishk

New **optional** order fields, which should appear on their screens:

| Field | Admin (Rahul) | Partner (Kanishk) |
|---|---|---|
| `allergy_note` | show to the kitchen on accept | — |
| `scheduled_for` | don't start preparing until near that time; show it in the queue | — |
| `recipient {name, phone}` | show | **deliver to and call the recipient**. The delivery code SMS should go to the recipient |
| `gift_message`, `hide_prices` | show | if `hide_prices`, don't show amounts to the recipient |
| `leave_at_door` | show | allowed only on prepaid orders; still ask for the handover code |
| complaint type `payment` | handle as a payment dispute (refund through the existing decision flow) | — |
| complaint `photo_file_ids` | open with `/admin/media/files/{id}` | — |

---

## 8. Still open (team decisions, not built)

| Item | Why it's not built |
|---|---|
| Test UPI | The shared payment rule allows only `wallet` or `cod` |
| Pickup orders | Partners would see them as deliveries. Needs an order type that the admin and partner flows understand |
| Order chat | Needs admin and partner screens on the other side |
| Verified mobile before ordering, and email ↔ mobile linking | Touches shared sign-in, and needs the linking design agreed |

---

## 9. Tests

- **Backend** `backend/tests/test_customer_extras.py`, 11 tests: aliases and spelling, cuisines and bestsellers, veg mode, recent searches, favourites, reorder with a sold-out meal, history filters, rating after delivery, checkout option rules, a scheduled gift order with a saved recipient and the demo text, payment-dispute window and photo limits, the invoice's GST split, and serving public meal photos. **79 backend tests pass in total.**
- **Browser** `frontend/tests/customer-extras.test.mjs`: a guest searches "potato burger" and "margerita", sees the recent search, keeps veg mode after a reload, signs in, saves a favourite, filters by cuisine, places a scheduled gift order with an allergy note, and (after a simulated delivery) rates it, opens the invoice, raises a payment dispute with a photo, orders again and filters history. It needs `DELIVER_SCRIPT` (a command that marks the newest order delivered), so run it only against a throwaway database. **All 10 browser tests pass.**

---

## 10. Interview answers

- *How does your search handle Hindi names and typos?* "Two layers. First, each query word expands to an alias group (aloo/potato, murgh/chicken) and we run a normal indexed regex query. Only if that finds nothing do we fall back to fuzzy matching with difflib's similarity ratio over the menu. That's cheap because the menu is small, and it never adds noise when an exact match exists."
- *How are bestsellers computed?* "An aggregation over delivered orders from the last 30 days: unwind the items, group by meal, sum the quantities, sort and take the top 3. It's computed per request; at scale you'd cache it or precompute it on a schedule."
- *How do you keep uploads safe?* "Check the size before reading everything, identify the type from its magic bytes, store it privately in GridFS, link it in a transaction, and only serve public meal photos through the public route."

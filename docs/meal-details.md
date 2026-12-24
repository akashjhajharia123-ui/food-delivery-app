# Meal details and customisation

**Built on branch `claude/customer-meal-details`. Owner: Akash (customer side).**

A customer taps a meal, picks a size, crust or spice level, ticks add-ons, writes a cooking note, chooses a quantity and sees the total update live. The server checks every choice and works out the price itself. The cart keeps each different customisation as its own line and combines identical ones.

No new collection was needed. Everything uses fields that already existed in `menu_items` and `carts`, and which Rahul's admin panel already edits.

## 1. What the customer sees

| Action | What happens |
|---|---|
| Tap a meal's name or photo | A sheet slides up from the bottom over the menu (like Swiggy and Zomato). Close it with X, Esc, tapping outside, or swiping down on a phone. |
| Meal has options | The card says "Customisable" under the price, and the Add button opens the sheet instead of adding straight away. |
| Meal has no options | Add works in one tap, as before. |
| Required choice not picked | The button says "Choose Size" (or "Choose Spice level") and is disabled. |
| All required choices picked | The button says "Add to cart · ₹X" and X changes as you tick things. |
| Sold-out meal | The sheet still opens (shared links and search results never break). The photo is black and white and the button says "Sold out". |
| Combo | The sheet lists the meals inside it. If any meal inside is sold out, the whole combo shows as sold out. |
| Cart | Each line shows the choices, add-ons and note, with − and + buttons. − on a quantity of 1 removes the line. |

## 2. Data used (no new collection)

**`menu_items`** already had these fields:

```json
{
  "name": "Margherita Pizza",
  "price_paise": 24900,
  "description": "Tomato sauce, fresh mozzarella and basil on a thin crust.",
  "option_groups": [
    {"name": "Size", "required": true, "choices": [
      {"name": "Regular 7 inch", "extra_paise": 0},
      {"name": "Medium 10 inch", "extra_paise": 12000}]},
    {"name": "Crust", "required": false, "choices": [{"name": "Cheese burst", "extra_paise": 9900}]}
  ],
  "add_ons": [{"name": "Extra cheese", "extra_paise": 4000}],
  "item_type": "meal"
}
```

A combo has `"item_type": "combo"` and `"item_ids": [...]` pointing at the meals inside it.

**`carts`**: each line in `items` stores the meal id, quantity, chosen options, add-ons and note. It does **not** store the price. The price is always worked out from `menu_items` at the moment it's needed, so a price change by the admin applies to the cart straight away. When an order is placed, the order keeps a **snapshot** of names and prices, so old receipts never change.

```json
{"menu_item_id": "…", "qty": 2, "choices": {"Size": "Medium 10 inch"}, "add_ons": ["Extra cheese"], "note": "less oregano"}
```

**Decision ✅ (option A):** sizes are a required option group named "Size" where each choice adds an extra price, rather than a new `sizes` field or a separate meal per size. It needed no schema change, and the admin panel already supports it.

**Why embedding is enough:** options and add-ons belong to exactly one meal and are always read together with it, so they live inside the meal document. Cart lines belong to exactly one cart, so they live inside the cart. A separate collection would only add extra lookups.

## 3. Endpoints

All are under `/api/v1`. Browsing needs no sign-in; carts work for guests (cookie `guest_id`) and signed-in customers.

| Method and path | What it does |
|---|---|
| `GET /customer/meals/{id}` | **New.** Full details of one meal. A combo also gets `combo_meals`, and `in_stock` is false if any meal inside is unavailable. Bad id → 422. Deleted or missing → 404. Sold out → still 200, with `in_stock: false`. |
| `POST /customer/cart/items` | **Changed.** Checks every choice against the meal, merges identical lines, returns `unit_price_paise` worked out by the server. |
| `PATCH /customer/cart/items/{index}` | **New.** Body `{"menu_item_id", "qty"}`. Sets the quantity of one line, and `qty: 0` removes it. The meal id must match that line, otherwise 404. |

## 4. Security: what we protect against

1. **Fake choices.** Someone opens developer tools and sends `"Size": "Free Large"`, a group the meal doesn't have, an add-on that doesn't exist, the same add-on twice, or no size at all. `check_customization()` in `routers.py` rejects every one of these with 422, before anything is saved.
2. **Fake prices.** The browser never sends a price. The total on the button is only a preview (`unitPrice()` in `api.ts`). The server adds up the real price from `menu_items`. Rule: **the browser says what was picked; the server decides whether it's allowed and what it costs.**
3. **Sold-out items.** A sold-out or deleted meal, or a combo containing one, can't be added (404).
4. **Huge quantities.** At most 50 per line, checked by the server, even when lines are merged.
5. **Editing the wrong line.** Cart lines are addressed by position. If the cart changed in another tab, position 0 might now be a different meal. Sending the meal id together with the position means a stale screen gets 404 instead of changing the wrong meal.
6. **Two clicks at once.** Merging uses one atomic database operation (`$elemMatch` + `$inc` on the matched line), so two quick taps add 2 instead of losing one.

## 5. How the merge works (interview favourite)

Two lines count as "the same" when the meal, the choices, the add-ons and the note are all equal. Choices are stored sorted by group name, and add-ons alphabetically, so `["Olives", "Extra cheese"]` and `["Extra cheese", "Olives"]` are treated as the same.

```python
# 1) Try to bump an identical line that still has room (one atomic step)
find_one_and_update(
    {owner, "items": {"$elemMatch": {...same line..., "qty": {"$lte": 50 - qty}}}},
    {"$inc": {"items.$.qty": qty}})
# 2) No identical line? Add a new one.  Identical line but full? Refuse with 422.
```

`items.$` means "the array element that `$elemMatch` found", so only that line changes.

Removing a line uses an **update pipeline** (`$slice` + `$concatArrays`) that rebuilds the array without that position in one step. That's safer than "unset, then pull", which takes two writes.

## 6. Files

| File | Change |
|---|---|
| `backend/app/routers.py` | `meal_details`, `combo_parts_available`, `check_customization`, `cart_writer` (who owns the cart), `add_cart_item` (checks and merges), `edit_cart_line` |
| `backend/app/schemas.py` | `CartQtyInput` |
| `backend/app/db/seed.py` | Descriptions, sizes and add-ons for Margherita Pizza, Chicken Biryani, Classic Cheeseburger and Masala Dosa |
| `frontend/app/meal-sheet.tsx` | **New.** The bottom sheet |
| `frontend/app/catalogue.tsx` | Opens the sheet, shows each cart line with its choices, − / + buttons |
| `frontend/app/lib/api.ts` | `Dish`, `OptionGroup`, `CartLine` types; `unitPrice()`; `catalogue.meal`, `catalogue.add(line)`, `catalogue.edit` |
| `frontend/app/catalogue.css` | Sheet, sold-out greyscale, cart stepper |
| `backend/tests/test_meal_customization.py` | **New.** 8 tests |
| `backend/tests/test_foundation.py` | Meal details test |

## 7. Testing

Backend (uses the separate `food_delivery_test` database, never your real data):

```sh
docker compose exec -e DEMO_SMS_ENABLED=false api pytest -q
```

`DEMO_SMS_ENABLED=false` is needed because `test_browser_login` expects the demo inbox to start switched off, while the local `.env` switches it on.

The tests cover: meal details, bad and missing ids, combos, a valid customisation priced by the server, every kind of invalid customisation (and that nothing was saved), the sample pizza priced at ₹249 + ₹120 + ₹99 + ₹30 = ₹498, merging identical lines, different choices staying separate, the 50 limit, changing and removing lines, a wrong meal id for a line, and a combo with a sold-out meal inside.

Frontend: `npm run typecheck`, then the browser test (needs the app on :3000 and the backend running with sample meals): `node --test tests/meal-details.test.mjs`. It picks Medium + Cheese burst + Olives × 2, checks the button says ₹996, adds it, checks the cart line and note, uses − and Remove, and checks that Gulab Jamun shows Sold out, at phone and desktop widths. You can also check by hand in Chrome at http://127.0.0.1:3000 as a guest. The Claude app's built-in browser panel can't reach the API on port 8001, so use Chrome or Safari.

## 8. Known limits and next decisions

- **Guest cart → account cart merge on sign-in** is now built: see [cart-merge.md](cart-merge.md).
- **Editing a line's choices** (for example changing Large to Medium inside the cart) isn't built. For now, remove the line and add it again.
- `DELETE /customer/cart` (written before this feature) trusts the sign-in token without re-checking the user. It's harmless for now, but it should use `cart_writer` like the other cart writes.
- The bill (`calculate_bill`) still has its own price loop. It should reuse `check_customization` when checkout is built, so cart and bill can never disagree.
- The meal list on the homepage shows a combo as available even when a meal inside is sold out. Only the details sheet and the add button check this.

## 9. Explaining it in an interview

> "Each meal stores its option groups and add-ons inside its own document, so the details screen is one read. When a customer adds a customised meal, the browser sends only what they picked, never a price. The server validates each choice against the meal: required groups must be chosen, unknown groups, choices and add-ons are rejected, and duplicates are refused. Then it computes the unit price itself. Identical customisations merge into one line using a single atomic `$elemMatch` + `$inc` update, so concurrent taps don't lose a count, and the quantity is capped at 50. The cart stores choices, not prices, so admin price changes apply immediately. The order will store a snapshot, so receipts never change afterwards."

Likely follow-up questions:
- *Why not store the price in the cart?* Prices can change before checkout. Storing them would mean showing an old price, or re-checking anyway.
- *Why is spice level required when it's free?* Required means the kitchen must know, not that it costs money.
- *Why does a sold-out meal still open?* So links and search results never show an error page. Ordering is what's blocked.
- *What if two tabs edit the cart?* The edit sends the meal id with the line position, so a stale tab gets 404 rather than changing the wrong line.

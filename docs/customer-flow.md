# Customer journey

These are planning decisions. The guest experience, search rules and sign-in screens still need implementation and testing.

## First visit

The first screen offers mobile sign-in, email sign-in and guest browsing. A guest can look at meals without creating an account. The home request returns a small selection of categories, cuisines, meals, combos and bestsellers. Each **View all** action loads more items separately.

## Sign-in and checkout

1. A mobile customer requests a [one-time code](request-otp.md). After verification an existing customer signs in. A new customer enters a name and confirms registration before we create the account.
2. An email customer registers with a name, email and password. An email link verifies the address. Password recovery uses a separate reset link. The reset details live in the user document.
3. One account can use both methods after secure linking. A delivery phone number alone never grants account access. A phone number already linked to a different account cannot be claimed through registration.
4. Before ordering, the customer must have a verified mobile number. Email is optional for mobile customers. Guests keep their cart when they sign in.

## Searching for paneer pizza

Start searching after at least two characters and a 300 ms typing pause. Match the words against meal names and categories. Restaurant names are labels on items. Searching for pizza should not bring up garlic bread just because its label contains “Pizza”.

Show available exact matches first, then available related matches. Follow the same order for unavailable meals at the bottom, mark them out of stock and disable the add button. Rank within each group by relevance, popularity and affordability. The proposed 60/25/15 split still needs evaluation with sample meals.

Combine different filter types. A customer can choose vegetarian meals below ₹300. Whether to allow several values within one filter, such as selecting both Indian and Italian, remains open.

Keep five distinct recent searches. Save only submitted queries or selected results. Ignore differences in case and move repeats to the top. Store guest searches in the browser and clear them on sign-in. Signed-in customers retain their own search history in `users`.

## Cart

Create a guest cart when the first item is added. Expire it seven days after the last change. Viewing the cart does not restart the timer. Merge guest and account carts on sign-in. Combine quantities only when the meal, options, add-ons and notes match.

At checkout, check availability and calculate the actual bill on the server. Preserve the original bill and meal details on the order. All meals leave from one pickup location even when they have different restaurant labels.

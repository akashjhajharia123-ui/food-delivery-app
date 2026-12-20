# Admin operations milestone V2

Installs on top of the initial Bitezy admin portal, based on 3eadd8c. Existing logical collections and indexes are unchanged. Existing admin endpoints delegate money/cancellation/account actions to the new module. No customer or partner route bodies are changed.

## Business rules

- Wallet credit / debit: fictional balances only, integer paise, customer accounts only; mandatory reason; no negative balance; an explicit UUID retry key supports repeat requests without repeating the effect. A retry with different inputs conflicts.
- Complaint refund: delivered order must belong to the customer complainant. Existing wallet debit or cash collection record establishes paid amount. Total complaint refunds across the order cannot exceed the smaller of paid amount and bill total (tips excluded; team review this policy). One refund per complaint. Order serialization prevents concurrent admin refund totals exceeding the cap. Wallet ledger, balance, order refund total, decision, audit and notification update in one transaction.
- Cancellation: admin may cancel placed/accepted/preparing/ready; never picked_up/delivered. Return remaining verified prepaid wallet charge, including prepaid tip; no COD refund prior to collection. Release the order from ready queue via status change, preserve assigned partner ID for history, notify customer and assigned partner. Repeat cancellation does not refund twice.
- Accounts: only pending partners can be approved/rejected. Approval requires linked documents and complete vehicle fields; document inspection must happen separately. Block only active customer/partner after checking open orders, complaints and unsettled partner cash (Rahul approved option A). Unblock only if audit history proves the account was previously active. Increment token version, require reasons, and notify.
- Account checks are transactional on the admin side but shared checkout/claim routes must also be made to recheck status atomically before this rule can be guaranteed under concurrent requests. No partner reapplication/automatic cancellation scheduler, mismatch correction, private file retrieval or deletion processing is implemented here.
- Existing customer cancellation can still leave prepaid funds outstanding. Coordinate shared changes to that route and timeout processing before promising complete end-to-end cancellation. The admin endpoint never credits a cancelled-by-customer order automatically.
- The existing COD collection record may be missing after partial delivery failures; refunds refuse unverifiable payment. Any cash reconciliation is still simulated and requires Kanishk's agreement. No real money operations.

## Running tests

From the repository root, after restarting the API container:
    docker compose -f docker-compose.yml -f ..\docker-compose.local.yml exec -T api pytest tests/test_foundation.py tests/test_admin_portal.py tests/test_admin_operations.py -q

Original test fixture sets DB_NAME to food_delivery_test; do not change it to your normal database.

Manually create a fake customer via existing customer signup, then use Customers -> Wallet to credit a small fictional amount and verify Finance / audit. Test idempotency on disposable test data. Run order/complaint workflows together with Akash and Kanishk and review the cap/tipping policy, existing cancellation behaviour, concurrent blocks and deposit mismatch semantics before merging.

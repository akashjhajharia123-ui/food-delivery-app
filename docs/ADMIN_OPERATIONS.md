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


## Admin partner assignment (Milestone 2)

- `GET /api/v1/admin/orders` retains its list response and adds an admin-only
  `assigned_partner` projection (`id`, `name`, or null). This is not persisted.
- `POST /api/v1/admin/ops/orders/{order_id}/unassign` requires admin sign-in,
  a reason (1–500 characters), the reviewed `partner_id`, the order's
  `expected_updated_at` value, and `expected_history_length`
  (the size of the reviewed `status_history` array).
- Only a ready order with the same assignment and snapshot may be released.
  Picked-up, cancelled, delivered, unassigned or stale orders return 409.
  A nonexistent order returns 404. The client should refresh before retrying.
- The existing status stays ready, `partner_id` becomes null, and an
  `admin_unassigned` history event, private audit reason and notifications to
  the customer and rider are recorded in one transaction. No payment, reward
  or cash ledger is changed. The existing partner available-orders query
  can expose the returned order to eligible riders.
- Compatible in principle with the integration-preview partner release
  convention (ready + null partner_id); rehearse on the combined branch
  before merging. No customer or partner endpoint or database validator changed.


## Automatic order acceptance timeout (Milestone 2)

- On checkout, copy the current platform acceptance timeout (positive whole
  minutes, 1–1440, default 5) to the existing `orders.accept_by` timestamp.
  Both immediate and scheduled orders start the timer when placed. Later settings
  edits and retries do not extend the deadline.
- Accept is permitted only when a placed order's deadline is still in the future,
  or for a legacy placed order with no deadline. The worker never retroactively
  cancels legacy orders without a date. Admin can still handle them manually.
- The API startup task scans every 15 seconds using the existing status/deadline
  index. It handles only expired placed orders. A restarted API catches up on
  missed deadlines; disabling the task permits controlled maintenance and testing.
  `ORDER_TIMEOUT_WORKER_ENABLED=false` disables scans, not the acceptance guard.
- The transaction records cancellation, payment status, any verified remaining
  wallet debit (including prepaid tip), wallet balance and unique
  `timeout-cancel:{order_id}` credit, customer notification and audit event
  together. COD does not receive a wallet credit. An automatic cancellation is
  marked `cancelled_by: timeout`; `actor_role: system` and the reserved all-zero
  actor ObjectId distinguish automated audit events from human admin actions.
- Missing or mismatched payment evidence, cash collection, an anomalous assigned
  partner, or an unavailable customer blocks automatic cancellation and produces
  a deduplicated admin alert. No guessed refund or implicit correction is made.
  A later verified correction allows the worker to retry. A resolved alert is
  marked handled after successful cancellation. The order remains placed but
  cannot be accepted late until reviewed.
- Customer cancel retries after an automatic cancellation return the existing
  result, without a second refund. Existing customer and partner status values
  and database validators are unchanged. Review the additive deadline and
  timeout marker with Akash and Kanishk when integrating their branches.
- Tests exercise real checkout, scheduled orders, deadline snapshots, COD,
  duplicate workers, reconciliation issues and an actual worker loop.


## Delivery OTP recovery (Milestone 2)

- Admins review the order and its verification state from Orders. The
  `otp_failed` alert links to the picked-up orders list. Confirm the reported
  issue with the recipient/partner; a fresh code requires a recorded reason.
- `POST /api/v1/admin/ops/orders/{order_id}/reissue-delivery-otp` uses the same
  reviewed order snapshot as unassignment: `partner_id`,
  `expected_updated_at`, `expected_history_length`, and `reason`.
  Only a currently assigned picked-up order may receive a new six-digit code.
  This supports a five-attempt lock and a verified lost-code request. Stale,
  unassigned, ready, cancelled or completed orders return 409.
- Reissue in one transaction: replace the previous hash with a different one,
  reset attempts and lock, encrypt the new fake-outbox delivery message, close
  the order's open OTP-failure alerts, notify customer and partner, and record
  an audit entry. Neither the admin response nor the rider notification nor
  the audit entry contains the delivery code or its hash. The delivery status
  and original pickup history stay unchanged. No cash or reward is issued.
- The partner pickup and failure-alert writes now commit together with their
  corresponding code state. A delivery success or failure attempt compares
  against the same hash it originally read, so an in-flight request using an
  invalidated code cannot complete delivery or change the new attempt count.
  A locked order returns 409 until admin recovery. New proof uploads are
  private, and an unlinked proof from a rejected completion is discarded.
- The customer order detail still exposes `delivery_message` as before, but now
  selects a delivery-code message whose code matches the active hash rather
  than an unrelated tracking SMS. Gift recipients retain the existing
  simulated destination. No paid SMS or new schema/collection was introduced.
- Shared integration review: Akash should verify the active customer order
  page refreshes after reissue; Kanishk should verify the partner 409 recovery
  response and hash guard when merging their delivery implementation. The
  existing accounting writes after delivery status, photo requirement and
  historical file cleanup remain separate partner/finance review items.


## Partner application review and performance (Milestone 3)

- Open Delivery partners → Review application (or Details). The admin-only
  `GET /api/v1/admin/portal/partners/{partner_id}` returns applicant profile,
  current document validity/open history for the signed-in admin, approval
  blockers, active assigned orders (up to 25 with an exact count), delivered
  orders, visible review average/count, recorded earnings and cash position,
  outstanding deposits and recent account decisions. No password hashes,
  credentials or precise location are returned.
- Existing approval/rejection endpoints are reused. Approval still requires
  vehicle type and registration number. Each current document must refer to
  actual private partner-document bytes, owned by the applicant, not larger
  than 5 MB, and be opened via the existing audited admin viewer by the admin
  performing approval. This is evidence of opening, not proof that a human
  reviewed the content; the admin confirms their review and records a reason.
- `POST /api/v1/admin/ops/accounts/{partner_id}/reopen` (reason required):
  rejected partner → pending, offline, current document links reset, token
  version incremented, correction reason made available, notification and
  audit written atomically. The previous document IDs remain in audit history,
  and old file bytes are retained pending an agreed retention policy. The
  partner must resume the applicant session and upload corrected documents.
  No cash, wallet or order values are changed. Active/pending/blocked accounts
  cannot be reopened by this action.
- Integration dependency: the `partner_application.py` implementation on
  `feature/partner-onboarding` and `claude/integration-preview` permits
  editing/uploading when status is pending and document links are empty.
  Reopening is compatible without changing applicant routes. That module
  currently collects vehicle availability but not vehicle type and registration
  number required by admin approval. Kanishk must add collection of those
  details or the team must explicitly agree a different approval policy;
  the admin portal does not silently bypass the existing requirement.
  Test the full applicant resume, corrected upload and approval after integration.
- Performance is all-time, using actual records. Hidden partner reviews are
  excluded. Cancelled orders with a retained assignment are not attributed to
  partner fault; recorded earnings are not proof of settlement.

## Customer management and deletion review (Milestone 4)

- The Customers screen now uses the admin-only `GET /api/v1/admin/portal/customers`
  directory. It supports case-insensitive literal name/email/phone search,
  status filters, and pages of 25 non-deleted customers. Detail
  `GET /api/v1/admin/portal/customers/{customer_id}?page=1` returns only
  operational account fields, paginated order summaries (25/page), the ten
  latest deletion requests, and up to 20 block/unblock decisions. It excludes
  credentials, OTP fields, tracking tokens and delivery addresses. Existing
  customer and partner APIs and collections are unchanged.
- Block/unblock and wallet adjustment actions continue to use the existing
  transactional routes and mandatory reason/audit workflow. Wallet adjustment
  is not a method to secretly discard the balance before deletion.
- Use Customers → Details → Recent deletion requests or Data requests →
  Review details. The review API is
  `GET /api/v1/admin/portal/requests/{request_id}/review`. It presents
  the existing request, current customer account and review history.
  Start review and reject reuse the existing admin media API and notifications.
- Readiness examines all customer orders, not just visible history: any
  non-terminal order, open complaint against an order (including partner
  reports) or directly raised by the customer, mismatches between recorded
  refund amounts and credited wallet transactions, approved but uncredited
  complaint refunds, unreconciled cancelled prepaid orders including tips,
  unexpected payment activity on cancelled cash orders, and nonzero demo
  wallet balance. Up to 25 affected orders are shown with exact counts.
  An unresolved case may still be reviewed; it is not cleared for erasure.
- `POST /api/v1/admin/portal/requests/{request_id}/record-checks` with a
  nonempty reason is available only in `in_review`. It recomputes the
  checks in a transaction, records the current snapshot in audit logs, and
  updates the request timestamp without changing the request status, wallet
  balance or customer record. It does not send a misleading completion notice.
  A later checkout, complaint or refund can change the readiness result.
- Final deletion is intentionally **not** enabled. The design does not yet
  specify how to settle positive demo balances, anonymize identity and
  addresses in historic orders, handle evidence/files and notifications, or
  prevent concurrent checkout while an erasure is performed. Agree these
  rules with Akash and Kanishk, including whether to retain accounting records
  and how deletion affects future registration. Do not mark requests
  completed or destroy documents on the basis of a clear snapshot.
- No schema/index migration was made. Review query performance and a possible
  wallet transaction order-id index with the team if volumes grow. This is a
  targeted deletion-readiness report, not a complete accounting audit.
- Tests: `tests/test_admin_customers.py` covers admin-only directory and
  detail, literal search and pagination, role/owner scoping, refund checks,
  real customer request → admin review → audit → rejection, and account history.

## Finance management (Milestone 5)

All amounts are integer paise and all transactions are fictional. The existing
cash ledger, customer wallet ledger and partner earnings remain separate.

- Finance reads the new admin-only `/api/v1/admin/portal/finance/overview` and
  `/finance/records?kind=deposits|partners|wallets|earnings&page=1` routes
  under that portal. Aggregates include all records; lists are 25 per page,
  with deposit status filters. Partner cash monitoring shows all submitted
  deposits (pending, mismatch, confirmed), collected COD, stored cash,
  expected cash (collected minus submitted), differences and recorded earnings.
  The configured cash collection limit is visible, not altered by this screen.
- The legacy shared partner route still reduces cash at submission. Its debit
  and ledger insert now execute in the same MongoDB transaction. A nonblank
  reference is a retry identifier per partner (case-insensitive); replay with
  the same amount returns the existing response, while a different amount is
  rejected. Retrying an original reference after an admin correction is checked
  against audit history. Same-partner concurrent deductions use the same user
  document and cannot spend the same balance twice. The request/response fields
  and accounting timing are preserved. A legacy blank reference is still accepted
  until the team approves requiring one; it has no reliable retry identity
  and cannot be confirmed without correction. Kanishk should always send a
  unique nonblank reference and test retries and conflict handling.
- Existing admin confirmation route `POST /api/v1/admin/cash/{id}/confirm` now
  requires verified_amount_paise (strict integer), expected_reference and reason.
  It verifies equality to the submission, presence and uniqueness of the
  reference, and reconciliation of that partner's stored cash with ledger cash.
  The same reference cannot be confirmed twice; a deterministic audit ID
  reserves it atomically using the existing collection's unique document ID.
  The status transition, audit and partner notification commit together.
  Confirmation never reduces the partner balance a second time.
- `POST /admin/cash/{id}/mismatch` retains the reason and notifies the
  partner, creates an admin alert and records an audit. Admin review of
  `/admin/portal/finance/deposits/{id}` shows the current entry, cash position,
  duplicate-reference check and decision history. `POST /admin/cash/{id}/correct`
  takes expected_reference, reference, reason; it returns the mismatched
  deposit to pending verification, resolves the old alert and notifies the
  partner. Original and corrected references are preserved in audit history.
  This is a correction of reference or resolution of a discrepancy for the same
  amount; the submitted amount and original cash movement cannot be edited.
  A real amount mismatch remains open pending an approved compensating-ledger
  policy. Never treat the reference itself as proof of an external payment.
- Wallet review (`/admin/portal/finance/wallets/{customer_id}`) compares
  the stored balance with ledger credits minus debits from an assumed zero
  opening balance. Order review (`/admin/portal/finance/orders/{order_id}`)
  checks wallet charges against expected payment and bill plus tip, cash
  collection existence/amount/assignment for delivered COD, credited refunds
  against recorded total and the verified eligible bill cap (tips excluded
  for delivered refunds), full cancellation refunds, and recorded earning
  presence/assignment/component sum. Read-only reports never attempt to repair
  records. Use existing idempotent wallet adjustments and complaint refunds
  with reasons; a calculated cap is not authorization to refund.
- Recorded partner earnings display base, distance, tips and total. There is
  no separate payout/settlement ledger in the approved schema; the interface
  does not fabricate a paid/settled status or make payouts.
- Remaining integration decisions: Kanishk and Rahul must agree on changing
  cash timing to deduction on admin confirmation, requiring a nonblank unique
  reference for submission, handling amount-mismatch compensation, adding a
  payout contract if needed, and atomic delivery/cash/earnings writes. The
  old delivery handler can commit the delivered status before the financial
  writes and calculate a stale cash balance; discrepancies are detected by
  these reports, not silently rewritten. No new schema, collection, index or
  paid service is introduced. Share the changed admin verification request
  with anyone consuming that admin endpoint. Reconciliation is record-based
  and not proof of physical cash or actual settlement.
- Tests: `tests/test_admin_finance.py` covers permissions and summaries,
  concurrent deposit submission/retry, exact amount and reference confirmation,
  duplicate confirmation and references, mismatch correction, original
  reference replay, unreconciled cash, wallet/refund review, and COD/earnings
  evidence. This is supplemental to existing customer/order/partner tests.

## Support, complaint resolution and review moderation (Milestone 6)

- Complaints now uses `GET /api/v1/admin/portal/complaints` with literal
  ticket/order/reporter/issue search, status and customer/partner filters, and
  pages of 25. `GET /admin/portal/complaints/{id}` returns the case, safe
  reporter and order context, verified linkage, evidence metadata, refund
  eligibility and decision history; no delivery OTP, tracking token, or
  password hash is returned. A non-deleted customer must own the linked order.
  A partner must be the assignee or have a prior partner claim/pickup/delivery
  history on that order. Invalid links require team investigation, not an
  automatic decision.
- Existing customer photo upload and admin file reader are reused.
  `GET /admin/portal/complaints/{id}/evidence/{file_id}` additionally checks
  the current complaint link, reporter ownership, private complaint-photo
  kind in the logical and physical file metadata, image type and size. The
  existing audited reader checks actual image bytes; a successful scoped
  preview adds a case-specific audit record, distinct from generic file
  access. Current valid photos must be opened by the deciding admin for
  refunds, replacements and nonfinancial resolution. Invalid photos block
  refunds/replacement; a reasoned rejection or nonfinancial resolution after
  investigation remains available. Photos are optional; opening them does not
  prove a human inspected their contents.
- Existing refund endpoints remain the sole complaint-refund path. They
  recompute eligibility within the same transaction, requiring a delivered
  order of the verified customer, wallet debits or actual COD collection
  matching the bill plus tip and assigned partner, consistent order and
  wallet refund totals, and no uncredited approved refund decisions.
  The cumulative cap excludes tips. Partial/full remaining refunds credit
  the demo wallet once per complaint; the original idempotency key,
  order serialization, notification and reasoned audit remain. The UI offers
  the full remaining cap or a manually entered partial amount. Cancelled
  orders use the existing cancellation/refund reconciliation instead; admins
  cannot arbitrarily refund a second time through a payment-dispute case.
- Existing `POST /admin/complaints/{id}/decide` handles reasoned rejection or
  a recorded replacement arrangement for a delivered customer order and
  delegates refunds to the protected workflow. Rejection/replacement now
  atomically records decision, reason, audit, and reporter notification.
  A replacement arrangement does not create another order or move money.
- `POST /admin/portal/complaints/{id}/resolve` with a required reason records
  a supported customer or partner report as solved without a refund. It uses
  the existing `resolution` and `decided_by` fields; no new shared decision
  enum/action or collection. Order status, OTP, assignment and money are
  unchanged. Perform actual order actions from Orders before recording that
  an issue is resolved. Repeated or concurrent decisions cannot close a
  complaint twice or send two resolution notices.
- Reviews now uses the paginated `GET /admin/portal/reviews` (kind and
  visibility filters) and `GET /admin/portal/reviews/{order_id}/{kind}`
  detail/history. Existing hide/restore media routes retain original reviews,
  require a reason, record an atomic audit and notify the review author. The
  older admin hide route delegates to that same implementation rather than
  bypassing its state guard. Moderation reasons and complaint resolution
  reasons are visible to the affected user.
- Shared integration: Kanishk's reviewed partner onboarding/integration
  branches currently do not expose a partner complaint submission workflow.
  Agree the partner issue submission/display API using existing complaint
  fields; tests seed valid partner reports without pretending that app-side
  submission is implemented. Akash should verify the customer complaint UI
  displays the existing `resolution` field when the report has no refund/
  replacement/rejection decision, and that public review displays honor
  hidden state. No new DB contract or paid service was introduced.
- Added `tests/test_admin_support.py`: role and queue filters, actual customer
  photo upload/scoped preview and partial refund, wrong-owner file denial,
  former-partner issue resolution, full COD refund with collection evidence,
  wallet mismatch refusal, concurrent nonfinancial decision, and moderation
  filters, legacy hide/restore, audit and notification. Existing
  `tests/test_admin_media.py` is part of the regression command too.

## Milestone 7 — Platform settings

The existing singleton `settings._id = "platform"` remains the source of truth. No new collections or settings fields were introduced. Admins can edit the pickup address (GeoJSON longitude/latitude), checkout fees, partner rates/cash limit, timeout, OTP distance and normal complaint window. Changes and their audit entry commit together using the existing MongoDB replica-set transactions. The frontend submits only edited fields, a reason and the last loaded `updated_at`; concurrent or stale edits return HTTP 409. A successful no-op creates no extra audit row. Older valid PATCH clients remain compatible without the optional reason/version fields; an automatic legacy reason is recorded. GET `/admin/portal/settings/history?page=1` lists the latest 25 audit entries.

All money inputs use rupees in the UI and integer paise at the API boundary. Demo validation bounds: each fee/rate/cash limit 0–10,000,000 paise; timeout 1–1440 minutes, OTP radius 1–1000 m, normal complaint window 1–720 hours. Fixed demo checkout GST (5%) is not an editable setting; legacy submissions of 5 are accepted as a no-op for that field. Reseeding catalog data no longer resets the platform document.

Customer integration: future checkout previews and placements read the current configured fees and pickup. Moving pickup rechecks the existing 15 km service radius for saved addresses at estimate/checkout/placement; no new zones. Existing order pickup, bill and acceptance deadline stay unchanged. OTP verification radius and eligibility for new food/delivery complaints read current settings, including for orders already placed. Payment disputes keep their existing separate 30-day window.

Team dependency: partner rates and cash limit persist and the finance view uses the configured limit for monitoring. Current partner earnings and claim flow do not calculate/enforce these settings. Kanishk should integrate rate snapshots, pay computation and the cash collection limit before describing them as enforced. Coordinate the changed pickup revalidation and configurable complaint-window message with Akash. GST changes and any shared financial or order schema changes require team agreement.

Regression: `tests/test_admin_settings.py` covers role checks, strict validation, nested patch merge, revision conflicts, concurrent edits, audits, reseed persistence, checkout snapshots, moved pickup and live complaint eligibility. Use the existing disposable MongoDB test database, never the development database.

## Milestone 8 — Admin security and verification

This final milestone tightens admin read/write boundaries without adding a collection or altering shared schema validators. `admin_security.py` restricts credential-bearing fields on legacy order/user/explorer/outbox reads, sanitizes audit snapshots, checks browser origins on admin mutations, and adds no-store/nosniff headers on admin API responses. Existing admin role checks remain authoritative. An admin logout revokes all tokens from the prior token version; other roles keep existing logout behavior. Legacy catalogue writes validate basic prices, booleans, ID lists and field names; their successful updates are paired with audit entries. Admin order accept/preparing/ready transitions commit state, audit and notification together. Legacy uploads reject empty or mismatched file content. Audit history now supports literal server-side search, pagination and before/after inspection. See `docs/ADMIN_HANDOVER.md` for current status; its dependency list supersedes earlier milestone-specific notes where functionality has since been implemented.

Run the new eight-test `tests/test_admin_security.py` suite, full backend regression, frontend typecheck/build, and browser smoke test before sign-off. The new browser test uses local credentials provided via temporary environment variables, does not modify operational data, and signs the demo administrator out at completion. No production penetration, load or multi-frontend joint test has been performed.

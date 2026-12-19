# Admin milestone V3

Install after V2. The existing shared FastAPI/MongoDB backend and separate admin Next.js UI are reused. No new logical collections, subscriptions or paid services.

## Features
- Meal photo upload: PNG/JPEG, at most 5 MB. The file is stored in MongoDB GridFS (MongoDB's built-in large-file storage), with metadata in existing `files` and a reference in `menu_items.photo_file_id`.
- Admin-only evidence access: linked partner documents, complaints and order images. Supported images are viewed locally, PDFs downloaded. Responses are private, not cached, and use fixed safe filenames. File signatures are checked but this is not full antivirus or image decoding.
- Review moderation: hide/restore food and partner reviews on orders with a reason; never delete the original text. List shows up to 500 recently created reviewed orders. Customer-facing review display must honor `hidden` once Akash implements it.
- Acknowledge open alerts: mark handled, record reason and audit. This does not resolve the underlying OTP or deposit issue.
- Account deletion request triage: move pending requests to in review, or reject with a reason and notify the requester. No destructive account deletion is performed.
- Uses existing `files`, `menu_items`, `orders`, `notifications`, `data_requests`, `audit_logs` and GridFS physical collections (`fs.files`, `fs.chunks`).
- No new validators or indexes. GridFS byte writes are outside transactions; link, metadata and audit are transactional. If linkage fails, an orphan may remain; old uploads are not deleted. A maintenance cleanup policy is needed after team approval.

## Cash deposit contract proposal (Rahul selected option B)
**Proposed only; awaiting team approval, not implemented.** The existing partner submission currently deducts cash before verification. Changing this unilaterally would cause inconsistent balances across applications.

1. Partner submits amount/reference. Create a pending entry without reducing their outstanding cash.
2. Define whether pending amounts reserve outstanding cash and what happens to the partner cash-limit eligibility while it is pending; validate against confirmed outstanding and existing reservations to prevent over-submission.
3. Admin verifies actual received amount and reference. In one database transaction, conditionally transition the pending entry, reduce outstanding by the verified amount exactly once, update audit and notify.
4. A mismatch does not reduce outstanding. Define correction/retry rules and unique deposit references to prevent double credit.
5. Reconcile legacy deposits that already reduced outstanding before rolling this out. Do not deduct them a second time. Agree on a migration/backfill and an end-to-end test with Kanishk before any code changes.

Coordinate the above, customer order cancellation/refund semantics, order deadline (`accept_by`) assignment and the deletion/retention policy with Akash and Kanishk. Customer-facing meal photo URLs need a separately agreed public read contract; this milestone only supplies a protected admin preview. Do not expose private evidence on public routes. OTP reissue and automated acceptance timeouts remain team-dependent.

## Local installation
From repo root on Rahul's feature branch, run the V3 installer; it creates a backup outside the repo. Restart API and refresh the admin frontend; if necessary restart the dev server. No seed or index migration required.

## Tests
From repo root, use the existing Docker Compose local port override:
```powershell
docker compose -f docker-compose.yml -f ..\docker-compose.local.yml exec -T api pytest tests/test_foundation.py tests/test_admin_portal.py tests/test_admin_operations.py tests/test_admin_media.py -v
```
The shared fixture drops only `food_delivery_test`, never the normal app database. Test valid and invalid photo uploads, role permissions, binary preview, review hide/restore/duplicate guard, alert acknowledgement and data request transitions.
Manually validate meal photo preview, evidence access and relevant empty states using demo data; do not upload real identity documents into a learning environment.

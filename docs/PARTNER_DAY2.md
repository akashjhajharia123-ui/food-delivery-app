# Partner registration · 20 December 2026

## Run locally

Use the existing local Bitezy checkout, private configuration and port override. The example assumes FastAPI on 8002 and the partner application on 3002. Stop an older partner development server before switching branches. From the repository root in PowerShell, run

```powershell
docker compose up -d mongo api
docker compose restart api
docker compose ps -a
```

Once the API health check responds, run the following **only on the team's disposable local development database**. It refreshes the project validation rules and indexes. Do not run it against shared data. The existing setup script also checks retired collections. Do not delete data to bypass a migration warning.

```powershell
docker compose exec api python -m app.db.indexes
Set-Location partner-frontend
$env:BITEZY_API_URL = "http://127.0.0.1:8002/api/v1"
npm run dev
```

No new npm packages are needed if Day 1 dependencies are present. Otherwise run `npm ci` first.

## Try the experience

1. Open http://127.0.0.1:3002/apply. Use fictional data throughout. Use **Already applied? Resume** if you know the existing test account's password. Otherwise use a new example.com address and a unique test password of at least 10 characters. No real messages are sent.
2. Save a sample mobile number, birth date and vehicle answer. Sign out, open Apply again and resume with the same email and password. The documents screen should reappear. Unsaved input and chosen files are deliberately cleared on exit.
3. Select a dummy government ID and, if applicable, a dummy driving licence. Never use real documents. Review the details and submit once. The status should read **Pending admin review**. Reload to verify persistence.
4. In Compass, filter users by the fictional email. Check status, partner.online, partner.date_of_birth, partner.vehicle_available and partner.documents_file_ids. Check the linked files for metadata.private and metadata.owner_id. Avoid sharing password hashes, document contents or connection URLs.

## What each part does

The page in `partner-frontend/app/apply/page.tsx` manages the four stages. A Next.js route forwards only application requests. It keeps a separate 30-minute session cookie that browser scripts cannot read. Signing out removes the local application cookie. A signed-out applicant can resume with email and password. Active riders use the main sign-in screen.

FastAPI checks the application session, account status and token version on each protected request. The session is limited to application work. It cannot authorize delivery or admin operations. The five routes in `backend/app/partner_application.py` share the prefix `/api/v1/partner/application`.

| Method and path | Result |
| --- | --- |
| POST /start | Create one pending, offline partner using existing registration. |
| POST /resume | Check credentials for pending or rejected applicants. Five failed attempts trigger a 15-minute login lock. |
| GET /me | Return account details, feedback and document count. No password, file bytes or session tokens. |
| PATCH /profile | Save the contact number and agreed partner fields until document submission. |
| POST /documents | Link a government ID and optional licence in one submission. Reject duplicate submissions. |

The two agreed optional embedded fields are `users.partner.date_of_birth` (YYYY-MM-DD text) and `users.partner.vehicle_available` (true or false). Existing accounts can omit them. No new business collection is created. Mobile numbers are stored as contact data only. Neither email nor mobile ownership is verified by this milestone.

MongoDB GridFS stores the file bytes. The existing files collection stores private metadata under random filenames and links to GridFS. Each file is limited to 5 MB. The server checks file signatures and declared types for PDF, PNG and JPEG. This is not malware scanning or identity validation. The existing admin media API can read these records. Only metadata links and the partner update are transactional. Storage failures with an uncertain outcome can leave unlinked bytes for later cleanup.

## Team handoff

- Rahul's current approval check still requires a vehicle type and number. Do not invent values to bypass it. A pending account can appear in the admin list before it has submitted documents. Coordinate review readiness, licence requirements and individual document decisions with Rahul.
- Rejected applicants can read the recorded reason. Replacement and resubmission still need the agreed review workflow. Both vehicle answers are saved without granting approval.
- Coordinate verified login methods with Akash's separate customer authentication work before integrating them. The application session is separate from approved delivery access.
- The branch includes the Day 1 commits. When ready to publish, review all changes against the latest main and open one pull request for both days.

## Test coverage

Use the disposable replica set and fixture in [the partner setup guide](PARTNER_START.md). The backend tests cover old accounts, role isolation, date validation, saved progress, concurrent submission, private admin access, failed passwords and invalidated sessions. The browser suite exercises applicant submission and the approved rider journey. It writes fictional test data and should only be run against the disposable fixture.

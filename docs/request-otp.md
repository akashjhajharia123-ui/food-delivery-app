# Request a mobile one-time password

**Implemented in the backend. Connected mobile mode uses the backend.**

`POST /api/v1/auth/otp/request` is public. A first-time visitor and a returning customer receive the same response. Verification is a separate step. It can sign in existing customers or create a new mobile account with an optional name.

## Example request

```http
POST /api/v1/auth/otp/request
Content-Type: application/json
Idempotency-Key: 3982946b-a78c-4454-9b2e-d635a4616eac

{
  "phone": "9876543210",
  "device_id": "550e8400-e29b-41d4-a716-446655440000"
}
```

Use test data only. Accept an Indian mobile number with an optional +91 prefix and spaces. Check that the remaining ten digits start with 6, 7, 8 or 9. Use a single +91 representation internally. Require a UUID for the browser or app installation. The server determines the source IP. The device ID can change and does not prove identity.

## Success

```json
{
  "success": true,
  "message": "OTP sent successfully",
  "data": {"verification_id": "e435d8cb-8fc0-4035-8e47-c00ffb323752", "expires_in": 300, "resend_after": 30}
}
```

Times are in seconds. Never return the code or reveal whether an account exists. Keep the temporary verification ID for the verify step. A successful resend replaces that ID.

## Sending and retrying

- Use a random six-digit code that expires in five minutes. Each successful intentional resend replaces the previous code and restarts the five minutes. A successful verification consumes it once.
- Allow 5 sends per device and number pair, 10 per number and 50 per IP over the preceding 60 minutes. Require a 30-second gap between sends. A rejected request does not extend a block. A sending limit alone leaves a valid code usable.
- Five incorrect verification attempts block sending and verifying mobile login codes for 15 minutes. Resending preserves the attempt count. Block expiry clears incorrect attempts and leaves hourly limits in effect. Existing sessions and linked email login remain available.
- An intentional click gets a new retry key. A network retry uses the same key. Repeating the same request returns the prior outcome without sending another message, restarting timers or using another allowance. Supply a UUID in Idempotency-Key. Outcomes are replayed for one hour. A different phone or device with the same key returns 409.
- A confirmed delivery failure invalidates the undelivered code. Allow a retry after 10 seconds. Exclude failed delivery from successful-send counts and separately limit failed requests.

## Database rules

| Collection | Responsibility |
| --- | --- |
| `otp_codes` | One record per number and purpose. Store a keyed hash, expiry, verification attempts and block time. |
| `rate_limits` | Track rolling limits for phone, device and IP. Keep relevant history across code expiry. |
| `fake_outbox` | One encrypted message per successful demo send, readable in the requesting browser while the challenge is active. Remove OTP messages after 24 hours. |

No customer record is created by this request. Check expiry during verification. MongoDB automatic cleanup can occur later. Mask phone numbers in server logs and omit codes and passwords.

## Errors

```json
{
  "success": false,
  "error_code": "OTP_COOLDOWN",
  "message": "Please wait before requesting another OTP.",
  "retry_after": 20
}
```

Use `retry_after` for timed restrictions. If several limits apply, return the longest remaining wait. Keep the exact limiting source internal.

| Condition | Code |
| --- | --- |
| Malformed number | `INVALID_PHONE` |
| Missing or invalid device ID | `INVALID_DEVICE_ID` |
| Resend too soon | `OTP_COOLDOWN` |
| Hourly limit reached | `OTP_RATE_LIMITED` |
| Too many incorrect codes | `OTP_VERIFICATION_BLOCKED` |
| Confirmed message delivery failure | `OTP_DELIVERY_FAILED` |
| Unexpected server failure | `INTERNAL_SERVER_ERROR` |

## Test coverage and remaining verification work

Run manual checks and automated tests for valid and malformed input, duplicate and simultaneous requests, matching responses for new and existing numbers, resend at the 30-second boundary, previous code invalidation, expiry, the fifth wrong attempt, overlapping limits, rolling window expiry and delivery or database failure. Verify that the code never appears in logs or API responses.


Use a separate random OTP_SECRET of at least 32 characters in the local environment. Do not reuse JWT_SECRET. The OTP hash uses this new secret. The demo outbox uses the existing encryption helper. MongoDB must support transactions so sending and updating limits succeed or fail together. The simulator counts up to five failed sends per scope per hour. If the database itself fails, the transaction rolls back.

## Verify a code

Send POST /api/v1/auth/otp/verify with the latest verification_id and a six-digit code as text, including any leading zeros. The server takes the phone number from the challenge.

A successful response includes data.result (created or signed_in) and data.user. A new customer is active with no name or email yet. The browser receives an HttpOnly cookie, inaccessible to page scripts, lasting seven days by default. GET /api/v1/auth/me checks the session. POST /api/v1/auth/logout clears the browser cookie.

An invalid, expired, consumed or replaced challenge cannot sign in. Five incorrect entries block both sending and verifying for 15 minutes, including across resends. A database transaction consumes the challenge together with account creation. Only active customers with a previously verified number can use mobile login on an existing account. If an email account holds an unverified number, use email login until account linking is implemented.

Connected mobile mode uses GET /api/v1/demo/inbox on loopback with an allowed browser origin and a signed, short-lived inbox cookie. Set DEMO_SMS_ENABLED only for isolated testing with dummy data. Anyone able to request a new demo SMS can see their own requested code for that number. This is unsuitable for real authentication.

PATCH /api/v1/customer/profile saves the signed-in customer's name. GET /api/v1/auth/customer-session returns the current customer or null on page load. Guest cart transfer and account linking remain separate tasks.

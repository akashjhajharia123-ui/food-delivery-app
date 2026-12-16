# Request a mobile one-time password

**Planning specification · Pending implementation**

`POST /api/v1/auth/otp/request` is public. A first-time visitor and a returning customer receive the same response. The verification step determines whether to sign in or request registration details.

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
  "data": {"expires_in": 300, "resend_after": 30}
}
```

Times are in seconds. Never return the code or reveal whether an account exists. The verification step uses the phone number, the purpose determined by the server and the submitted code. There is no separate verification ID.

## Sending and retrying

- Use a random six-digit code that expires in five minutes. Each successful intentional resend replaces the previous code and restarts the five minutes. A successful verification consumes it once.
- Allow 5 sends per device and number pair, 10 per number and 50 per IP over the preceding 60 minutes. Require a 30-second gap between sends. A rejected request does not extend a block. A sending limit alone leaves a valid code usable.
- Five incorrect verification attempts block sending and verifying mobile login codes for 15 minutes. Resending preserves the attempt count. Block expiry clears incorrect attempts and leaves hourly limits in effect. Existing sessions and linked email login remain available.
- An intentional click gets a new retry key. A network retry uses the same key. Repeating the same request returns the prior outcome without sending another message, restarting timers or using another allowance. The header name in the example is proposed. Review key storage and concurrent retries before coding.
- A confirmed delivery failure invalidates the undelivered code. Allow a retry after 10 seconds. Exclude failed delivery from successful-send counts and separately limit failed requests.

## Planned database work

| Collection | Responsibility |
| --- | --- |
| `otp_codes` | One record per number and purpose. Store a keyed hash, expiry, verification attempts and block time. |
| `rate_limits` | Track rolling limits for phone, device and IP. Keep relevant history across code expiry. |
| `fake_outbox` | One encrypted message per successful demo send, readable in a restricted local inbox. Remove OTP messages after 24 hours. |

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

## Planned tests

Run manual checks and automated tests for valid and malformed input, duplicate and simultaneous requests, matching responses for new and existing numbers, resend at the 30-second boundary, previous code invalidation, expiry, the fifth wrong attempt, overlapping limits, rolling window expiry and delivery or database failure. Verify that the code never appears in logs or API responses.

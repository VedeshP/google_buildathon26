---
name: payment-rails
description: The PaymentRail interface and its adapters (mock UPI switch, Razorpay test mode, Cashfree sandbox). Load when touching saakshi/rails/ or anything that moves (fake) money.
---

# Payment rails

`saakshi/rails/base.py` defines `PaymentRail` with three calls, all in paise:

- `charge(order_ref, amount_paise, payer_vpa, payee_vpa)`: a customer pays a merchant.
- `refund(payment_id, amount_paise)`.
- `payout(vpa, amount_paise, purpose, idempotency_key)`: money to any VPA.

`PAYMENT_RAIL=mock|razorpay` picks the adapter (`get_rail()`). `razorpay` returns a
`FallbackRail(RazorpayRail, MockRail)`: it falls back to the mock switch only when Razorpay
cannot be used at all (not configured, feature not enabled, network) — never after a real
decline — and records `raw["fallback_reason"]` with `rail="mock"`. Guard always runs first;
a rail never sees a blocked payment. The returned `RailResult.ref_id` is stored as
`CaseFile.rail_ref`.

## Mock UPI switch (`saakshi/rails/mock_upi.py`)

FastAPI app on port 8090 that simulates NPCI routing between VPAs. Honours
idempotency keys, fails `fail@mock`, adds `MOCK_RAIL_DELAY_MS`, and exposes
`GET /ledger` for the website. Default for local dev, tests and the demo fallback.

## Razorpay test mode

- Keys start with `rzp_test_`; same `https://api.razorpay.com` host.
- `charge`: create an order (`POST /v1/orders`, amount in paise), then
  `POST /v1/payments/create/upi` with `upi.flow="intent"`. In test mode no UPI app is
  opened; the **amount decides the outcome**. ₹1 (100 paise) is the documented
  success amount; amounts like 104, 201, 204, 301, 302, 404 paise trigger failures.
  Check whether a non-reserved amount such as 89900 succeeds on your account
  before relying on it.
- UPI Collect is deprecated from 28 Feb 2026 for most merchants; use Intent.
- `refund`: `POST /v1/payments/{id}/refund`. Rejected above the captured amount.
- Razorpay PG always settles to **our** merchant account; it cannot pay an
  arbitrary VPA. Payee-swap attacks therefore route through `payout`: RazorpayX
  test mode if the account has it, otherwise the mock UPI switch.
- Verify every webhook signature with `RAZORPAY_WEBHOOK_SECRET`.

Never read or print `.env`. Load keys with `os.environ`.

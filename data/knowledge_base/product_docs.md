# Product Technical Documentation & Known Issues

## 1. Billing and Wallet Module (`PaymentService`)
- In-app purchases and wallet top-ups are processed through an external payment gateway and verified by `PaymentService`.
- Common failure mode: If a gateway callback arrives before the order record is committed in the database, or if a network timeout occurs during verification, the order may stay in `pending` state or trigger an unhandled exception that crashes the app.
- Investigation checklist: Inspect `PaymentService.verify_transaction` logs, verify transaction `idempotency_key` handling, and check gateway webhook retry timestamps.

## 2. Authentication and OTP Module (`AuthService`)
- User sign-in and account recovery rely on one-time passwords (OTP) delivered via an SMS provider.
- Common failure mode: Provider rate limits, carrier delays, or queue backlogs during peak traffic can cause delayed or missing OTP codes.
- Investigation checklist: Check OTP dispatch queue latency, SMS gateway HTTP status/error codes, and per-user rate-limit counters.

## 3. Network and Caching Module (`NetworkClient`)
- Feed items and user data are fetched from backend APIs and cached locally for offline resilience.
- Common failure mode: Transient connection drops without graceful error handling can leave UI lists empty or stall state updates without showing a clear retry message.
- Investigation checklist: Review `try/except` network error boundaries in `NetworkClient`, cache fallback behavior, and UI error state transitions.

## 4. UI, Performance, and Feature Requests
- Visual layout tweaks, dark mode support, and exportable reports are tracked in the product backlog and prioritized by user impact and engineering effort.
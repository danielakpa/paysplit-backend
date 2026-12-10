# PaySplit — System Architecture

## 1. Overview

PaySplit is a backend financial application designed to automate the distribution of confirmed salary deposits according to user-defined allocation rules.

Users can allocate portions of their salary to personal wallets and verified beneficiaries. Any unallocated amount remains in the user's salary collection account.

The system is designed around financial correctness, transaction traceability, idempotency, security, and payment-provider independence.

Its architecture separates user management, salary allocation, financial execution, ledger accounting, and external payment processing into distinct application responsibilities.

## 2. Technology Stack

| Component | Technology |
|---|---|
| Programming Language | Python 3.12+ |
| Backend Framework | Django 6.1 |
| API Framework | Django REST Framework |
| Database | PostgreSQL 16+ |
| Authentication | JWT |
| API Documentation | drf-spectacular, Swagger UI, ReDoc |
| Testing | Django Test Framework |
| Payment Processing | Provider abstraction and sandbox integration |

## 3. Application Structure

The project is organised into three main Django applications.

### config/

Responsible for project-level configuration and integration.

Responsibilities include:

- Django settings.
- Root URL routing.
- Application registration.
- Middleware configuration.
- Database configuration.
- API schema and documentation routes.
- Authentication configuration.
- Environment-based settings.

### users/

Responsible for user identity, authentication, and verification.

Responsibilities include:

- User registration.
- Email verification.
- Authentication.
- Phone number verification.
- KYC records.
- BVN/NIN verification workflows.
- KYC review and administration.
- User financial overview.

### finance/

Responsible for financial operations and payment processing.

Responsibilities include:

- Salary collection accounts.
- Salary deposits.
- Wallets.
- Beneficiaries.
- Salary split rules.
- Salary split calculations.
- Financial execution.
- Double-entry ledger.
- Payment provider abstraction.
- Beneficiary transfer processing.
- Webhook processing.
- Payment reconciliation.
- Financial notifications.
- Financial administration.

## 4. High-Level Financial Flow

The main salary distribution workflow follows these steps:

1. A user registers and completes the required verification process.
2. The user's KYC application is reviewed.
3. An eligible user receives a salary collection account through the configured payment provider.
4. The user creates wallets, beneficiaries, and salary allocation rules.
5. A salary deposit notification is received through a provider webhook.
6. The webhook signature and event data are validated.
7. A confirmed salary deposit is recorded.
8. The salary split engine calculates the proposed allocations.
9. The financial execution service processes eligible allocations.
10. Confirmed financial movements are recorded in the ledger.
11. Beneficiary transfers are processed through the configured payment provider.
12. Payment outcomes are reconciled using provider responses and callbacks.
13. Any unallocated salary remains in the collection account.
14. Relevant financial events can trigger user notifications and transactional emails.

## 5. Provider Architecture

PaySplit separates financial business logic from payment-provider implementations.

Provider responsibilities are exposed through provider interfaces and implementations.

The architecture supports:

- Payment provider abstraction.
- Provider selection based on supported country and currency.
- Sandbox provider implementation.
- Virtual account provisioning.
- Beneficiary transfer initiation.
- Webhook signature verification.
- Provider transaction status checks.
- Payment reconciliation.

The current configured launch environment supports Nigeria using NGN and sandbox payment processing.

Additional providers can be introduced through the provider abstraction without placing provider-specific business logic inside the salary split engine or ledger.

## 6. Salary Split Engine

The salary split engine calculates how a confirmed salary deposit should be distributed.

Supported allocation types include:

- Fixed amount allocations.
- Percentage-based allocations.

Rules are processed according to configured priorities. Earlier-created rules take precedence when priorities are equal.

Percentage allocations are calculated against the original salary amount.

Fixed allocations are skipped when the available amount is insufficient, according to the allocation policy.

The engine is designed to:

- Prevent allocations from exceeding available funds.
- Preserve unallocated salary.
- Apply allocation priorities consistently.
- Validate allocation amounts.
- Generate a proposed allocation result.

Previewing a split does not itself post financial transactions.

## 7. Financial Execution

The financial execution service processes allocations produced by the salary split engine.

Its responsibilities include:

- Validating salary deposits.
- Checking financial eligibility.
- Preventing duplicate executions.
- Posting confirmed salary deposits to the ledger.
- Processing wallet allocations.
- Reserving funds for beneficiary transfers.
- Recording allocation outcomes.
- Updating split execution status.
- Supporting safe repeated execution.

Beneficiary allocations are not considered completed external transfers merely because funds have been reserved.

External payment confirmation is handled separately through the payment processing and reconciliation services.

Database transactions and row-level locking are used where required to protect concurrent financial operations.

## 8. Double-Entry Ledger

The ledger provides the accounting record of financial movements within PaySplit.

It records balanced debit and credit entries for posted financial transactions.

Core accounting principles include:

- Every posted transaction must balance.
- Ledger entries are treated as immutable historical records.
- Account balances are derived from ledger entries.
- Idempotency keys protect against duplicate financial postings.
- Reversals are represented by new accounting entries rather than modifications to historical entries.
- Financial transactions must respect account ownership and accounting boundaries.

The ledger provides a traceable record of financial movements and supports balance verification and reconciliation.

## 9. Beneficiary Payment Processing

Beneficiary transfers are handled separately from internal salary allocation.

The payment workflow includes:

1. Validate the beneficiary and allocation.
2. Confirm the allocation belongs to the authenticated user's financial records.
3. Verify beneficiary ownership and verification status.
4. Confirm that funds have been reserved.
5. Create a payment attempt before contacting the provider.
6. Submit the transfer using a stable payment reference.
7. Record the provider response.
8. Process confirmed payment outcomes.
9. Reconcile uncertain outcomes against the provider's transaction status.

Payment attempts maintain their own status and reference information.

Uncertain outcomes are not automatically treated as successful or failed.

A new payment must not be initiated simply because an earlier provider request timed out.

## 10. Webhooks and Reconciliation

PaySplit receives provider events for salary deposits and beneficiary transfers.

Webhook processing includes:

- Signature verification.
- Payload validation.
- Event identification.
- Duplicate-event protection.
- Provider-reference validation.
- Transaction status updates.
- Ledger settlement or release of reserved funds where appropriate.
- Handling of uncertain and reversed transfer outcomes.

Reconciliation checks payment attempts against provider transaction statuses.

The reconciliation process is designed to:

- Identify pending payment attempts.
- Investigate unknown payment outcomes.
- Recover payment information where supported by the provider's capabilities.
- Validate returned references, amounts, and currencies.
- Apply confirmed payment outcomes.
- Prevent duplicate financial execution.

Unknown or uncertain payment outcomes must not automatically be treated as successful or failed.

## 11. Manual Salary Processing

Users can preview a proposed salary split before confirming manual execution.

Confirmation uses a signed, time-limited token tied to the user, deposit, and previewed allocation details.

If the allocation rules change after preview, the confirmation is rejected as stale.

Repeated execution requests are protected against duplicate financial processing.

## 12. Notifications

PaySplit includes an event-driven notification component for important user activities.

Supported notification events include:

- Completed salary split execution.
- Failed beneficiary transfers.
- KYC approval.
- KYC rejection.

The notification component supports:

- In-app notifications.
- Read and unread notification tracking.
- Unread notification counts.
- Notification deduplication.
- Transactional email delivery where configured.

Notification delivery failures are logged separately from the underlying financial transaction so that notification problems do not silently change financial outcomes.

## 13. Administration

The administration interface supports:

- User and financial overview.
- KYC application review.
- Salary deposit monitoring.
- Ledger monitoring.
- Split execution monitoring.
- Payment attempt monitoring.
- Webhook event monitoring.
- Controlled sandbox salary pay-ins.

Sensitive account information and provider payloads should be excluded or masked in administrative displays.

Administrative actions affecting sensitive financial or verification records should be restricted to authorized personnel.

Sandbox salary pay-ins use the normal webhook processing and split execution flow rather than directly modifying ledger balances.

## 14. Security and Financial Integrity

The system applies security and financial integrity protections, including:

- Authentication for protected API endpoints.
- Ownership checks for user financial records.
- KYC eligibility checks.
- Signed webhook verification.
- Idempotent financial operations.
- Database transactions and row-level locking where required.
- Immutable ledger history.
- Validation of financial input data.
- Masking of sensitive account information.
- Restricted administrative actions.
- Environment-based secret configuration.

These controls are intended to protect financial operations from unauthorized access, invalid inputs, duplicate processing, and inconsistent transaction states.

## 15. Current Scope and Limitations

The current implementation is configured for NGN and sandbox payment processing.

It demonstrates backend financial workflows, including:

- Salary deposit processing.
- Configurable salary distribution.
- Internal wallet allocation.
- Beneficiary payment processing.
- Double-entry ledger operations.
- Payment webhook handling.
- Payment reconciliation.
- Financial notifications.
- API documentation.

It should not be represented as a fully production-connected banking or payment service.

Production deployment requires appropriate payment-provider agreements, production credentials, compliance approval, operational monitoring, security review, and end-to-end validation with the selected provider.
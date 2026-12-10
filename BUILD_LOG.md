# PaySplit — Build Log

## 1. Project Overview

PaySplit is a backend financial application designed to automate salary distribution into user-defined wallets and beneficiaries.

The system allows users to configure salary allocation rules that determine how confirmed salary deposits are distributed.

PaySplit focuses on:

- Financial integrity.
- Reliable transaction processing.
- Double-entry accounting.
- Payment-provider integration.
- Idempotency.
- Payment reconciliation.
- Security and auditability.

The backend is developed using Python, Django, Django REST Framework, and PostgreSQL.

---

## 2. Technology Stack

| Technology | Purpose |
|---|---|
| Python 3.12 | Backend programming language |
| Django 6.1 | Backend framework |
| Django REST Framework | REST API development |
| PostgreSQL 16 | Relational database |
| JWT | Authentication |
| drf-spectacular | OpenAPI schema generation |
| Swagger UI | Interactive API documentation |
| ReDoc | API reference documentation |
| Django Test Framework | Automated testing |

---

## 3. Implemented Features

### 3.1 Authentication and User Management

Implemented:

- User registration.
- Email verification.
- Email and phone-based authentication.
- JWT access tokens.
- Token refresh.
- Phone OTP verification.
- User profile management.

### 3.2 KYC Verification

Implemented:

- KYC application records.
- BVN/NIN verification workflows.
- KYC status management.
- Administrative review.
- Approval and rejection.
- Reviewer tracking.
- Verification timestamps.

### 3.3 Financial Eligibility

Implemented financial eligibility controls, including:

- KYC status validation.
- Salary account status checks.
- Financial operation eligibility checks.
- Restrictions on operations for ineligible users.

### 3.4 Salary Collection Accounts

Implemented:

- Salary collection account management.
- Virtual account provisioning abstraction.
- Provider selection based on supported country and currency.
- NGN sandbox account provisioning.

### 3.5 Wallet Management

Implemented:

- Wallet records.
- Ledger account associations.
- Currency validation.
- Wallet allocation processing.
- Financial balance tracking.

### 3.6 Beneficiary Management

Implemented:

- Beneficiary records.
- Beneficiary ownership validation.
- Account information protection.
- Verification status management.
- Transfer destination validation.
- Bank recipient integration.

### 3.7 Split Rule Management

Implemented:

- Fixed-amount allocation rules.
- Percentage-based allocation rules.
- Allocation priorities.
- Destination validation.
- Rule creation and management.
- Allocation validation.

### 3.8 Salary Split Engine

Implemented:

- Salary allocation calculations.
- Priority-based allocation processing.
- Percentage calculations against the original salary amount.
- Fixed allocation handling.
- Insufficient-funds handling.
- Remaining salary preservation.
- Salary split preview.

### 3.9 Double-Entry Ledger

Implemented:

- Debit and credit entries.
- Ledger transaction management.
- Balanced financial postings.
- Idempotent ledger operations.
- Ledger-based balance calculation.
- Immutable ledger records.
- Transaction reversal support.
- Financial statements.

### 3.10 Financial Execution

Implemented:

- Confirmed salary deposit processing.
- Wallet allocation execution.
- Beneficiary fund reservation.
- Allocation status tracking.
- Duplicate execution protection.
- Database transaction management.
- Row-level locking where required.

### 3.11 Payment Provider Integration

Implemented:

- Payment provider abstraction.
- Sandbox payment provider.
- Paystack integration.
- Virtual account provisioning interfaces.
- Beneficiary payment initiation.
- Provider status checks.
- Webhook signature verification.
- Payment attempt tracking.

### 3.12 Automatic and Manual Salary Processing

Implemented:

- Automatic processing following confirmed salary deposits.
- Manual salary split preview.
- Signed confirmation tokens.
- Confirmation expiry.
- Stale-preview protection.
- Idempotent repeated execution.

### 3.13 Payment Reconciliation

Implemented:

- Pending payment tracking.
- Unknown payment outcome handling.
- Provider status reconciliation.
- Payment reference validation.
- Amount and currency validation.
- Duplicate payment protection.
- Conservative handling of uncertain provider responses.

### 3.14 Notifications

Implemented:

- Salary split completion notifications.
- Failed beneficiary transfer notifications.
- KYC approval notifications.
- KYC rejection notifications.
- In-app notification records.
- Read and unread status.
- Unread notification counts.
- Notification deduplication.
- Transactional email delivery support.

### 3.15 Administration

Implemented:

- User financial overview.
- KYC review interface.
- Financial record monitoring.
- Ledger monitoring.
- Payment attempt monitoring.
- Webhook event monitoring.
- Sandbox salary pay-in.
- Sensitive information masking.

### 3.16 API Documentation

Implemented:

- OpenAPI schema generation.
- Swagger UI.
- ReDoc.
- Authentication documentation.
- Finance endpoint documentation.
- Webhook endpoint documentation.

---

## 4. Automated Testing Progress

Automated testing has been performed throughout development to verify application functionality and financial processing behaviour.

### 4.1 Historical Full Test Run

An earlier full test run completed successfully:

```text
Found 236 test(s).
Ran 236 tests in 263.477s

OK
```

### 4.2 Focused Notification and Beneficiary Tests

A subsequent focused test run completed successfully:

```text
Found 39 test(s).
Ran 39 tests in 52.986s

OK
```

The run covered notification functionality, beneficiary payment processing, and beneficiary webhook handling.

### 4.3 Focused Financial Tests

A later focused financial test run completed successfully:

```text
Found 31 test(s).
Ran 31 tests in 36.695s

OK
```

The run covered beneficiary payment and webhook processing.

### 4.4 Latest Complete Test Run

The latest complete test suite was executed using:

```bash
python manage.py test --keepdb --verbosity 1
```

Result:

```text
Found 478 test(s).
Using existing test database for alias 'default'...
System check identified no issues (0 silenced).

Ran 478 tests in 806.683s

OK
```

**Final result: 478 tests passed.**

The test suite completed without test failures.

### 4.5 Test Verification Notes

The test runs listed above are separate executions. Their test counts must not be added together to calculate the number of unique tests.

The latest complete run is the most current overall test result.

### 4.6 API Documentation Warnings

During the latest test run, drf-spectacular reported non-fatal schema-generation warnings.

These included:

- Some `APIView` classes did not expose serializer information that drf-spectacular could automatically infer.
- A profile serializer method had an unresolved return type hint.
- Some generated operation IDs had naming collisions, which drf-spectacular resolved using numerical suffixes.

These warnings did not cause the automated test suite to fail.

They remain documentation-quality improvements to address before final API documentation verification.

---

## 5. Financial Integrity and Reliability

PaySplit incorporates safeguards designed to protect financial operations.

These include:

- Database transactions.
- Row-level locking where required.
- Idempotent financial posting.
- Duplicate payment event protection.
- Stable payment references.
- Ledger balance validation.
- Payment attempt tracking.
- Provider status reconciliation.
- Protection against repeated split execution.
- Conservative handling of uncertain payment outcomes.

The objective is to prevent duplicate financial movements, preserve accurate transaction records, and ensure that uncertain payment outcomes are reconciled before further action is taken.

Automated test success is an important verification milestone, but it does not independently establish production financial safety.

---

## 6. Current Development Status

The core backend functionality has been implemented.

The latest complete automated test run passed all 478 discovered tests.

### Completed Milestones

- Core Django backend structure.
- User registration and authentication.
- KYC workflows.
- Financial eligibility checks.
- Salary collection account functionality.
- Wallet management.
- Beneficiary management.
- Salary split rules.
- Salary split engine.
- Double-entry ledger.
- Financial execution safeguards.
- Payment provider integration.
- Webhook processing.
- Payment reconciliation.
- Notification functionality.
- API documentation infrastructure.
- Automated test suite execution.

### Remaining Delivery Work

- Review and resolve API schema-generation warnings.
- Verify the final OpenAPI specification.
- Complete the assessment requirement audit.
- Review security and deployment configuration.
- Complete production environment preparation.
- Deploy to Render.
- Verify deployed endpoints and application behaviour.

---

## 7. Deployment and Production Considerations

The project currently demonstrates sandbox-based payment processing alongside Paystack integration.

The implemented backend workflows include salary deposit processing, salary distribution, ledger operations, beneficiary payment processing, webhook handling, and reconciliation.

A passing automated test suite does not mean that live financial services are enabled or that the application is fully production-ready.

Production deployment requires:

- Payment provider onboarding and approval.
- Production API credentials.
- Appropriate regulatory and compliance review.
- Secure environment configuration.
- Database and backup configuration.
- HTTPS.
- Monitoring and operational logging.
- Security assessment.
- End-to-end testing with the selected payment provider.

---

## 8. Project Repository

**GitHub:** https://github.com/danielakpa/paysplit-backend

---

**PaySplit — Automated Salary Distribution Backend**
# PaySplit — Test Plan

## 1. Purpose

This document describes the automated testing strategy for PaySplit.

The objective is to verify the correctness, security, reliability, and financial integrity of the application's major components.

Testing focuses on:

- Authentication and user management.
- KYC and financial eligibility.
- Salary allocation and split execution.
- Double-entry ledger integrity.
- Wallet and beneficiary management.
- Payment provider integration.
- Webhook processing.
- Payment reconciliation.
- Notifications.
- Administrative functionality.
- API documentation.

The test suite is designed to identify functional errors, prevent duplicate financial operations, and verify that important financial safeguards behave as expected.

---

## 2. Testing Framework

The project uses the following testing tools and infrastructure:

| Tool | Purpose |
|---|---|
| Django TestCase | Automated application testing |
| Django test client | HTTP endpoint testing |
| Python unittest assertions | Test assertions |
| PostgreSQL test database | Database-backed testing |
| Mocking | Isolating external provider interactions |
| Django system checks | Configuration validation |
| drf-spectacular | OpenAPI schema generation and validation |

Tests are organised around the Django applications and their respective functionality.

External payment provider interactions are mocked where appropriate to allow predictable and repeatable testing.

---

## 3. Test Directory Structure

The main test modules are organised as follows:

```text
config/
    test_api_documentation.py

finance/
    tests/
        __init__.py
        test_admin.py
        test_admin_financial_monitoring.py
        test_admin_monitoring.py
        test_admin_salary_payin.py
        test_admin_salary_payin_ui.py
        test_beneficiary_payment.py
        test_beneficiary_webhook.py
        test_execution.py
        test_ledger.py
        test_manual_processing.py
        test_payment_reconciliation.py
        test_payment_service.py
        test_salary_webhook.py
        test_split_engine.py
        test_notifications.py

users/
    tests/
        __init__.py
        test_admin_dashboard.py
        test_kyc_admin.py
```

The structure above identifies the main test modules. Additional tests may exist in other application files or modules.

---

## 4. Test Coverage

### 4.1 Authentication and User Management

Verify:

- User registration.
- Email verification.
- Authentication requirements.
- JWT authentication.
- Token refresh.
- Phone OTP verification.
- User access restrictions.
- Protected endpoint access.

### 4.2 KYC Administration

Verify:

- Pending application review.
- KYC approval.
- KYC rejection.
- Rejection reason validation.
- Prevention of repeated review.
- Administrative permission checks.
- KYC status tracking.
- Financial eligibility restrictions.

### 4.3 Salary Split Engine

Verify:

- Fixed-amount allocation.
- Percentage-based allocation.
- Priority ordering.
- Equal-priority creation ordering.
- Insufficient-funds handling.
- Original salary percentage calculations.
- Currency validation.
- Remaining salary preservation.
- Invalid allocation handling.
- Duplicate execution protection.

### 4.4 Double-Entry Ledger

Verify:

- Balanced transaction posting.
- Rejection of unbalanced transactions.
- Idempotent posting.
- Balance calculations.
- Debit-normal account calculations.
- Customer account isolation.
- Ledger immutability.
- Transaction reversals.
- Reversal retry protection.
- Account statement history.

### 4.5 Financial Execution

Verify:

- Confirmed salary deposit posting.
- Wallet allocation.
- Beneficiary allocation reservation.
- Skipped allocation handling.
- Duplicate execution prevention.
- Financial eligibility validation.
- Transactional execution.
- Protection against duplicate financial postings.

### 4.6 Payment Provider Integration

Verify:

- Virtual account provisioning.
- Provider selection.
- Currency validation.
- Idempotency key handling.
- Beneficiary payment initiation.
- Provider response validation.
- Payment reference handling.
- Provider error handling.

### 4.7 Webhooks

Verify:

- Valid webhook signatures.
- Invalid signature rejection.
- Payload validation.
- Duplicate event protection.
- Provider reference validation.
- Salary deposit processing.
- Beneficiary transfer settlement.
- Failed event handling.
- Repeated webhook protection.

### 4.8 Payment Reconciliation

Verify:

- Provider status checks.
- Successful payment settlement.
- Failed payment handling.
- Unknown payment outcomes.
- Reference recovery.
- Amount mismatch rejection.
- Protection against unsafe retries.
- Duplicate settlement protection.

### 4.9 Beneficiary Payments

Verify:

- Beneficiary ownership.
- Beneficiary verification requirements.
- Allocation balance validation.
- Payment attempt creation.
- Stable payment references.
- Provider communication.
- Successful settlement.
- Failed transfer handling.
- Unknown provider outcomes.
- Duplicate terminal event protection.

### 4.10 Manual Salary Processing

Verify:

- Authentication requirements.
- Split preview.
- Confirmation token validation.
- Token expiry.
- Stale preview rejection.
- Duplicate execution prevention.
- Financial eligibility checks.

### 4.11 Notifications

Verify:

- Salary split completion notifications.
- Failed beneficiary transfer notifications.
- KYC approval notifications.
- KYC rejection notifications.
- Notification creation.
- Notification deduplication.
- Read and unread status.
- Unread notification counts.
- Mark-one-as-read functionality.
- Mark-all-as-read functionality.
- Email delivery handling.

### 4.12 Administration

Verify:

- Administrative page access.
- Financial record monitoring.
- Read-only financial records where applicable.
- Sensitive account number masking.
- Provider response protection.
- Sandbox salary pay-in permissions.
- Duplicate pay-in protection.
- Administrative authorization.

### 4.13 API Documentation

Verify:

- OpenAPI schema endpoint.
- Swagger UI endpoint.
- ReDoc endpoint.
- Documented authentication.
- Documented finance routes.
- Documented webhook routes.
- Request and response schema accuracy.
- Unique operation identifiers.

---

## 5. Running Tests

Activate the virtual environment before running tests.

### Run the Complete Test Suite

```bash
python manage.py test --keepdb --verbosity 1
```

### Run Finance Tests

```bash
python manage.py test finance.tests --keepdb -v 2
```

### Run User Tests

```bash
python manage.py test users.tests --keepdb -v 2
```

### Run API Documentation Tests

```bash
python manage.py test config.test_api_documentation --keepdb -v 2
```

### Run a Specific Test Module

For example:

```bash
python manage.py test finance.tests.test_ledger -v 2
```

### Run Beneficiary Payment and Webhook Tests

```bash
python manage.py test finance.tests.test_beneficiary_payment finance.tests.test_beneficiary_webhook --keepdb --verbosity 1
```

---

## 6. Django System Checks

Run:

```bash
python manage.py check
```

A successful system check should report:

```text
System check identified no issues (0 silenced).
```

---

## 7. OpenAPI Schema Validation

Generate and validate the API schema using:

```bash
python manage.py spectacular --file openapi.yaml --validate
```

The schema should accurately describe the available API endpoints, serializers, request parameters, response structures, and authentication requirements.

**Important:** The latest automated test run reported non-fatal drf-spectacular warnings involving serializer inference, a serializer method return type, and duplicate operation IDs.

These warnings did not cause the automated test suite to fail. However, they should be reviewed and resolved where appropriate before final API documentation verification.

---

## 8. Latest Recorded Test Results

### 8.1 Latest Complete Test Run

Command:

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

Preserving test database for alias 'default'...
```

**Result: 478 tests passed.**

The complete test suite finished successfully without test failures.

### 8.2 Earlier Complete Test Run

```text
Found 236 test(s).
Ran 236 tests in 263.477s

OK
```

### 8.3 Focused Notification and Beneficiary Test Run

```text
Found 39 test(s).
Ran 39 tests in 52.986s

OK
```

### 8.4 Focused Beneficiary Financial Test Run

```text
Found 31 test(s).
System check identified no issues (0 silenced).

Ran 31 tests in 36.695s

OK
```

### 8.5 Test Result Interpretation

The results above represent separate test executions at different stages of development.

Their test counts must not be added together to calculate the number of unique tests.

The latest complete test run, containing 478 discovered tests, is the current overall verification result.

---

## 9. Testing Limitations

The following limitations should be considered when interpreting test results:

- Payment processing includes sandbox functionality.
- Automated tests do not replace real payment provider integration testing.
- Mocked provider responses do not establish real-world payment settlement.
- Production webhook configuration has not been verified through live provider transactions.
- Production infrastructure, security, compliance, and operational monitoring require separate assessment.
- A passing automated test suite does not independently establish production readiness.
- API schema-generation warnings require separate review.

---

## 10. Acceptance Criteria

The following criteria define the expected verification requirements for the project.

| Requirement | Current status |
|---|---|
| All discovered automated tests pass | Passed — 478 tests |
| Django system checks report no issues | Passed |
| OpenAPI schema validation completes without errors | Pending final verification |
| Financial operations preserve ledger balance and idempotency | Covered by automated tests |
| Authentication and ownership restrictions are enforced | Covered by automated tests |
| Sensitive financial information is protected | Covered by automated tests |
| Payment provider integration is verified with live transactions | Pending |
| Production deployment is verified | Pending |

Acceptance should consider both automated test results and the outstanding verification requirements.

---

**PaySplit — Automated Salary Distribution Backend**
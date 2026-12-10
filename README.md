# PaySplit

### Automated Salary Distribution Backend

PaySplit is a financial technology backend designed to automate how individuals distribute their salaries across wallets and beneficiaries.

Instead of manually transferring money after receiving a salary, users can configure allocation rules that determine how their salary should be distributed. When a salary deposit is confirmed, PaySplit processes the configured allocations according to their priorities and financial rules.

The system is built with a strong focus on financial integrity, secure transaction processing, payment reliability, and auditability.

---

## Key Features

### Authentication and User Management
- User registration and authentication.
- Email verification.
- Phone number OTP verification.
- JWT-based authentication.
- User profile management.

### KYC and Financial Eligibility
- BVN/NIN verification workflows.
- KYC application management.
- Verification status tracking.
- Administrative approval and rejection.
- Financial eligibility checks.

### Salary Management
- Salary collection account management.
- Virtual account provisioning abstraction.
- Salary deposit tracking.
- Salary split preview.
- Automatic salary distribution.

### Wallets and Beneficiaries
- Wallet management.
- Beneficiary management.
- Beneficiary verification status.
- Bank recipient integration.
- Financial transaction tracking.

### Salary Split Engine
- Fixed-amount allocations.
- Percentage-based allocations.
- Priority-based allocation processing.
- Insufficient-funds handling.
- Unallocated salary preservation.
- Configurable salary distribution rules.

### Financial Infrastructure
- Double-entry ledger accounting.
- Transaction history.
- Financial statements and receipts.
- Idempotent financial operations.
- Payment attempt tracking.
- Payment reconciliation.
- Webhook processing.
- Duplicate transaction protection.

### Notifications
- Salary split completion notifications.
- Failed beneficiary transfer notifications.
- KYC approval and rejection notifications.
- In-app notifications.
- Read and unread notification tracking.
- Transactional email support.

### API Documentation
- OpenAPI specification.
- Swagger UI.
- ReDoc API documentation.

---

## Technology Stack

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

## Architecture

PaySplit follows a modular Django application structure.

```text
paysplit-backend/
│
├── config/
│   ├── settings.py
│   ├── urls.py
│   └── ...
│
├── users/
│   ├── models.py
│   ├── ...
│
├── finance/
│   ├── models.py
│   ├── ...
│
├── manage.py
├── requirements.txt
├── openapi.yaml
│
├── README.md
├── ARCHITECTURE.md
├── BUILD_LOG.md
├── TEST_PLAN.md
└── .env.example
```

The `users` application handles user-related functionality, authentication, and verification.

The `finance` application handles salary management, allocation rules, wallets, beneficiaries, payment processing, ledger operations, and notifications.

The `config` application contains the main Django project configuration.

---

## Getting Started

### Prerequisites

Ensure you have the following installed:

- Python 3.12 or later.
- PostgreSQL 16 or later.
- Git.
- pip.

### 1. Clone the Repository

```bash
git clone https://github.com/danielakpa/paysplit-backend.git
cd paysplit-backend
```

### 2. Create a Virtual Environment

```bash
python3 -m venv venv
```

Activate it:

```bash
source venv/bin/activate
```

### 3. Install Dependencies

```bash
pip install -r requirements.txt
```

### 4. Configure Environment Variables

Create your environment file:

```bash
cp .env.example .env
```

Configure the required environment variables, including:

- Django secret key.
- PostgreSQL database credentials.
- Payment provider credentials.
- Email service configuration.
- Other environment-specific settings.

Use the variable names defined in `.env.example`.

Never commit your `.env` file or expose private credentials.

### 5. Apply Database Migrations

```bash
python manage.py migrate
```

### 6. Run System Checks

```bash
python manage.py check
```

### 7. Start the Development Server

```bash
python manage.py runserver
```

The application will be available at:

```text
http://127.0.0.1:8000/
```

---

## API Documentation

PaySplit provides interactive API documentation.

| Resource | Endpoint |
|---|---|
| OpenAPI Schema | `/api/schema/` |
| Swagger UI | `/api/docs/` |
| ReDoc | `/api/redoc/` |

The OpenAPI specification is also maintained in:

```text
openapi.yaml
```

These resources help developers understand available endpoints, request parameters, response structures, and authentication requirements.

---

## Authentication

Protected API endpoints use JWT Bearer authentication.

Include the access token in the request header:

```http
Authorization: Bearer YOUR_ACCESS_TOKEN
```

Obtain an access token through the authentication endpoint and use the token refresh endpoint when necessary.

---

## Main API Operations

The following are key API operations exposed by the application.

### Authentication

| Method | Endpoint | Description |
|---|---|---|
| POST | `/api/auth/register/` | Register a user |
| GET | `/api/auth/verify-email/{token}/` | Verify email |
| POST | `/api/auth/login/` | Authenticate a user |
| POST | `/api/auth/token/refresh/` | Refresh JWT |
| POST | `/api/auth/phone/request-otp/` | Request phone OTP |
| POST | `/api/auth/phone/verify-otp/` | Verify phone OTP |
| POST | `/api/auth/kyc/submit/` | Submit KYC information |

### Salary Distribution

| Method | Endpoint | Description |
|---|---|---|
| GET | `/api/finance/deposits/{deposit_id}/split-preview/` | Preview salary allocations |
| POST | `/api/finance/deposits/{deposit_id}/run-split/` | Execute salary distribution |

### Payment Webhooks

| Method | Endpoint | Description |
|---|---|---|
| POST | `/api/finance/webhooks/{provider}/salary-deposits/` | Process salary deposit events |
| POST | `/api/finance/webhooks/{provider}/beneficiary-transfers/` | Process beneficiary transfer events |

For the complete API reference, consult the OpenAPI documentation.

---

## Financial Integrity

Financial correctness is central to PaySplit's design.

The backend incorporates the following safeguards:

- Double-entry ledger accounting.
- Transactional financial operations.
- Database locking where required.
- Idempotent financial posting.
- Duplicate execution protection.
- Stable payment references.
- Payment attempt tracking.
- Provider webhook verification.
- Payment status reconciliation.
- Protection against repeated salary split execution.
- Immutable ledger records and reversal-based corrections.

Percentage allocations are calculated against the original salary amount, while allocation priorities determine processing order.

When an allocation cannot be fulfilled according to the configured rules, the system preserves the appropriate remaining funds rather than silently creating an invalid financial movement.

---

## Automated Testing

PaySplit has an automated test suite covering important application functionality, including user management, financial operations, payment processing, webhook handling, notifications, and API documentation.

### Latest Full Test Result

```text
Found 478 test(s).

Ran 478 tests in 806.683s

OK
```

**Result: 478 tests passed.**

The test run also reported:

```text
System check identified no issues (0 silenced).
```

### Run the Test Suite

```bash
python manage.py test --keepdb --verbosity 1
```

Run individual application tests:

```bash
python manage.py test finance -v 2
```

```bash
python manage.py test users -v 2
```

Run API documentation tests:

```bash
python manage.py test config.test_api_documentation -v 2
```

---

## Payment Integration and Environment

PaySplit includes a payment-provider abstraction, sandbox processing, and Paystack integration.

The project demonstrates payment initiation, provider communication, webhook processing, payment status tracking, and reconciliation workflows.

Sandbox functionality should not be confused with live production payment processing. Live financial operations require appropriate provider onboarding, production credentials, regulatory compliance, and operational approval.

---

## Security Considerations

The application follows security practices intended to protect users and financial operations:

- Environment-based secret management.
- JWT authentication.
- Permission-controlled financial endpoints.
- Input and transaction validation.
- Payment webhook signature verification.
- Idempotent financial processing.
- Protection against duplicate payment execution.
- Sensitive information protection.

Production deployment should include HTTPS, secure database configuration, appropriate access controls, monitoring, and regular security reviews.

---

## Project Documentation

| Document | Description |
|---|---|
| `README.md` | Project overview and setup instructions |
| `ARCHITECTURE.md` | System architecture and financial workflows |
| `BUILD_LOG.md` | Development progress and implementation record |
| `TEST_PLAN.md` | Testing strategy and verification results |
| `openapi.yaml` | API specification |

---

## Repository

**GitHub:** https://github.com/danielakpa/paysplit-backend

---

**PaySplit — Automated Salary Distribution Backend**
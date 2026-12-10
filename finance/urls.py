from django.urls import path


from finance.dashboard_api import CustomerDashboardView

from finance.beneficiary_api import (
    BeneficiaryListCreateView,
    BeneficiaryDetailView,
    BeneficiaryBankResolveView,
    BeneficiaryCreateRecipientView,
)

from finance.notification_api import (
    NotificationListView,
    NotificationUnreadCountView,
    NotificationMarkReadView,
    NotificationMarkAllReadView,
)

from finance.split_rule_api import (
    SplitRuleListCreateView,
    SplitRuleDetailView,
)
from finance.transaction_api import (
    CustomerTransactionListView,
    CustomerTransactionDetailView,
    CustomerTransactionReceiptView,
    CustomerStatementView,
)
from finance.views import (
    salary_deposit_webhook,
    beneficiary_transfer_webhook,
    SalarySplitPreviewView,
    ManualSalarySplitView,
)
from finance.wallet_api import (
    WalletListCreateView,
    WalletDetailView,
)


urlpatterns = [
    path(
        "beneficiaries/",
        BeneficiaryListCreateView.as_view(),
        name="beneficiary-list-create",
    ),
    path(
        "beneficiaries/<int:beneficiary_id>/",
        BeneficiaryDetailView.as_view(),
        name="beneficiary-detail",
    ),
    path(
        "wallets/",
        WalletListCreateView.as_view(),
        name="wallet-list-create",
    ),
    path(
        "wallets/<int:wallet_id>/",
        WalletDetailView.as_view(),
        name="wallet-detail",
    ),
    path(
        "webhooks/<str:provider>/salary-deposits/",
        salary_deposit_webhook,
        name="salary-deposit-webhook",
    ),
    path(
        "webhooks/<str:provider>/beneficiary-transfers/",
        beneficiary_transfer_webhook,
        name="beneficiary-transfer-webhook",
    ),
    path(
        "deposits/<int:deposit_id>/split-preview/",
        SalarySplitPreviewView.as_view(),
        name="salary-split-preview",
    ),
    path(
        "deposits/<int:deposit_id>/run-split/",
        ManualSalarySplitView.as_view(),
        name="manual-salary-split",
    ),
    path(
        "split-rules/",
        SplitRuleListCreateView.as_view(),
        name="split-rule-list-create",
    ),
    path(
        "split-rules/<int:rule_id>/",
        SplitRuleDetailView.as_view(),
        name="split-rule-detail",
    ),
    path(
        "dashboard/",
        CustomerDashboardView.as_view(),
        name="customer-dashboard",
    ),
    path(
        "transactions/",
        CustomerTransactionListView.as_view(),
        name="customer-transaction-list",
    ),
    path(
        "transactions/<int:transaction_id>/",
        CustomerTransactionDetailView.as_view(),
        name="customer-transaction-detail",
    ),
    path(
        "transactions/<int:transaction_id>/receipt/",
        CustomerTransactionReceiptView.as_view(),
        name="customer-transaction-receipt",
    ),
    path(
        "statement/",
        CustomerStatementView.as_view(),
        name="customer-statement",
    ),

        path(
        "beneficiaries/<int:beneficiary_id>/resolve-bank/",
        BeneficiaryBankResolveView.as_view(),
        name="beneficiary-bank-resolve",
    ),
    path(
        "beneficiaries/<int:beneficiary_id>/create-recipient/",
        BeneficiaryCreateRecipientView.as_view(),
        name="beneficiary-create-recipient",
    ),

    path(
    "notifications/",
    NotificationListView.as_view(),
    name="notification-list",
),
path(
    "notifications/unread-count/",
    NotificationUnreadCountView.as_view(),
    name="notification-unread-count",
),
path(
    "notifications/<int:notification_id>/read/",
    NotificationMarkReadView.as_view(),
    name="notification-mark-read",
),
path(
    "notifications/mark-all-read/",
    NotificationMarkAllReadView.as_view(),
    name="notification-mark-all-read",
),
]
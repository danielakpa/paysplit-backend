import calendar
from datetime import date

from django.utils import timezone

from .models import SalaryPreference
from finance.models import SalaryDeposit, LedgerTransaction


def get_monthly_expected_date(year, month, expected_day):
    """Return the expected payday, clamped to the month's last day."""

    last_day = calendar.monthrange(year, month)[1]

    return date(
        year,
        month,
        min(expected_day, last_day),
    )


def get_next_month(year, month):
    """Return the next calendar month."""

    if month == 12:
        return year + 1, 1

    return year, month + 1


def get_salary_schedule(user, today=None):
    """
    Calculate the next expected salary and split dates.

    A confirmed, ledger-posted salary deposit in the current
    month advances the displayed expectation to next month.

    Expected dates never trigger financial execution.
    """

    today = today or timezone.localdate()

    try:
        preference = SalaryPreference.objects.get(user=user)
    except SalaryPreference.DoesNotExist:
        return {
            "expected_salary_day": None,
            "next_expected_salary_date": None,
            "next_expected_split_date": None,
            "status": "NOT_CONFIGURED",
            "salary_received_this_month": False,
            "is_estimate": True,
        }

    salary_received_this_month = SalaryDeposit.objects.filter(
        salary_account__user=user,
        status=SalaryDeposit.Status.CONFIRMED,
        confirmed_at__year=today.year,
        confirmed_at__month=today.month,
        ledger_transaction__isnull=False,
        ledger_transaction__status=LedgerTransaction.Status.POSTED,
    ).exists()

    if salary_received_this_month:
        year, month = get_next_month(
            today.year,
            today.month,
        )

        expected_date = get_monthly_expected_date(
            year,
            month,
            preference.expected_salary_day,
        )

        schedule_status = "UPCOMING"

    else:
        expected_date = get_monthly_expected_date(
            today.year,
            today.month,
            preference.expected_salary_day,
        )

        if expected_date <= today:
            schedule_status = "AWAITING_SALARY"
        else:
            schedule_status = "UPCOMING"

    return {
        "expected_salary_day": preference.expected_salary_day,
        "next_expected_salary_date": expected_date.isoformat(),
        "next_expected_split_date": expected_date.isoformat(),
        "status": schedule_status,
        "salary_received_this_month": salary_received_this_month,
        "is_estimate": True,
    }
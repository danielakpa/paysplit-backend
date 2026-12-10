from datetime import date
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings

from rest_framework.test import APIClient

from users.models import SalaryPreference
from users.salary_schedule import (
    get_monthly_expected_date,
    get_salary_schedule,
)


User = get_user_model()


@override_settings(TIME_ZONE="Africa/Lagos")
class SalaryPreferenceTests(TestCase):

    def setUp(self):
        self.user = User.objects.create_user(
            email="salary-preference@example.com",
            password="StrongPass123!",
        )

        self.other_user = User.objects.create_user(
            email="other-salary-preference@example.com",
            password="StrongPass123!",
        )

        self.client = APIClient()
        self.client.force_authenticate(self.user)

        self.url = "/api/auth/salary-preferences/"
        self.dashboard_url = "/api/finance/dashboard/"

    def test_salary_preference_requires_authentication(self):
        self.client.force_authenticate(user=None)

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 401)

    def test_get_returns_not_configured_when_no_preference_exists(self):
        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.data["status"],
            "NOT_CONFIGURED",
        )
        self.assertIsNone(
            response.data["expected_salary_day"],
        )
        self.assertIsNone(
            response.data["next_expected_salary_date"],
        )

    def test_customer_can_create_expected_salary_day(self):
        response = self.client.put(
            self.url,
            {"expected_salary_day": 25},
            format="json",
        )

        self.assertEqual(response.status_code, 201)
        self.assertEqual(
            response.data["expected_salary_day"],
            25,
        )

        self.assertTrue(
            SalaryPreference.objects.filter(
                user=self.user,
                expected_salary_day=25,
            ).exists()
        )

    def test_customer_can_update_expected_salary_day(self):
        SalaryPreference.objects.create(
            user=self.user,
            expected_salary_day=20,
        )

        response = self.client.patch(
            self.url,
            {"expected_salary_day": 28},
            format="json",
        )

        self.assertEqual(response.status_code, 200)

        preference = SalaryPreference.objects.get(
            user=self.user,
        )

        self.assertEqual(
            preference.expected_salary_day,
            28,
        )

    def test_expected_salary_day_must_be_at_least_one(self):
        response = self.client.put(
            self.url,
            {"expected_salary_day": 0},
            format="json",
        )

        self.assertEqual(response.status_code, 400)

    def test_expected_salary_day_cannot_exceed_31(self):
        response = self.client.put(
            self.url,
            {"expected_salary_day": 32},
            format="json",
        )

        self.assertEqual(response.status_code, 400)

    def test_expected_salary_day_is_required(self):
        response = self.client.put(
            self.url,
            {},
            format="json",
        )

        self.assertEqual(response.status_code, 400)

    def test_preference_is_scoped_to_authenticated_customer(self):
        SalaryPreference.objects.create(
            user=self.other_user,
            expected_salary_day=15,
        )

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.data["status"],
            "NOT_CONFIGURED",
        )

    def test_february_uses_last_day_for_payday_31(self):
        expected = get_monthly_expected_date(
            2027,
            2,
            31,
        )

        self.assertEqual(
            expected,
            date(2027, 2, 28),
        )

    def test_leap_year_february_uses_29_for_payday_31(self):
        expected = get_monthly_expected_date(
            2028,
            2,
            31,
        )

        self.assertEqual(
            expected,
            date(2028, 2, 29),
        )

    def test_april_uses_30_for_payday_31(self):
        expected = get_monthly_expected_date(
            2027,
            4,
            31,
        )

        self.assertEqual(
            expected,
            date(2027, 4, 30),
        )

    def test_schedule_reports_awaiting_salary_after_expected_day(self):
        SalaryPreference.objects.create(
            user=self.user,
            expected_salary_day=10,
        )

        schedule = get_salary_schedule(
            self.user,
            today=date(2027, 5, 15),
        )

        self.assertEqual(
            schedule["status"],
            "AWAITING_SALARY",
        )

        self.assertEqual(
            schedule["next_expected_salary_date"],
            "2027-05-10",
        )

        self.assertEqual(
            schedule["next_expected_split_date"],
            "2027-05-10",
        )

        self.assertTrue(schedule["is_estimate"])

    def test_schedule_reports_upcoming_before_expected_day(self):
        SalaryPreference.objects.create(
            user=self.user,
            expected_salary_day=25,
        )

        schedule = get_salary_schedule(
            self.user,
            today=date(2027, 5, 15),
        )

        self.assertEqual(
            schedule["status"],
            "UPCOMING",
        )

        self.assertEqual(
            schedule["next_expected_salary_date"],
            "2027-05-25",
        )

    @patch(
        "users.salary_preference_api.get_salary_schedule"
    )
    def test_saving_preference_does_not_execute_split(
        self,
        mocked_schedule,
    ):
        mocked_schedule.return_value = {
            "expected_salary_day": 25,
            "next_expected_salary_date": "2027-05-25",
            "next_expected_split_date": "2027-05-25",
            "status": "UPCOMING",
            "salary_received_this_month": False,
            "is_estimate": True,
        }

        with patch(
            "finance.services.execution."
            "FinancialExecutionService.execute_split"
        ) as mocked_execute:

            response = self.client.put(
                self.url,
                {"expected_salary_day": 25},
                format="json",
            )

            self.assertEqual(response.status_code, 201)
            mocked_execute.assert_not_called()

    def test_dashboard_includes_salary_and_split_schedule(self):
        SalaryPreference.objects.create(
            user=self.user,
            expected_salary_day=25,
        )

        response = self.client.get(self.dashboard_url)

        self.assertEqual(response.status_code, 200)

        self.assertIn("salary_schedule", response.data)
        self.assertIn("split_schedule", response.data)

        self.assertEqual(
            response.data["salary_schedule"]["expected_salary_day"],
            25,
        )

        self.assertEqual(
            response.data["split_schedule"]["status"],
            "UPCOMING",
        )

        self.assertTrue(
            response.data["split_schedule"]["is_estimate"]
        )
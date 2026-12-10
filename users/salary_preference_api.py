from django.db import transaction

from rest_framework import serializers, status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework_simplejwt.authentication import JWTAuthentication

from .models import SalaryPreference
from .salary_schedule import get_salary_schedule


class SalaryPreferenceSerializer(serializers.Serializer):

    expected_salary_day = serializers.IntegerField(
        min_value=1,
        max_value=31,
    )


class SalaryPreferenceView(APIView):
    """
    Manage the authenticated customer's expected monthly payday.

    These endpoints only manage scheduling preferences.
    They never initiate financial transactions.
    """

    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated]

    def get(self, request):
        return Response(
            get_salary_schedule(request.user),
            status=status.HTTP_200_OK,
        )

    def put(self, request):
        return self._save_preference(request)

    def patch(self, request):
        return self._save_preference(request)

    def _save_preference(self, request):
        serializer = SalaryPreferenceSerializer(
            data=request.data,
        )

        serializer.is_valid(raise_exception=True)

        expected_day = serializer.validated_data[
            "expected_salary_day"
        ]

        with transaction.atomic():
            preference, created = (
                SalaryPreference.objects.update_or_create(
                    user=request.user,
                    defaults={
                        "expected_salary_day": expected_day,
                    },
                )
            )

        schedule = get_salary_schedule(request.user)

        return Response(
            {
                "message": (
                    "Expected salary date created successfully."
                    if created
                    else "Expected salary date updated successfully."
                ),
                **schedule,
            },
            status=(
                status.HTTP_201_CREATED
                if created
                else status.HTTP_200_OK
            ),
        )
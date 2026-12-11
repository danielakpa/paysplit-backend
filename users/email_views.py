import logging

from datetime import timedelta

from django.contrib.auth.hashers import check_password
from django.db import transaction
from django.utils import timezone

from rest_framework.views import APIView
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework import status

from drf_spectacular.utils import extend_schema, OpenApiResponse
from .models import EmailVerification
from .email_services import generate_email_otp
from .email_serializers import (
    RequestEmailOTPSerializer,
    VerifyEmailOTPSerializer,
)

logger = logging.getLogger(__name__)


@extend_schema(auth=[{"jwtAuth": []}])
class RequestEmailOTPView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(
        auth=[{"jwtAuth": []}],
        tags=["Authentication"],
        summary="Request email verification OTP",
        description=(
            "Sends a six-digit verification code to the "
            "authenticated user's registered email address. "
            "The code expires after 10 minutes. "
            "A 60-second resend cooldown applies."
        ),
        request=RequestEmailOTPSerializer,
        responses={
            200: OpenApiResponse(description="OTP sent successfully."),
            400: OpenApiResponse(description="Email already verified."),
            429: OpenApiResponse(description="Resend cooldown active."),
            503: OpenApiResponse(description="Email delivery failed."),
        },
    )
    def post(self, request):
        user = request.user

        if user.is_email_verified:
            return Response(
                {"error": "Your email is already verified."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        cooldown_start = timezone.now() - timedelta(seconds=60)

        recently_requested = EmailVerification.objects.filter(
            user=user,
            created_at__gte=cooldown_start,
        ).exists()

        if recently_requested:
            return Response(
                {"error": "Please wait 60 seconds before requesting another OTP."},
                status=status.HTTP_429_TOO_MANY_REQUESTS,
            )

        try:
            generate_email_otp(user)

        except Exception:
            logger.exception(
                "Email OTP delivery failed for user %s.",
                user.pk,
            )
            return Response(
                {"error": "Unable to send verification email. Please try again later."},
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )

        return Response(
            {"message": "Email verification OTP sent successfully."},
            status=status.HTTP_200_OK,
        )


@extend_schema(auth=[{"jwtAuth": []}])
class VerifyEmailOTPView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(
        auth=[{"jwtAuth": []}],
        tags=["Authentication"],
        summary="Verify email using OTP",
        description=(
            "Verifies the authenticated user's email using "
            "the six-digit OTP sent to their registered address. "
            "Maximum five verification attempts."
        ),
        request=VerifyEmailOTPSerializer,
        responses={
            200: OpenApiResponse(description="Email verified successfully."),
            400: OpenApiResponse(description="Invalid, expired, or missing OTP."),
            429: OpenApiResponse(description="Maximum attempts exceeded."),
        },
    )
    def post(self, request):
        serializer = VerifyEmailOTPSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        otp = serializer.validated_data["otp"]

        with transaction.atomic():
            verification = (
                EmailVerification.objects
                .select_for_update()
                .filter(
                    user=request.user,
                    verified_at__isnull=True,
                )
                .order_by("-created_at")
                .first()
            )

            if verification is None:
                return Response(
                    {"error": "No pending email verification found. Request a new OTP."},
                    status=status.HTTP_400_BAD_REQUEST,
                )

            if verification.is_expired():
                verification.delete()
                return Response(
                    {"error": "OTP has expired. Request a new one."},
                    status=status.HTTP_400_BAD_REQUEST,
                )

            if verification.attempts >= 5:
                verification.delete()
                return Response(
                    {"error": "Maximum verification attempts exceeded. Request a new OTP."},
                    status=status.HTTP_429_TOO_MANY_REQUESTS,
                )

            verification.attempts += 1

            if not check_password(otp, verification.otp_hash):
                verification.save(update_fields=["attempts"])

                if verification.attempts >= 5:
                    verification.delete()
                    return Response(
                        {"error": "Maximum verification attempts exceeded. Request a new OTP."},
                        status=status.HTTP_429_TOO_MANY_REQUESTS,
                    )

                return Response(
                    {"error": "Invalid OTP."},
                    status=status.HTTP_400_BAD_REQUEST,
                )

            verification.verified_at = timezone.now()
            verification.save(
                update_fields=["attempts", "verified_at"]
            )

            user = request.user
            user.is_email_verified = True
            user.save(update_fields=["is_email_verified"])

        return Response(
            {"message": "Email verified successfully."},
            status=status.HTTP_200_OK,
        )
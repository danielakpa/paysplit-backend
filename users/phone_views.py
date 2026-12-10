from django.contrib.auth.hashers import check_password
from django.db import transaction
from django.utils import timezone

from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework_simplejwt.authentication import JWTAuthentication

from drf_spectacular.utils import extend_schema

from .models import PhoneVerification
from .phone_serializers import (
    PhoneNumberSerializer,
    VerifyPhoneOTPSerializer,
)
from .phone_services import generate_phone_otp
from .schema import (
    MessageResponseSerializer,
    PhoneOTPResponseSerializer,
    ErrorResponseSerializer,
)


class RequestPhoneOTPView(APIView):
    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated]

    @extend_schema(
        tags=["Phone Verification"],
        summary="Request phone verification OTP",
        description=(
            "Requests a six-digit OTP for the authenticated "
            "user's phone number. OTP expires after five minutes."
        ),
        request=PhoneNumberSerializer,
        responses={
            200: PhoneOTPResponseSerializer,
            400: ErrorResponseSerializer,
        },
    )
    def post(self, request):
        serializer = PhoneNumberSerializer(
            data=request.data,
            context={"request": request},
        )

        serializer.is_valid(raise_exception=True)

        phone_number = serializer.validated_data["phone_number"]
        user = request.user

        if user.phone_number != phone_number:
            user.phone_number = phone_number
            user.is_phone_verified = False
            user.save(
                update_fields=[
                    "phone_number",
                    "is_phone_verified",
                ]
            )

        if user.is_phone_verified:
            return Response({
                "message": "This phone number is already verified."
            })

        generate_phone_otp(user, phone_number)

        return Response(
            {
                "message": (
                    "OTP generated. Check the development server "
                    "terminal for the verification code."
                ),
                "expires_in": 300,
            },
            status=status.HTTP_200_OK,
        )


class VerifyPhoneOTPView(APIView):
    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated]

    @extend_schema(
        tags=["Phone Verification"],
        summary="Verify phone number using OTP",
        description=(
            "Verifies the authenticated user's phone number "
            "using the six-digit OTP. Maximum five attempts "
            "are allowed per OTP."
        ),
        request=VerifyPhoneOTPSerializer,
        responses={
            200: MessageResponseSerializer,
            400: ErrorResponseSerializer,
            429: ErrorResponseSerializer,
        },
    )
    def post(self, request):
        serializer = VerifyPhoneOTPSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        otp = serializer.validated_data["otp"]

        with transaction.atomic():
            verification = (
                PhoneVerification.objects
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
                    {"error": "Request a new OTP first."},
                    status=status.HTTP_400_BAD_REQUEST,
                )

            if verification.is_expired():
                return Response(
                    {"error": "OTP has expired. Request another."},
                    status=status.HTTP_400_BAD_REQUEST,
                )

            if verification.attempts >= 5:
                return Response(
                    {"error": "Too many attempts. Request another OTP."},
                    status=status.HTTP_429_TOO_MANY_REQUESTS,
                )

            if not check_password(otp, verification.otp_hash):
                verification.attempts += 1
                verification.save(update_fields=["attempts"])

                return Response(
                    {"error": "Incorrect OTP."},
                    status=status.HTTP_400_BAD_REQUEST,
                )

            if request.user.phone_number != verification.phone_number:
                return Response(
                    {"error": "Phone number changed. Request a new OTP."},
                    status=status.HTTP_400_BAD_REQUEST,
                )

            verification.verified_at = timezone.now()
            verification.save(update_fields=["verified_at"])

            request.user.is_phone_verified = True
            request.user.save(update_fields=["is_phone_verified"])

        return Response({
            "message": "Phone number verified successfully."
        })
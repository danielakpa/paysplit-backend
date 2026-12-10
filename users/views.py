import logging

from django.contrib.auth import get_user_model
from django.core import signing
from django.shortcuts import get_object_or_404



from rest_framework import generics, status
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from drf_spectacular.utils import extend_schema

from .serializers import RegistrationSerializer
from .utils import send_verification_email, VERIFICATION_SALT
from .schema import (
    RegistrationResponseSerializer,
    MessageResponseSerializer,
    ErrorResponseSerializer,
)

User = get_user_model()

logger = logging.getLogger(__name__)

class RegisterView(generics.CreateAPIView):
    serializer_class = RegistrationSerializer
    permission_classes = [AllowAny]

    @extend_schema(
        tags=["Authentication"],
        summary="Register a new user",
        description=(
            "Creates a PaySplit account and sends an email "
            "verification link."
        ),
        request=RegistrationSerializer,
        responses={
            201: RegistrationResponseSerializer,
            400: ErrorResponseSerializer,
        },
    )
    def create(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        user = serializer.save()

        try:
            send_verification_email(user, request)
        except Exception:
            logger.exception("PaySplit verification email failed")
            return Response(
                {
                    "message": (
                        "Account created, but the verification "
                        "email could not be sent. Please request "
                        "another verification email."
                    ),
                    "email": user.email,
                },
                status=status.HTTP_201_CREATED,
            )

        return Response(
            {
                "message": (
                    "Registration successful. "
                    "Check your email to verify your account."
                ),
                "email": user.email,
            },
            status=status.HTTP_201_CREATED,
        )


class VerifyEmailView(APIView):
    permission_classes = [AllowAny]

    @extend_schema(
        tags=["Authentication"],
        summary="Verify email address",
        description=(
            "Verifies a user's email address using the signed "
            "verification token sent by email. The token expires "
            "after 24 hours."
        ),
        responses={
            200: MessageResponseSerializer,
            400: ErrorResponseSerializer,
            404: ErrorResponseSerializer,
        },
    )
    def get(self, request, token):
        try:
            data = signing.loads(
                token,
                salt=VERIFICATION_SALT,
                max_age=86400,
            )
        except signing.SignatureExpired:
            return Response(
                {"error": "Verification link has expired."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        except signing.BadSignature:
            return Response(
                {"error": "Invalid verification link."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        user = get_object_or_404(
            User,
            pk=data.get("user_id"),
        )

        if user.is_email_verified:
            return Response({
                "message": "Email is already verified."
            })

        user.is_email_verified = True
        user.save(update_fields=["is_email_verified"])

        return Response({
            "message": "Email verified successfully."
        })

class ResendVerificationEmailView(APIView):
    permission_classes = [AllowAny]

    @extend_schema(
        tags=["Authentication"],
        summary="Resend email verification",
        request={
            "application/json": {
                "type": "object",
                "properties": {
                    "email": {"type": "string", "format": "email"}
                },
                "required": ["email"],
            }
        },
        responses={200: MessageResponseSerializer},
    )
    def post(self, request):
        email = request.data.get("email", "").strip().lower()

        user = User.objects.filter(email__iexact=email).first()

        if not user:
            return Response({
                "message": "If the account exists, a verification email will be sent."
            })

        if user.is_email_verified:
            return Response({
                "message": "Email is already verified."
            })

        try:
            send_verification_email(user, request)
        except Exception:
            import logging
            logging.getLogger(__name__).exception(
                "PaySplit verification email resend failed"
            )
            return Response(
                {"error": "Unable to send verification email. Please try again."},
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )

        return Response({
            "message": "Verification email sent successfully."
        })
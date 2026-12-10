import uuid

from django.utils import timezone

from rest_framework.views import APIView
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework import status
from rest_framework_simplejwt.authentication import JWTAuthentication

from drf_spectacular.utils import extend_schema

from .kyc_serializers import KYCSubmissionSerializer
from .kyc_providers import NinjaKYCProvider, KYCProviderError
from .models import KYCVerification
from .schema import KYCResponseSerializer, ErrorResponseSerializer


class KYCSubmissionView(APIView):

    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated]

    @extend_schema(
        tags=["KYC Verification"],
        summary="Submit identity verification",
        description=(
            "Submits BVN or NIN details for identity verification. "
            "Email and phone verification must be completed first, "
            "and the user's profile must contain first and last names. "
            "Document numbers are write-only and must never be exposed "
            "in API responses."
        ),
        request=KYCSubmissionSerializer,
        responses={
            200: KYCResponseSerializer,
            400: ErrorResponseSerializer,
            403: ErrorResponseSerializer,
            503: ErrorResponseSerializer,
        },
    )
    def post(self, request):

        user = request.user

        if not user.is_email_verified or not user.is_phone_verified:
            return Response(
                {"error": "Verify your email and phone number first."},
                status=status.HTTP_403_FORBIDDEN,
            )

        if not user.first_name or not user.last_name:
            return Response(
                {"error": "Complete your profile before KYC submission."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        serializer = KYCSubmissionSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        data = serializer.validated_data

        reference = f"paysplit-kyc-{uuid.uuid4().hex}"

        try:
            provider = NinjaKYCProvider()

            result = provider.verify_identity(
                document_type=data["document_type"],
                document_number=data["document_number"],
                first_name=user.first_name,
                last_name=user.last_name,
                date_of_birth=data["date_of_birth"].isoformat(),
                reference=reference,
            )

        except KYCProviderError as exc:
            return Response(
                {"error": str(exc)},
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )

        if not result["found"]:
            verification_status = KYCVerification.Status.REJECTED

        elif result.get("recommendation") == "accept" and result["verified"]:
            verification_status = KYCVerification.Status.APPROVED

        elif result.get("recommendation") == "review":
            verification_status = KYCVerification.Status.PENDING

        elif result.get("recommendation") == "reject":
            verification_status = KYCVerification.Status.REJECTED

        else:
            verification_status = KYCVerification.Status.PENDING

        document_number = data["document_number"]

        masked_number = f"*******{document_number[-4:]}"

        KYCVerification.objects.update_or_create(
            user=user,
            defaults={
                "document_type": data["document_type"],
                "masked_document_number": masked_number,
                "provider": "Ninja",
                "provider_reference": reference,
                "status": verification_status,
                "reviewed_at": (
                    timezone.now()
                    if verification_status != KYCVerification.Status.PENDING
                    else None
                ),
            },
        )

        return Response(
            {
                "message": "KYC verification processed.",
                "status": verification_status,
                "document_type": data["document_type"],
                "masked_document_number": masked_number,
                "reference": reference,
            },
            status=status.HTTP_200_OK,
        )
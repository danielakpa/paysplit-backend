from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import validate_password
from django.db import transaction

from rest_framework import serializers, status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework_simplejwt.authentication import JWTAuthentication

from rest_framework_simplejwt.token_blacklist.models import (
    BlacklistedToken,
    OutstandingToken,
)

from drf_spectacular.utils import extend_schema

from .models import KYCVerification


User = get_user_model()


class CustomerProfileSerializer(serializers.ModelSerializer):
    email = serializers.EmailField(read_only=True)
    phone_number = serializers.CharField(read_only=True)
    is_email_verified = serializers.BooleanField(read_only=True)
    is_phone_verified = serializers.BooleanField(read_only=True)

    kyc_status = serializers.SerializerMethodField()

    class Meta:
        model = User
        fields = [
            "id",
            "first_name",
            "last_name",
            "email",
            "phone_number",
            "country",
            "is_email_verified",
            "is_phone_verified",
            "kyc_status",
        ]
        read_only_fields = [
            "id",
            "email",
            "phone_number",
            "is_email_verified",
            "is_phone_verified",
            "kyc_status",
        ]

    def get_kyc_status(self, obj):
        try:
            return obj.kyc.status
        except KYCVerification.DoesNotExist:
            return "NOT_SUBMITTED"

    def validate_first_name(self, value):
        value = value.strip()

        if not value:
            raise serializers.ValidationError(
                "First name cannot be blank."
            )

        return value

    def validate_last_name(self, value):
        value = value.strip()

        if not value:
            raise serializers.ValidationError(
                "Last name cannot be blank."
            )

        return value

    def validate_country(self, value):
        value = value.strip().upper()

        if value and (
            len(value) != 2 or not value.isalpha()
        ):
            raise serializers.ValidationError(
                "Country must be a two-letter country code."
            )

        return value

    def validate(self, attrs):
        user = self.instance

        if user and KYCVerification.objects.filter(
            user=user
        ).exists():

            protected_fields = ("first_name", "last_name")

            for field in protected_fields:
                if (
                    field in attrs
                    and attrs[field] != getattr(user, field)
                ):
                    raise serializers.ValidationError({
                        field: (
                            "This identity detail cannot be changed "
                            "after KYC submission. Contact support "
                            "if a correction is required."
                        )
                    })

        return attrs


class ChangePasswordSerializer(serializers.Serializer):
    current_password = serializers.CharField(
        write_only=True,
        trim_whitespace=False,
    )

    new_password = serializers.CharField(
        write_only=True,
        trim_whitespace=False,
    )

    confirm_password = serializers.CharField(
        write_only=True,
        trim_whitespace=False,
    )

    def validate_current_password(self, value):
        user = self.context["request"].user

        if not user.check_password(value):
            raise serializers.ValidationError(
                "Current password is incorrect."
            )

        return value

    def validate_new_password(self, value):
        user = self.context["request"].user

        validate_password(value, user=user)

        return value

    def validate(self, attrs):
        if attrs["new_password"] != attrs["confirm_password"]:
            raise serializers.ValidationError({
                "confirm_password": "Passwords do not match."
            })

        if attrs["current_password"] == attrs["new_password"]:
            raise serializers.ValidationError({
                "new_password": (
                    "New password must be different "
                    "from the current password."
                )
            })

        return attrs


class CustomerProfileView(APIView):
    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated]

    @extend_schema(
        tags=["Customer Profile"],
        summary="Retrieve customer profile",
        responses={200: CustomerProfileSerializer},
    )
    def get(self, request):
        serializer = CustomerProfileSerializer(request.user)

        return Response(serializer.data)

    @extend_schema(
        tags=["Customer Profile"],
        summary="Update customer profile",
        request=CustomerProfileSerializer,
        responses={
            200: CustomerProfileSerializer,
            400: None,
        },
    )
    @transaction.atomic
    def patch(self, request):
        user = (
            User.objects
            .select_for_update()
            .get(pk=request.user.pk)
        )

        serializer = CustomerProfileSerializer(
            user,
            data=request.data,
            partial=True,
        )

        serializer.is_valid(raise_exception=True)
        serializer.save()

        return Response(serializer.data)


class ChangePasswordView(APIView):
    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated]

    @extend_schema(
        tags=["Customer Profile"],
        summary="Change customer password",
        request=ChangePasswordSerializer,
        responses={
            200: None,
            400: None,
        },
    )
    @transaction.atomic
    def post(self, request):
        user = (
            User.objects
            .select_for_update()
            .get(pk=request.user.pk)
        )

        serializer = ChangePasswordSerializer(
            data=request.data,
            context={"request": request},
        )

        serializer.is_valid(raise_exception=True)

        # Change the customer's password.
        user.set_password(
            serializer.validated_data["new_password"]
        )

        user.save(update_fields=["password"])

        # Revoke every refresh token recorded for this customer.
        outstanding_tokens = (
            OutstandingToken.objects
            .select_for_update()
            .filter(user=user)
        )

        for outstanding_token in outstanding_tokens:
            BlacklistedToken.objects.get_or_create(
                token=outstanding_token
            )

        return Response(
            {
                "message": (
                    "Password changed successfully. "
                    "All existing refresh tokens have been revoked. "
                    "Please log in again."
                )
            },
            status=status.HTTP_200_OK,
        )
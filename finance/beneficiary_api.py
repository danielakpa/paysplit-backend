"""Customer-facing beneficiary management API."""

from django.db.models.deletion import ProtectedError
from django.shortcuts import get_object_or_404
from rest_framework import serializers, status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework_simplejwt.authentication import JWTAuthentication



from finance.providers.router import PaymentProviderRouter
from finance.models import Beneficiary

from drf_spectacular.utils import extend_schema


class BeneficiaryWriteSerializer(serializers.ModelSerializer):
    """Accept beneficiary details without allowing status/provider spoofing."""

    # Explicitly required for customer-created beneficiaries.
    # This overrides the model's default="OTHER".
    category = serializers.CharField(
        required=True,
        allow_blank=False,
        max_length=50,
        trim_whitespace=True,
    )

    account_number = serializers.CharField(
        min_length=10,
        max_length=30,
        write_only=True,
        trim_whitespace=True,
    )

    class Meta:
        model = Beneficiary
        fields = (
            "id",
            "name",
            "category",
            "narration",
            "bank_name",
            "bank_code",
            "account_number",
            "currency",
        )
        read_only_fields = ("id",)

    def validate_account_number(self, value):
        value = value.strip()

        if not value.isdigit():
            raise serializers.ValidationError(
                "Account number must contain digits only."
            )

        return value

    def validate_bank_code(self, value):
        value = value.strip()

        if not value:
            raise serializers.ValidationError("Bank code is required.")

        return value

    def validate_category(self, value):
        value = value.strip()

        if not value:
            raise serializers.ValidationError("Category is required.")

        return value

    def validate(self, attrs):
        if self.instance and "account_number" in attrs:
            if attrs["account_number"] != self.instance.account_number:
                attrs["_account_details_changed"] = True

        return attrs

    def create(self, validated_data):
        validated_data.pop("_account_details_changed", None)

        return Beneficiary.objects.create(
            user=self.context["request"].user,
            **validated_data,
        )

    def update(self, instance, validated_data):
        changed = validated_data.pop("_account_details_changed", False)

        for field, value in validated_data.items():
            setattr(instance, field, value)

        if changed:
            instance.status = Beneficiary.Status.PENDING
            instance.account_name = ""
            instance.provider_reference = ""

        instance.save()
        return instance


class BeneficiaryReadSerializer(serializers.ModelSerializer):
    account_number = serializers.SerializerMethodField()

    class Meta:
        model = Beneficiary
        fields = (
            "id",
            "name",
            "category",
            "narration",
            "bank_name",
            "bank_code",
            "account_number",
            "account_name",
            "currency",
            "status",
            "created_at",
            "updated_at",
        )

    def get_account_number(self, obj):
        value = obj.account_number or ""

        if len(value) <= 4:
            return "*" * len(value)

        return "*" * (len(value) - 4) + value[-4:]


class BeneficiaryListCreateView(APIView):
    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated]

    def get(self, request):
        beneficiaries = Beneficiary.objects.filter(
            user=request.user
        ).order_by("-created_at", "-id")

        return Response(
            BeneficiaryReadSerializer(beneficiaries, many=True).data
        )

        
    @extend_schema(
        request=BeneficiaryWriteSerializer,
        responses={201: BeneficiaryReadSerializer},
    )
    def post(self, request):
        serializer = BeneficiaryWriteSerializer(
            data=request.data,
            context={"request": request},
        )

        serializer.is_valid(raise_exception=True)
        beneficiary = serializer.save()

        return Response(
            BeneficiaryReadSerializer(beneficiary).data,
            status=status.HTTP_201_CREATED,
        )


class BeneficiaryDetailView(APIView):
    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated]

    def get_object(self, request, beneficiary_id):
        return get_object_or_404(
            Beneficiary,
            pk=beneficiary_id,
            user=request.user,
        )

    def get(self, request, beneficiary_id):
        beneficiary = self.get_object(request, beneficiary_id)

        return Response(
            BeneficiaryReadSerializer(beneficiary).data
        )
        
    @extend_schema(
        request=BeneficiaryWriteSerializer,
        responses={200: BeneficiaryReadSerializer},
    )
    def patch(self, request, beneficiary_id):
        beneficiary = self.get_object(request, beneficiary_id)

        serializer = BeneficiaryWriteSerializer(
            beneficiary,
            data=request.data,
            partial=True,
            context={"request": request},
        )

        serializer.is_valid(raise_exception=True)
        beneficiary = serializer.save()

        return Response(
            BeneficiaryReadSerializer(beneficiary).data
        )

    def delete(self, request, beneficiary_id):
        beneficiary = self.get_object(request, beneficiary_id)

        try:
            beneficiary.delete()
        except ProtectedError:
            return Response(
                {
                    "error": (
                        "This beneficiary is linked to a split rule or "
                        "financial record. Disable it instead of deleting it."
                    )
                },
                status=status.HTTP_409_CONFLICT,
            )

        return Response(status=status.HTTP_204_NO_CONTENT)

class BeneficiaryBankResolveView(APIView):
    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated]

    def post(self, request, beneficiary_id):
        beneficiary = get_object_or_404(
            Beneficiary,
            pk=beneficiary_id,
            user=request.user,
        )

        try:
            provider = PaymentProviderRouter.get_payout_provider(
                request.user.country
            )

            if provider.provider_name != "PAYSTACK":
                return Response(
                    {"error": "Paystack is not the configured payout provider."},
                    status=status.HTTP_400_BAD_REQUEST,
                )

            result = provider.resolve_bank_account(
                beneficiary.account_number,
                beneficiary.bank_code,
            )

            return Response({
                "account_number": result["account_number"],
                "account_name": result["account_name"],
                "message": "Confirm this account name before creating the recipient.",
            })

        except Exception:
            return Response(
                {"error": "Unable to resolve this bank account."},
                status=status.HTTP_502_BAD_GATEWAY,
            )


class BeneficiaryCreateRecipientView(APIView):
    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated]

    def post(self, request, beneficiary_id):
        beneficiary = get_object_or_404(
            Beneficiary,
            pk=beneficiary_id,
            user=request.user,
        )

        confirmed_name = request.data.get("account_name")

        if not isinstance(confirmed_name, str) or not confirmed_name.strip():
            return Response(
                {"error": "You must confirm the resolved account name."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        try:
            provider = PaymentProviderRouter.get_payout_provider(
                request.user.country
            )

            if provider.provider_name != "PAYSTACK":
                return Response(
                    {"error": "Paystack is not the configured payout provider."},
                    status=status.HTTP_400_BAD_REQUEST,
                )

            result = provider.create_transfer_recipient(
                beneficiary,
                confirmed_name.strip(),
            )

            beneficiary.paystack_recipient_code = result["recipient_code"]
            beneficiary.account_name = result["account_name"]
            beneficiary.save(
                update_fields=[
                    "paystack_recipient_code",
                    "account_name",
                    "updated_at",
                ]
            )

            return Response({
                "message": "Paystack recipient created successfully.",
                "account_name": beneficiary.account_name,
            })

        except Exception:
            return Response(
                {"error": "Unable to create the transfer recipient."},
                status=status.HTTP_502_BAD_GATEWAY,
            )
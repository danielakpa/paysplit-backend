"""Customer-facing split rule management API."""

from django.db import IntegrityError, transaction
from django.db.models.deletion import ProtectedError

from decimal import Decimal

from rest_framework import serializers, status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework_simplejwt.authentication import JWTAuthentication

from finance.models import (
    Beneficiary,
    SplitAllocation,
    SplitRule,
    Wallet,
)


from drf_spectacular.utils import extend_schema

class SplitRuleReadSerializer(serializers.ModelSerializer):
    wallet_id = serializers.IntegerField(read_only=True)
    beneficiary_id = serializers.IntegerField(read_only=True)

    class Meta:
        model = SplitRule
        fields = (
            "id",
            "wallet_id",
            "beneficiary_id",
            "method",
            "amount_minor",
            "percentage",
            "priority",
            "is_active",
            "created_at",
            "updated_at",
        )


class SplitRuleWriteSerializer(serializers.Serializer):
    """Validate customer input and enforce destination ownership."""

    wallet_id = serializers.PrimaryKeyRelatedField(
        source="wallet",
        queryset=Wallet.objects.none(),
        required=False,
        allow_null=True,
    )

    beneficiary_id = serializers.PrimaryKeyRelatedField(
        source="beneficiary",
        queryset=Beneficiary.objects.none(),
        required=False,
        allow_null=True,
    )

    method = serializers.ChoiceField(
        choices=SplitRule.Method.choices,
        required=True,
    )

    amount_minor = serializers.IntegerField(
        required=False,
        allow_null=True,
        min_value=1,
    )

    percentage = serializers.DecimalField(
        required=False,
        allow_null=True,
        max_digits=5,
        decimal_places=2,
        min_value=Decimal("0.01"),
        max_value=Decimal("100.00"),
    )

    priority = serializers.IntegerField(
        required=True,
        min_value=1,
        max_value=10,
    )

    is_active = serializers.BooleanField(required=False)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)

        request = self.context.get("request")

        if request and request.user.is_authenticated:
            self.fields["wallet_id"].queryset = Wallet.objects.filter(
                user=request.user
            )

            self.fields["beneficiary_id"].queryset = Beneficiary.objects.filter(
                user=request.user
            )

    def validate(self, attrs):
        if "user" in self.initial_data:
            raise serializers.ValidationError({
                "user": "The rule owner is determined by authentication."
            })

        instance = self.instance

        wallet = attrs.get(
            "wallet",
            instance.wallet if instance else None,
        )

        beneficiary = attrs.get(
            "beneficiary",
            instance.beneficiary if instance else None,
        )

        if bool(wallet) == bool(beneficiary):
            raise serializers.ValidationError({
                "destination": (
                    "Select exactly one wallet or beneficiary."
                )
            })

        method = attrs.get(
            "method",
            instance.method if instance else None,
        )

        amount_minor = attrs.get(
            "amount_minor",
            instance.amount_minor if instance else None,
        )

        percentage = attrs.get(
            "percentage",
            instance.percentage if instance else None,
        )

        if method == SplitRule.Method.FIXED:
            if amount_minor is None or amount_minor <= 0:
                raise serializers.ValidationError({
                    "amount_minor": (
                        "A fixed split rule requires a positive amount."
                    )
                })

            if percentage is not None:
                raise serializers.ValidationError({
                    "percentage": (
                        "A fixed rule cannot contain a percentage."
                    )
                })

        elif method == SplitRule.Method.PERCENTAGE:
            if percentage is None or percentage <= 0 or percentage > 100:
                raise serializers.ValidationError({
                    "percentage": (
                        "Percentage must be greater than 0 and at most 100."
                    )
                })

            if amount_minor is not None:
                raise serializers.ValidationError({
                    "amount_minor": (
                        "A percentage rule cannot contain a fixed amount."
                    )
                })

        return attrs

    def create(self, validated_data):
        return SplitRule.objects.create(
            user=self.context["request"].user,
            **validated_data,
        )

    def update(self, instance, validated_data):
        for field, value in validated_data.items():
            setattr(instance, field, value)

        instance.save()
        return instance


class SplitRuleListCreateView(APIView):
    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated]


    @extend_schema(
        responses={200: SplitRuleReadSerializer(many=True)},
    )
    def get(self, request):
        rules = SplitRule.objects.filter(
            user=request.user
        ).select_related(
            "wallet",
            "beneficiary",
        ).order_by(
            "priority",
            "created_at",
            "id",
        )

        return Response(
            SplitRuleReadSerializer(rules, many=True).data
        )

    @extend_schema(
        request=SplitRuleWriteSerializer,
        responses={201: SplitRuleReadSerializer},
    )
    def post(self, request):
        serializer = SplitRuleWriteSerializer(
            data=request.data,
            context={"request": request},
        )

        serializer.is_valid(raise_exception=True)

        try:
            with transaction.atomic():
                rule = serializer.save()

        except IntegrityError:
            return Response(
                {
                    "detail": (
                        "A split rule already exists for this destination "
                        "or the rule conflicts with a database constraint."
                    )
                },
                status=status.HTTP_409_CONFLICT,
            )

        return Response(
            SplitRuleReadSerializer(rule).data,
            status=status.HTTP_201_CREATED,
        )


class SplitRuleDetailView(APIView):
    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated]

    def get_object(self, request, rule_id):
        return SplitRule.objects.filter(
            pk=rule_id,
            user=request.user,
        ).select_related(
            "wallet",
            "beneficiary",
        ).first()


    @extend_schema(
        responses={200: SplitRuleReadSerializer},
    )
    def get(self, request, rule_id):
        rule = self.get_object(request, rule_id)

        if rule is None:
            return Response(
                {"detail": "Split rule not found."},
                status=status.HTTP_404_NOT_FOUND,
            )

        return Response(SplitRuleReadSerializer(rule).data)

    @extend_schema(
        request=SplitRuleWriteSerializer,
        responses={200: SplitRuleReadSerializer},
    )
    def patch(self, request, rule_id):
        rule = self.get_object(request, rule_id)

        if rule is None:
            return Response(
                {"detail": "Split rule not found."},
                status=status.HTTP_404_NOT_FOUND,
            )

        serializer = SplitRuleWriteSerializer(
            rule,
            data=request.data,
            partial=True,
            context={"request": request},
        )

        serializer.is_valid(raise_exception=True)

        try:
            with transaction.atomic():
                rule = serializer.save()

        except IntegrityError:
            return Response(
                {
                    "detail": (
                        "The update conflicts with an existing split rule "
                        "or a database constraint."
                    )
                },
                status=status.HTTP_409_CONFLICT,
            )

        return Response(SplitRuleReadSerializer(rule).data)


    @extend_schema(
        responses={
            204: None,
            404: {"description": "Split rule not found."},
            409: {"description": "Split rule cannot be deleted."},
        },
    )
    def delete(self, request, rule_id):
        rule = self.get_object(request, rule_id)

        if rule is None:
            return Response(
                {"detail": "Split rule not found."},
                status=status.HTTP_404_NOT_FOUND,
            )

        # Never remove a rule that has participated in a split execution.
        if SplitAllocation.objects.filter(rule=rule).exists():
            return Response(
                {
                    "detail": (
                        "This rule has financial execution history and "
                        "cannot be deleted. Deactivate it instead."
                    )
                },
                status=status.HTTP_409_CONFLICT,
            )

        try:
            with transaction.atomic():
                rule.delete()

        except ProtectedError:
            return Response(
                {
                    "detail": (
                        "This rule is protected by financial records "
                        "and cannot be deleted. Deactivate it instead."
                    )
                },
                status=status.HTTP_409_CONFLICT,
            )

        return Response(status=status.HTTP_204_NO_CONTENT)
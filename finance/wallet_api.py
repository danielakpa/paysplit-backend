"""Customer wallet API: ownership-scoped CRUD and ledger-derived summaries."""
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import IntegrityError, transaction
from django.db.models import Sum
from django.db.models.deletion import ProtectedError

from rest_framework import serializers, status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework_simplejwt.authentication import JWTAuthentication

from finance.models import (
    LedgerAccount, LedgerEntry, LedgerTransaction, SplitAllocation,
    SplitRule, Wallet,
)
from finance.services.ledger import LedgerService

from drf_spectacular.utils import extend_schema

class WalletInputSerializer(serializers.ModelSerializer):
    category = serializers.ChoiceField(choices=Wallet.Category.choices, required=True)
    target_amount_minor = serializers.IntegerField(
        required=False, allow_null=True, min_value=1
    )

    class Meta:
        model = Wallet
        fields = ("id", "name", "category", "target_amount_minor", "description", "currency")
        read_only_fields = ("id", "currency")

    def validate_name(self, value):
        value = value.strip()
        if not value:
            raise serializers.ValidationError("Wallet name is required.")
        return value

    def validate(self, attrs):
        user = self.context["request"].user
        name = attrs.get("name", getattr(self.instance, "name", None))
        qs = Wallet.objects.filter(user=user, name__iexact=name)
        if self.instance:
            qs = qs.exclude(pk=self.instance.pk)
        if name and qs.exists():
            raise serializers.ValidationError({"name": "You already have a wallet with this name."})
        return attrs


class WalletListCreateView(APIView):
    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated]

    def get(self, request):
        wallets = Wallet.objects.filter(user=request.user).select_related("ledger_account").order_by("created_at", "id")
        return Response([wallet_summary(wallet) for wallet in wallets])

    @extend_schema(
        request=WalletInputSerializer,
        responses={201: WalletInputSerializer},
    )
    def post(self, request):
        serializer = WalletInputSerializer(data=request.data, context={"request": request})
        serializer.is_valid(raise_exception=True)
        try:
            with transaction.atomic():
                wallet = serializer.save(user=request.user)
                ledger = LedgerAccount.objects.create(
                    user=request.user,
                    name=f"Wallet: {wallet.name}",
                    account_type=LedgerAccount.AccountType.WALLET,
                    currency=wallet.currency,
                    normal_balance=LedgerAccount.NormalBalance.CREDIT,
                    is_system=False,
                )
                wallet.ledger_account = ledger
                wallet.save(update_fields=["ledger_account", "updated_at"])
        except IntegrityError:
            return Response({"detail": "A wallet with this name already exists."}, status=status.HTTP_409_CONFLICT)
        return Response(wallet_summary(wallet), status=status.HTTP_201_CREATED)


def wallet_summary(wallet):
    balance = LedgerService.get_account_balance(wallet.ledger_account_id) if wallet.ledger_account_id else 0
    successful_allocations = SplitAllocation.objects.filter(
        rule__wallet=wallet, status=SplitAllocation.Status.SUCCESSFUL
    ).aggregate(total=Sum("amount_minor"))["total"] or 0
    pending_allocations = SplitAllocation.objects.filter(
        rule__wallet=wallet, status=SplitAllocation.Status.PENDING
    ).aggregate(total=Sum("amount_minor"))["total"] or 0
    moved_back = 0
    recent_activity = []
    if wallet.ledger_account_id:
        entries = LedgerEntry.objects.filter(account_id=wallet.ledger_account_id).select_related("transaction").order_by("-created_at", "-id")
        moved_back = sum(
            e.amount_minor for e in entries
            if e.transaction.transaction_type == LedgerTransaction.TransactionType.WALLET_TO_SALARY
            and e.direction == LedgerEntry.Direction.DEBIT
        )
        recent_activity = [{
            "transaction_id": e.transaction_id,
            "reference": e.transaction.reference,
            "type": e.transaction.transaction_type,
            "description": e.transaction.description,
            "direction": e.direction,
            "amount_minor": e.amount_minor,
            "created_at": e.created_at,
        } for e in entries[:5]]
    rule = SplitRule.objects.filter(wallet=wallet, user=wallet.user).first()
    return {
        "id": wallet.id,
        "name": wallet.name,
        "category": wallet.category,
        "target_amount_minor": wallet.target_amount_minor,
        "description": wallet.description,
        "currency": wallet.currency,
        "status": wallet.status,
        "balance_minor": balance,
        "total_allocated_minor": successful_allocations,
        "total_moved_back_to_salary_minor": moved_back,
        "pending_amount_minor": pending_allocations,
        "target_progress_percent": (
            round((balance / wallet.target_amount_minor) * 100, 2)
            if wallet.target_amount_minor else None
        ),
        "split_rule": ({
            "id": rule.id, "method": rule.method,
            "amount_minor": rule.amount_minor,
            "percentage": str(rule.percentage) if rule.percentage is not None else None,
            "priority": rule.priority, "is_active": rule.is_active,
        } if rule else None),
        "recent_activity": recent_activity,
        "created_at": wallet.created_at,
        "updated_at": wallet.updated_at,
    }


class WalletDetailView(APIView):
    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated]

    def get_object(self, request, wallet_id):
        return Wallet.objects.select_related("ledger_account").filter(user=request.user, pk=wallet_id).first()

    def get(self, request, wallet_id):
        wallet = self.get_object(request, wallet_id)
        if wallet is None:
            return Response({"detail": "Wallet not found."}, status=status.HTTP_404_NOT_FOUND)
        return Response(wallet_summary(wallet))

        
    @extend_schema(
        request=WalletInputSerializer,
        responses={200: WalletInputSerializer},
    )
    def patch(self, request, wallet_id):
        wallet = self.get_object(request, wallet_id)
        wallet = self.get_object(request, wallet_id)
        if wallet is None:
            return Response({"detail": "Wallet not found."}, status=status.HTTP_404_NOT_FOUND)
        serializer = WalletInputSerializer(wallet, data=request.data, partial=True, context={"request": request})
        serializer.is_valid(raise_exception=True)
        serializer.save()
        if wallet.ledger_account_id and "name" in serializer.validated_data:
            LedgerAccount.objects.filter(pk=wallet.ledger_account_id).update(name=f"Wallet: {wallet.name}")
        return Response(wallet_summary(wallet))

    def delete(self, request, wallet_id):
        wallet = self.get_object(request, wallet_id)
        if wallet is None:
            return Response({"detail": "Wallet not found."}, status=status.HTTP_404_NOT_FOUND)
        if wallet.ledger_account_id:
            balance = LedgerService.get_account_balance(wallet.ledger_account_id)
            if balance != 0:
                return Response({"detail": "Wallet with a non-zero balance cannot be deleted."}, status=status.HTTP_409_CONFLICT)
            if LedgerEntry.objects.filter(account_id=wallet.ledger_account_id).exists():
                return Response({"detail": "Wallet with financial history cannot be deleted."}, status=status.HTTP_409_CONFLICT)
        if SplitAllocation.objects.filter(rule__wallet=wallet, status=SplitAllocation.Status.PENDING).exists():
            return Response({"detail": "Wallet has pending allocations and cannot be deleted."}, status=status.HTTP_409_CONFLICT)
        try:
            with transaction.atomic():
                ledger = wallet.ledger_account
                wallet.delete()
                if ledger:
                    ledger.delete()
        except (ProtectedError, DjangoValidationError):
            return Response({"detail": "Wallet is linked to financial records or a split rule and cannot be deleted."}, status=status.HTTP_409_CONFLICT)
        return Response(status=status.HTTP_204_NO_CONTENT)

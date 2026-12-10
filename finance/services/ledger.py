from django.core.exceptions import ValidationError
from django.db import IntegrityError, models, transaction
from django.db.models import Q, Sum

from finance.models import (
    LedgerAccount,
    LedgerEntry,
    LedgerTransaction,
)


class LedgerError(Exception):
    """Base exception for ledger operations."""


class UnbalancedTransactionError(LedgerError):
    """Raised when debit and credit totals do not match."""


class IdempotencyConflictError(LedgerError):
    """Raised when an idempotency key is reused with different data."""


class LedgerService:

    @staticmethod
    def _validate_request(
        reference,
        idempotency_key,
        transaction_type,
        entries,
    ):
        if not isinstance(reference, str) or not reference.strip():
            raise ValidationError("A valid transaction reference is required.")

        if not isinstance(idempotency_key, str) or not idempotency_key.strip():
            raise ValidationError("A valid idempotency key is required.")

        if len(reference) > 150 or len(idempotency_key) > 150:
            raise ValidationError("Reference or idempotency key is too long.")

        if transaction_type not in LedgerTransaction.TransactionType.values:
            raise ValidationError("Invalid transaction type.")

        if not isinstance(entries, list) or len(entries) < 2:
            raise ValidationError(
                "A ledger transaction requires at least two entries."
            )

        debit_total = 0
        credit_total = 0
        account_ids = set()

        for entry in entries:
            if not isinstance(entry, dict):
                raise ValidationError("Invalid ledger entry.")

            account_id = entry.get("account_id")
            direction = entry.get("direction")
            amount = entry.get("amount_minor")

            if (
                not isinstance(account_id, int)
                or isinstance(account_id, bool)
                or account_id <= 0
            ):
                raise ValidationError("Invalid ledger account ID.")

            if (
                not isinstance(amount, int)
                or isinstance(amount, bool)
                or amount <= 0
            ):
                raise ValidationError(
                    "Ledger amounts must be positive integer minor units."
                )

            if direction not in (
                LedgerEntry.Direction.DEBIT,
                LedgerEntry.Direction.CREDIT,
            ):
                raise ValidationError("Invalid ledger direction.")

            account_ids.add(account_id)

            if direction == LedgerEntry.Direction.DEBIT:
                debit_total += amount
            else:
                credit_total += amount

        if debit_total != credit_total:
            raise UnbalancedTransactionError(
                f"Transaction is unbalanced. "
                f"Debits: {debit_total}, Credits: {credit_total}."
            )

        return account_ids

    @staticmethod
    def _normalize_entries(entries):
        return sorted(
            (
                entry["account_id"],
                entry["direction"],
                entry["amount_minor"],
            )
            for entry in entries
        )

    @staticmethod
    def _check_existing_transaction(
        existing,
        reference,
        transaction_type,
        description,
        entries,
    ):
        if existing.reference != reference:
            raise IdempotencyConflictError(
                "Idempotency key has already been used."
            )

        if (
            existing.transaction_type != transaction_type
            or existing.description != description
        ):
            raise IdempotencyConflictError(
                "Idempotency key was reused with different transaction details."
            )

        stored_entries = [
            {
                "account_id": entry.account_id,
                "direction": entry.direction,
                "amount_minor": entry.amount_minor,
            }
            for entry in existing.entries.all()
        ]

        if LedgerService._normalize_entries(
            stored_entries
        ) != LedgerService._normalize_entries(entries):
            raise IdempotencyConflictError(
                "Idempotency key was reused with different ledger entries."
            )

        return existing

    @staticmethod
    def _lock_and_validate_accounts(account_ids):
        accounts = list(
            LedgerAccount.objects.select_for_update()
            .filter(id__in=account_ids)
            .order_by("id")
        )

        account_map = {
            account.id: account
            for account in accounts
        }

        if len(account_map) != len(account_ids):
            raise ValidationError(
                "One or more ledger accounts do not exist."
            )

        currencies = {
            account.currency
            for account in accounts
        }

        if len(currencies) != 1:
            raise ValidationError(
                "A ledger transaction cannot mix currencies."
            )

        customer_user_ids = set()

        for account in accounts:
            if account.is_system:
                if account.user_id is not None:
                    raise ValidationError(
                        "System ledger accounts cannot belong to a user."
                    )
            else:
                if account.user_id is None:
                    raise ValidationError(
                        "Customer ledger accounts must belong to a user."
                    )

                customer_user_ids.add(account.user_id)

        if len(customer_user_ids) > 1:
            raise ValidationError(
                "A transaction cannot combine accounts belonging "
                "to different customers."
            )

        return account_map

    @staticmethod
    @transaction.atomic
    def post_transaction(
        reference,
        idempotency_key,
        transaction_type,
        entries,
        description="",
    ):
        """
        Post a balanced double-entry transaction.

        Amounts are represented in integer minor units.
        For NGN, 100 kobo represents one naira.
        """

        account_ids = LedgerService._validate_request(
            reference,
            idempotency_key,
            transaction_type,
            entries,
        )

        if not isinstance(description, str):
            raise ValidationError("Description must be text.")

        if len(description) > 255:
            raise ValidationError("Description is too long.")

        existing = LedgerTransaction.objects.filter(
            idempotency_key=idempotency_key
        ).first()

        if existing:
            return LedgerService._check_existing_transaction(
                existing,
                reference,
                transaction_type,
                description,
                entries,
            )

        account_map = LedgerService._lock_and_validate_accounts(
            account_ids
        )

        try:
            with transaction.atomic():
                ledger_transaction = LedgerTransaction.objects.create(
                    reference=reference,
                    idempotency_key=idempotency_key,
                    transaction_type=transaction_type,
                    description=description,
                )

                LedgerEntry.objects.bulk_create([
                    LedgerEntry(
                        transaction=ledger_transaction,
                        account=account_map[entry["account_id"]],
                        direction=entry["direction"],
                        amount_minor=entry["amount_minor"],
                    )
                    for entry in entries
                ])

        except IntegrityError:
            existing = LedgerTransaction.objects.filter(
                idempotency_key=idempotency_key
            ).first()

            if existing:
                return LedgerService._check_existing_transaction(
                    existing,
                    reference,
                    transaction_type,
                    description,
                    entries,
                )

            raise ValidationError(
                "The transaction reference or idempotency key already exists."
            )

        return ledger_transaction

    @staticmethod
    @transaction.atomic
    def reverse_transaction(
        transaction_id,
        reference,
        idempotency_key,
        description="Transaction reversal",
    ):
        """
        Reverse a posted transaction by creating a new transaction
        with opposite debit and credit entries.

        Original ledger entries are never modified or deleted.
        """

        try:
            original = LedgerTransaction.objects.select_for_update().get(
                id=transaction_id
            )
        except LedgerTransaction.DoesNotExist:
            raise ValidationError("Original transaction was not found.")

        if original.transaction_type == LedgerTransaction.TransactionType.REVERSAL:
            raise ValidationError(
                "A reversal transaction cannot itself be reversed."
            )

        original_entries = list(
            original.entries.all().order_by("id")
        )

        if len(original_entries) < 2:
            raise LedgerError(
                "Original transaction has invalid ledger entries."
            )

        reversal_entries = []

        for entry in original_entries:
            opposite_direction = (
                LedgerEntry.Direction.CREDIT
                if entry.direction == LedgerEntry.Direction.DEBIT
                else LedgerEntry.Direction.DEBIT
            )

            reversal_entries.append({
                "account_id": entry.account_id,
                "direction": opposite_direction,
                "amount_minor": entry.amount_minor,
            })

        if original.status == LedgerTransaction.Status.REVERSED:
            existing_reversal = LedgerTransaction.objects.filter(
                idempotency_key=idempotency_key
            ).first()

            if existing_reversal:
                return LedgerService._check_existing_transaction(
                    existing_reversal,
                    reference,
                    LedgerTransaction.TransactionType.REVERSAL,
                    description,
                    reversal_entries,
                )

            raise LedgerError(
                "This transaction has already been reversed."
            )

        reversal = LedgerService.post_transaction(
            reference=reference,
            idempotency_key=idempotency_key,
            transaction_type=LedgerTransaction.TransactionType.REVERSAL,
            entries=reversal_entries,
            description=description,
        )

        updated = models.QuerySet.update(
            LedgerTransaction.objects.filter(
                id=original.id,
                status=LedgerTransaction.Status.POSTED,
            ),
            status=LedgerTransaction.Status.REVERSED,
        )

        if updated != 1:
            raise LedgerError(
                "Could not update the original transaction status."
            )

        return reversal

    @staticmethod
    def get_account_balance(account_id):
        """
        Calculate the account balance from its complete ledger history.

        IMPORTANT:
        Reversed transactions remain part of the ledger history.
        Their opposite reversal entries cancel their original entries.

        Credit-normal accounts:
            credits - debits

        Debit-normal accounts:
            debits - credits
        """

        try:
            account = LedgerAccount.objects.get(id=account_id)
        except LedgerAccount.DoesNotExist:
            raise ValidationError("Ledger account does not exist.")

        # Do not filter by transaction status.
        # Original entries and reversal entries must both be counted.
        totals = LedgerEntry.objects.filter(
            account=account,
        ).aggregate(
            credits=Sum(
                "amount_minor",
                filter=Q(direction=LedgerEntry.Direction.CREDIT),
            ),
            debits=Sum(
                "amount_minor",
                filter=Q(direction=LedgerEntry.Direction.DEBIT),
            ),
        )

        credits = totals["credits"] or 0
        debits = totals["debits"] or 0

        if account.normal_balance == LedgerAccount.NormalBalance.DEBIT:
            return debits - credits

        return credits - debits

    @staticmethod
    def get_account_statement(account_id):
        """
        Return chronological ledger entries for an account.

        Reversal entries are included because they are part of
        the permanent financial history.
        """

        if not LedgerAccount.objects.filter(id=account_id).exists():
            raise ValidationError("Ledger account does not exist.")

        return (
            LedgerEntry.objects.filter(account_id=account_id)
            .select_related("transaction", "account")
            .order_by("created_at", "id")
        )
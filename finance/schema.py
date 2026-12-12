"""
PaySplit — Finance API Documentation Serializers.

These serializers describe API request and response structures.
They do not change the application's business logic.
"""

from rest_framework import serializers


class SplitAllocationResponseSerializer(serializers.Serializer):
    rule_id = serializers.IntegerField()
    method = serializers.CharField()
    priority = serializers.IntegerField()
    destination = serializers.JSONField(allow_null=True)
    amount_minor = serializers.IntegerField()
    requested_amount_minor = serializers.IntegerField(allow_null=True)
    available_amount_minor = serializers.IntegerField(allow_null=True)
    status = serializers.CharField()
    failure_reason = serializers.CharField(
        allow_null=True,
        required=False,
    )


class SalarySplitPreviewResponseSerializer(serializers.Serializer):
    success = serializers.BooleanField()
    message = serializers.CharField()
    deposit_id = serializers.IntegerField()
    salary_minor = serializers.IntegerField()
    allocations = SplitAllocationResponseSerializer(many=True)
    remaining_minor = serializers.IntegerField()
    currency = serializers.CharField()
    confirmation_token = serializers.CharField()
    confirmation_expires_in = serializers.IntegerField()


class SplitExecutionResponseSerializer(serializers.Serializer):
    execution_id = serializers.IntegerField()
    deposit_id = serializers.IntegerField()
    status = serializers.CharField()
    total_salary_minor = serializers.IntegerField()
    total_allocated_minor = serializers.IntegerField()
    remaining_minor = serializers.IntegerField()
    started_at = serializers.DateTimeField(allow_null=True)
    completed_at = serializers.DateTimeField(allow_null=True)
    allocations = SplitAllocationResponseSerializer(many=True)


class ManualSplitRequestSerializer(serializers.Serializer):
    confirmation_token = serializers.CharField()


class ManualSplitResponseSerializer(serializers.Serializer):
    success = serializers.BooleanField()
    message = serializers.CharField()
    execution = SplitExecutionResponseSerializer()


class FinanceErrorResponseSerializer(serializers.Serializer):
    success = serializers.BooleanField(required=False)
    error = serializers.CharField(required=False)
    message = serializers.CharField(required=False)
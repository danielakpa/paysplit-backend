"""
PaySplit — API Documentation Serializers.

These serializers describe API responses for OpenAPI.
They do not change the application's business logic.
"""

from rest_framework import serializers


class MessageResponseSerializer(serializers.Serializer):
    message = serializers.CharField()


class ErrorResponseSerializer(serializers.Serializer):
    error = serializers.CharField()


class RegistrationResponseSerializer(serializers.Serializer):
    message = serializers.CharField()
    email = serializers.EmailField()


class PhoneOTPResponseSerializer(serializers.Serializer):
    message = serializers.CharField()
    expires_in = serializers.IntegerField(required=False)


class KYCResponseSerializer(serializers.Serializer):
    message = serializers.CharField()
    status = serializers.CharField()
    document_type = serializers.CharField()
    masked_document_number = serializers.CharField()
    reference = serializers.CharField()


class LoginUserResponseSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    email = serializers.EmailField()
    phone_number = serializers.CharField(
        allow_null=True,
        required=False,
    )
    first_name = serializers.CharField()
    last_name = serializers.CharField()


class LoginResponseSerializer(serializers.Serializer):
    access = serializers.CharField()
    refresh = serializers.CharField()
    user = LoginUserResponseSerializer()


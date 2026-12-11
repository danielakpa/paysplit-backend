from rest_framework import serializers


class RequestEmailOTPSerializer(serializers.Serializer):
    pass


class VerifyEmailOTPSerializer(serializers.Serializer):
    otp = serializers.RegexField(
        regex=r"^\d{6}$",
        error_messages={
            "invalid": "OTP must contain exactly six digits."
        },
    )
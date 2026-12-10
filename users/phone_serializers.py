from rest_framework import serializers
from phonenumber_field.serializerfields import PhoneNumberField


class PhoneNumberSerializer(serializers.Serializer):
    phone_number = PhoneNumberField()

    def validate_phone_number(self, value):
        from django.contrib.auth import get_user_model

        User = get_user_model()

        if User.objects.filter(phone_number=value).exclude(
            pk=self.context["request"].user.pk
        ).exists():
            raise serializers.ValidationError(
                "This phone number is already registered."
            )

        return value


class VerifyPhoneOTPSerializer(serializers.Serializer):
    otp = serializers.RegexField(
        regex=r"^\d{6}$",
        error_messages={
            "invalid": "OTP must contain exactly six digits."
        },
    )
from django.contrib.auth import authenticate
from rest_framework import serializers
from rest_framework_simplejwt.serializers import TokenObtainPairSerializer


class EmailOrPhoneTokenSerializer(TokenObtainPairSerializer):

    identifier = serializers.CharField()
    password = serializers.CharField(write_only=True)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)

        # Remove the email field automatically added by SimpleJWT.
        self.fields.pop("email", None)

    def validate(self, attrs):
        identifier = attrs.get("identifier")
        password = attrs.get("password")

        user = authenticate(
            request=self.context.get("request"),
            identifier=identifier,
            password=password,
        )

        if user is None:
            raise serializers.ValidationError(
                "Invalid credentials, or your email/phone is not verified."
            )

        refresh = self.get_token(user)

        return {
            "refresh": str(refresh),
            "access": str(refresh.access_token),
            "user": {
                "id": user.id,
                "email": user.email,
                "phone_number": (
                    str(user.phone_number)
                    if user.phone_number else None
                ),
                "first_name": user.first_name,
                "last_name": user.last_name,
            },
        }
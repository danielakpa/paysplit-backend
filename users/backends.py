from django.contrib.auth import get_user_model
from django.contrib.auth.backends import ModelBackend
from phonenumber_field.phonenumber import PhoneNumber

User = get_user_model()


class EmailOrPhoneBackend(ModelBackend):

    def authenticate(
        self,
        request,
        username=None,
        password=None,
        identifier=None,
        **kwargs,
    ):
        login_identifier = identifier or username or kwargs.get("email")

        if not login_identifier or not password:
            return None

        login_identifier = str(login_identifier).strip()

        try:
            if "@" in login_identifier:
                user = User.objects.get(
                    email__iexact=login_identifier
                )

                if not user.is_email_verified:
                    return None

            else:
                if not login_identifier.startswith("+"):
                    return None

                phone = PhoneNumber.from_string(login_identifier)

                if not phone.is_valid():
                    return None

                user = User.objects.get(phone_number=phone)

                if not user.is_phone_verified:
                    return None

        except (
            User.DoesNotExist,
            User.MultipleObjectsReturned,
            ValueError,
        ):
            return None

        if (
            user.check_password(password)
            and self.user_can_authenticate(user)
        ):
            return user

        return None
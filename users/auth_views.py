from rest_framework_simplejwt.views import TokenObtainPairView

from drf_spectacular.utils import extend_schema

from .auth_serializers import EmailOrPhoneTokenSerializer
from .schema import LoginResponseSerializer


class EmailOrPhoneLoginView(TokenObtainPairView):
    serializer_class = EmailOrPhoneTokenSerializer

    @extend_schema(
        tags=["Authentication"],
        summary="Login using email or phone number",
        description=(
            "Authenticates a user using their email address "
            "or phone number and password. Returns JWT access "
            "and refresh tokens."
        ),
        request=EmailOrPhoneTokenSerializer,
        responses={200: LoginResponseSerializer},
    )
    def post(self, request, *args, **kwargs):
        return super().post(request, *args, **kwargs)
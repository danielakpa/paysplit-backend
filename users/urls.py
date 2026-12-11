from django.urls import path
from rest_framework_simplejwt.views import TokenRefreshView

from .views import (
    RegisterView,
    VerifyEmailView,
    ResendVerificationEmailView,
)

from .email_views import RequestEmailOTPView, VerifyEmailOTPView

from .auth_views import EmailOrPhoneLoginView
from .phone_views import RequestPhoneOTPView, VerifyPhoneOTPView
from .kyc_views import KYCSubmissionView
from .salary_preference_api import SalaryPreferenceView
from .profile_api import CustomerProfileView, ChangePasswordView


urlpatterns = [
    path("register/", RegisterView.as_view(), name="register"),

    path(
        "verify-email/<str:token>/",
        VerifyEmailView.as_view(),
        name="verify-email",
    ),

    path("login/", EmailOrPhoneLoginView.as_view(), name="login"),

    path(
        "token/refresh/",
        TokenRefreshView.as_view(),
        name="token-refresh",
    ),

    path(
        "phone/request-otp/",
        RequestPhoneOTPView.as_view(),
        name="request-phone-otp",
    ),

    path(
        "phone/verify-otp/",
        VerifyPhoneOTPView.as_view(),
        name="verify-phone-otp",
    ),

    path(
        "kyc/submit/",
        KYCSubmissionView.as_view(),
        name="kyc-submit",
    ),

    path(
        "salary-preferences/",
        SalaryPreferenceView.as_view(),
        name="salary-preferences",
    ),

    path(
        "profile/",
        CustomerProfileView.as_view(),
        name="customer-profile",
    ),

    path(
        "change-password/",
        ChangePasswordView.as_view(),
        name="change-password",
    ),

    path(
    "resend-verification/",
    ResendVerificationEmailView.as_view(),
    name="resend-verification",
),

path(
    "email/request-otp/",
    RequestEmailOTPView.as_view(),
    name="request-email-otp",
),

path(
    "email/verify-otp/",
    VerifyEmailOTPView.as_view(),
    name="verify-email-otp",
),
]
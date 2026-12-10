import os
import requests


class KYCProviderError(Exception):
    pass


class NinjaKYCProvider:

    def __init__(self):
        self.base_url = os.getenv(
            "NINJA_BASE_URL",
            "https://api.sandbox.ninja.boucloud.io",
        ).rstrip("/")

        self.secret_key = os.getenv("NINJA_SECRET_KEY")

        if not self.secret_key:
            raise KYCProviderError(
                "Ninja API credentials are not configured."
            )

    def verify_identity(
        self,
        document_type,
        document_number,
        first_name,
        last_name,
        reference,
        date_of_birth=None,
    ):
        payload = {
            "idType": document_type.lower(),
            "mode": "verify",
            "idNumber": document_number,
            "firstName": first_name,
            "lastName": last_name,
            "reference": reference,
        }

        if date_of_birth:
            payload["dateOfBirth"] = date_of_birth

        try:
            response = requests.post(
                f"{self.base_url}/api/identity/identify",
                headers={
                    "Authorization": f"Bearer {self.secret_key}",
                    "Content-Type": "application/json",
                },
                json=payload,
                timeout=30,
            )

            response.raise_for_status()
            result = response.json()

        except requests.RequestException as exc:
            raise KYCProviderError(
                "Ninja verification service is unavailable."
            ) from exc

        except ValueError as exc:
            raise KYCProviderError(
                "Ninja returned an invalid response."
            ) from exc

        if not isinstance(result, dict):
            raise KYCProviderError(
                "Unexpected response from Ninja."
            )

        if not isinstance(result.get("found"), bool):
            raise KYCProviderError(
                "Ninja response is missing the identity result."
            )

        if result["found"] and not isinstance(
            result.get("verified"), bool
        ):
            raise KYCProviderError(
                "Ninja response is missing the verification result."
            )

        return result
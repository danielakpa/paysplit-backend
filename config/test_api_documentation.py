"""
PaySplit — API Documentation Tests.

Tests the availability of the OpenAPI schema, Swagger UI and ReDoc.
"""

from django.test import SimpleTestCase, override_settings
from rest_framework.test import APIClient


@override_settings(ALLOWED_HOSTS=["localhost"])
class APIDocumentationTests(SimpleTestCase):

    def setUp(self):
        self.client = APIClient()

    def test_openapi_schema_endpoint(self):
        response = self.client.get(
            "/api/schema/",
            HTTP_HOST="localhost",
        )

        self.assertEqual(response.status_code, 200)
        self.assertIn(
            "application/vnd.oai.openapi",
            response["Content-Type"],
        )

        schema = response.content.decode()
        self.assertIn("/api/auth/register/", schema)
        self.assertIn("/api/finance/deposits/", schema)
        self.assertIn(
            "/api/finance/webhooks/{provider}/salary-deposits/",
            schema,
        )
        self.assertIn(
            "/api/finance/webhooks/{provider}/beneficiary-transfers/",
            schema,
        )
        self.assertIn("jwtAuth", schema)

    def test_swagger_documentation_endpoint(self):
        response = self.client.get(
            "/api/docs/",
            HTTP_HOST="localhost",
        )

        self.assertEqual(response.status_code, 200)
        self.assertIn("text/html", response["Content-Type"])

    def test_redoc_documentation_endpoint(self):
        response = self.client.get(
            "/api/redoc/",
            HTTP_HOST="localhost",
        )

        self.assertEqual(response.status_code, 200)
        self.assertIn("text/html", response["Content-Type"])
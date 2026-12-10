from rest_framework import serializers


class KYCSubmissionSerializer(serializers.Serializer):
    document_type = serializers.ChoiceField(
        choices=["BVN", "NIN"]
    )

    document_number = serializers.CharField(
        min_length=11,
        max_length=11,
        write_only=True,
        trim_whitespace=True,
    )

    date_of_birth = serializers.DateField(
        input_formats=["%Y-%m-%d"]
    )

    def validate_document_number(self, value):
        if not value.isdigit():
            raise serializers.ValidationError(
                "Document number must contain exactly 11 digits."
            )
        return value
# Generated for PaySplit beneficiary management.
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("finance", "0009_wallet_category_target_amount"),
    ]

    operations = [
        migrations.AddField(
            model_name="beneficiary",
            name="category",
            field=models.CharField(default="OTHER", max_length=50),
        ),
        migrations.AddField(
            model_name="beneficiary",
            name="narration",
            field=models.CharField(blank=True, max_length=255),
        ),
    ]

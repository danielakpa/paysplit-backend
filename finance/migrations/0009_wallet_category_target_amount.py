from django.db import migrations, models
from django.db.models import Q


class Migration(migrations.Migration):
    dependencies = [("finance", "0008_paymentwebhookevent_paymentattempt")]

    operations = [
        migrations.AddField(
            model_name="wallet",
            name="category",
            field=models.CharField(
                choices=[
                    ("SAVINGS", "Savings"),
                    ("EMERGENCY", "Emergency"),
                    ("RENT", "Rent"),
                    ("BILLS", "Bills"),
                    ("EDUCATION", "Education"),
                    ("TRAVEL", "Travel"),
                    ("INVESTMENT", "Investment"),
                    ("OTHER", "Other"),
                ],
                default="OTHER",
                max_length=20,
            ),
        ),
        migrations.AddField(
            model_name="wallet",
            name="target_amount_minor",
            field=models.PositiveBigIntegerField(blank=True, null=True),
        ),
        migrations.AddConstraint(
            model_name="wallet",
            constraint=models.CheckConstraint(
                condition=Q(target_amount_minor__isnull=True) | Q(target_amount_minor__gt=0),
                name="wallet_target_amount_positive",
            ),
        ),
    ]

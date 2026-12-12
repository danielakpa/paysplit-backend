from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("finance", "0012_notification"),
    ]

    operations = [
        migrations.AddField(
            model_name="splitallocation",
            name="requested_amount_minor",
            field=models.PositiveBigIntegerField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="splitallocation",
            name="available_amount_minor",
            field=models.PositiveBigIntegerField(blank=True, null=True),
        ),
    ]

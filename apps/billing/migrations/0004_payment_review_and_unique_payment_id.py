from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("billing", "0003_alter_paymentorder_duration_days_freetrialclaim")]

    operations = [
        migrations.AddField(
            model_name="paymentorder",
            name="requires_review",
            field=models.BooleanField(default=False, db_index=True),
        ),
        migrations.AddConstraint(
            model_name="paymentorder",
            constraint=models.UniqueConstraint(
                fields=["razorpay_payment_id"],
                condition=~models.Q(razorpay_payment_id=""),
                name="unique_nonblank_razorpay_payment_id",
            ),
        ),
    ]

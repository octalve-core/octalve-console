from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("payments", "0002_resource_identity")]
    operations = [
        migrations.AlterField(model_name="paymentgateway", name="code",
            field=models.CharField(max_length=50, unique=True, choices=[
                ("paystack", "Paystack"), ("flutterwave", "Flutterwave"), ("monnify", "Monnify"),
                ("bank_transfer", "Bank Transfer"), ("wallet", "Wallet Balance"),
                ("manual", "Manual Payment"), ("crypto", "Cryptocurrency")]))
    ]

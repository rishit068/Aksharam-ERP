"""
Make AWB the primary identifier on DispatchRecord:
  - awb_number: no longer blank (required)
  - order_id: now blank=True (optional)
  - product FK: now nullable (optional)
  - brand: now blank=True (optional, auto-derived from product if present)
"""
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):

    dependencies = [
        ('dispatch', '0003_dispatchrecord_awb_number'),
    ]

    operations = [
        # Make awb_number required (remove blank=True default)
        migrations.AlterField(
            model_name='dispatchrecord',
            name='awb_number',
            field=models.CharField(
                db_index=True,
                max_length=100,
                help_text='AWB / tracking number scanned from the shipping label barcode',
            ),
        ),
        # order_id becomes optional
        migrations.AlterField(
            model_name='dispatchrecord',
            name='order_id',
            field=models.CharField(blank=True, db_index=True, max_length=50),
        ),
        # product FK becomes nullable
        migrations.AlterField(
            model_name='dispatchrecord',
            name='product',
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                to='dispatch.product',
            ),
        ),
        # brand becomes optional
        migrations.AlterField(
            model_name='dispatchrecord',
            name='brand',
            field=models.CharField(blank=True, max_length=50),
        ),
    ]

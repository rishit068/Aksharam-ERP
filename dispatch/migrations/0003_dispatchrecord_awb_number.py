from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('dispatch', '0002_returnrecord'),
    ]

    operations = [
        migrations.AddField(
            model_name='dispatchrecord',
            name='awb_number',
            field=models.CharField(
                blank=True,
                db_index=True,
                default='',
                max_length=100,
                help_text='AWB / tracking number scanned from the shipping label barcode',
            ),
            preserve_default=False,
        ),
    ]

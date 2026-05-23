from django.db import migrations, models
import django.db.models.deletion
import django.utils.timezone


class Migration(migrations.Migration):

    dependencies = [
        ('dispatch', '0004_dispatchrecord_awb_primary'),
    ]

    operations = [
        migrations.CreateModel(
            name='StockTransfer',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('quantity', models.PositiveIntegerField()),
                ('reason', models.CharField(
                    choices=[
                        ('REPLENISHMENT', 'Replenishment — Backstore to Picking'),
                        ('QUALITY_HOLD',  'Quality Hold — Move to QC Zone'),
                        ('DAMAGED',       'Damaged Goods — Move to Damage Zone'),
                        ('INTER_BRANCH',  'Inter-Branch / Store Transfer'),
                    ],
                    max_length=20,
                )),
                ('notes', models.TextField(blank=True)),
                ('performed_by', models.CharField(blank=True, max_length=100)),
                ('transferred_at', models.DateTimeField(
                    db_index=True, default=django.utils.timezone.now)),
                ('from_location', models.ForeignKey(
                    on_delete=django.db.models.deletion.PROTECT,
                    related_name='transfers_out',
                    to='dispatch.location',
                )),
                ('to_location', models.ForeignKey(
                    on_delete=django.db.models.deletion.PROTECT,
                    related_name='transfers_in',
                    to='dispatch.location',
                )),
                ('product', models.ForeignKey(
                    on_delete=django.db.models.deletion.PROTECT,
                    related_name='transfers',
                    to='dispatch.product',
                )),
            ],
            options={'ordering': ['-transferred_at']},
        ),
    ]

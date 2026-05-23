from django.db import models
from django.utils import timezone


class Product(models.Model):
    BRAND_CHOICES = [
        ('Homixo', 'Homixo'),
        ('PC Homes', 'PC Homes'),
        ('Terrivo', 'Terrivo'),
    ]

    sku_code = models.CharField(max_length=100, unique=True)
    product_name = models.CharField(max_length=255)
    brand = models.CharField(max_length=50, choices=BRAND_CHOICES)
    barcode_value = models.CharField(max_length=200, unique=True, blank=True)
    photo = models.ImageField(upload_to='products/', blank=True, null=True)
    is_active = models.BooleanField(default=True)
    reorder_level = models.PositiveIntegerField(default=0, help_text='Alert when total stock falls to this level')
    created_at = models.DateTimeField(default=timezone.now)

    def save(self, *args, **kwargs):
        self.barcode_value = 'PRD-' + self.sku_code.upper().replace(' ', '')
        super().save(*args, **kwargs)

    def __str__(self):
        return f'{self.product_name} ({self.sku_code})'

    class Meta:
        ordering = ['brand', 'product_name']


class Worker(models.Model):
    worker_id = models.CharField(max_length=50, unique=True)
    name = models.CharField(max_length=100)
    is_active = models.BooleanField(default=True)

    def __str__(self):
        return f'{self.name} ({self.worker_id})'

    class Meta:
        ordering = ['name']


class DispatchRecord(models.Model):
    # AWB is the primary identifier — always required
    awb_number = models.CharField(
        max_length=100, db_index=True,
        help_text='AWB / tracking number scanned from the shipping label barcode'
    )
    # Order ID and Product are optional extras
    order_id = models.CharField(max_length=50, db_index=True, blank=True)
    product = models.ForeignKey(
        Product, on_delete=models.SET_NULL, null=True, blank=True
    )
    brand = models.CharField(max_length=50, blank=True)
    worker_id = models.CharField(max_length=50, db_index=True)
    worker_name = models.CharField(max_length=100, blank=True)
    scanned_at = models.DateTimeField(default=timezone.now, db_index=True)

    def __str__(self):
        sku = self.product.sku_code if self.product_id else 'no-product'
        identifier = self.order_id or self.awb_number or 'unknown'
        return f'{identifier} — {sku} @ {self.scanned_at:%Y-%m-%d %H:%M}'

    class Meta:
        ordering = ['-scanned_at']


# ── Module 2: Inventory ────────────────────────────────────────────────────────

class Location(models.Model):
    # Three-level hierarchy: city → location (store/warehouse) → rack/zone
    city          = models.CharField(max_length=100, blank=True)
    location_name = models.CharField(max_length=100, blank=True,
                                     help_text='Store or warehouse name within the city')
    rack          = models.CharField(max_length=100, blank=True,
                                     help_text='Rack, zone, or bay within the location')

    # Auto-generated from the three fields; kept for backward-compatibility with all FK references
    name        = models.CharField(max_length=300, unique=True)
    description = models.CharField(max_length=255, blank=True)
    is_active   = models.BooleanField(default=True)

    def save(self, *args, **kwargs):
        # Auto-build name when all three hierarchy fields are provided
        if self.city and self.location_name and self.rack:
            self.name = f'{self.city} › {self.location_name} › {self.rack}'
        elif self.city and self.location_name:
            self.name = f'{self.city} › {self.location_name}'
        # If only legacy name is set (old records), leave name unchanged
        super().save(*args, **kwargs)

    def __str__(self):
        return self.name

    class Meta:
        ordering = ['city', 'location_name', 'rack']


class StockLevel(models.Model):
    product = models.ForeignKey(Product, on_delete=models.CASCADE, related_name='stock_levels')
    location = models.ForeignKey(Location, on_delete=models.CASCADE, related_name='stock_levels')
    qty_on_hand = models.IntegerField(default=0)

    class Meta:
        unique_together = ('product', 'location')
        ordering = ['product__brand', 'product__product_name', 'location__name']

    def __str__(self):
        return f'{self.product.sku_code} @ {self.location.name}: {self.qty_on_hand}'

    @property
    def is_low(self):
        return self.qty_on_hand <= self.product.reorder_level

    @property
    def is_out(self):
        return self.qty_on_hand <= 0


class StockMovement(models.Model):
    MOVE_CHOICES = [
        ('STOCK_IN',      'Stock In'),
        ('DISPATCH',      'Dispatch (auto)'),
        ('ADJUSTMENT',    'Manual Adjustment'),
        ('DAMAGE',        'Damage Write-off'),
        ('RECOUNT',       'Recount / Correction'),
        ('RETURN',        'Return'),
        ('TRANSFER_OUT',  'Transfer Out'),
        ('TRANSFER_IN',   'Transfer In'),
    ]

    product = models.ForeignKey(Product, on_delete=models.PROTECT, related_name='movements')
    location = models.ForeignKey(Location, on_delete=models.PROTECT, related_name='movements')
    movement_type = models.CharField(max_length=20, choices=MOVE_CHOICES)
    qty_change = models.IntegerField(help_text='Positive = stock added, Negative = stock removed')
    reference = models.CharField(max_length=100, blank=True, help_text='Order ID, PO number, or note')
    performed_by = models.CharField(max_length=100, blank=True)
    notes = models.TextField(blank=True)
    timestamp = models.DateTimeField(default=timezone.now, db_index=True)

    def __str__(self):
        sign = '+' if self.qty_change >= 0 else ''
        return f'{self.movement_type} {sign}{self.qty_change} × {self.product.sku_code} @ {self.location.name}'

    class Meta:
        ordering = ['-timestamp']


# ── Module 5: Stock Transfer ───────────────────────────────────────────────────

class StockTransfer(models.Model):
    REASON_CHOICES = [
        ('REPLENISHMENT', 'Replenishment — Backstore to Picking'),
        ('QUALITY_HOLD',  'Quality Hold — Move to QC Zone'),
        ('DAMAGED',       'Damaged Goods — Move to Damage Zone'),
        ('INTER_BRANCH',  'Inter-Branch / Store Transfer'),
    ]

    product       = models.ForeignKey(Product,  on_delete=models.PROTECT, related_name='transfers')
    from_location = models.ForeignKey(Location, on_delete=models.PROTECT, related_name='transfers_out')
    to_location   = models.ForeignKey(Location, on_delete=models.PROTECT, related_name='transfers_in')
    quantity      = models.PositiveIntegerField()
    reason        = models.CharField(max_length=20, choices=REASON_CHOICES)
    notes         = models.TextField(blank=True)
    performed_by  = models.CharField(max_length=100, blank=True)
    transferred_at = models.DateTimeField(default=timezone.now, db_index=True)

    def __str__(self):
        return (f'Transfer {self.quantity}× {self.product.sku_code} '
                f'{self.from_location} → {self.to_location}')

    class Meta:
        ordering = ['-transferred_at']


# ── Module 3: Returns & RMA ────────────────────────────────────────────────────

class ReturnRecord(models.Model):
    REASON_CHOICES = [
        ('CHANGED_MIND',    'Customer Changed Mind'),
        ('PKG_DAMAGE',      'Packaging / Box Damage Only'),
        ('WRONG_ITEM',      'Wrong Item Delivered'),
        ('DAMAGED_TRANSIT', 'Damaged in Transit'),
        ('DEFECTIVE',       'Defective / Not Working'),
        ('FAKE_ITEM',       'Fake / Counterfeit Item'),
        ('INCOMPLETE',      'Incomplete / Missing Parts'),
    ]

    DISPOSITION_CHOICES = [
        ('RESTOCK',     'Restock to Inventory'),
        ('DAMAGE_WOFF', 'Damage Write-off'),
        ('HOLD_QC',     'Hold for QC Check'),
        ('DISCARD',     'Discard'),
    ]

    order_id          = models.CharField(max_length=50, db_index=True)
    product           = models.ForeignKey(Product,        on_delete=models.PROTECT, related_name='returns')
    original_dispatch = models.ForeignKey(DispatchRecord, on_delete=models.SET_NULL,
                                          null=True, blank=True, related_name='returns')
    location          = models.ForeignKey(Location, on_delete=models.PROTECT, related_name='returns')
    platform          = models.CharField(max_length=20, blank=True)
    return_reason     = models.CharField(max_length=20, choices=REASON_CHOICES)
    disposition       = models.CharField(max_length=15, choices=DISPOSITION_CHOICES)
    mismatch_flag     = models.BooleanField(default=False,
                                            help_text='True if returned product ≠ original order product')
    notes             = models.TextField(blank=True)
    worker_id         = models.CharField(max_length=50, db_index=True)
    worker_name       = models.CharField(max_length=100, blank=True)
    returned_at       = models.DateTimeField(default=timezone.now, db_index=True)

    def __str__(self):
        return f'RMA {self.order_id} — {self.product.sku_code} [{self.get_return_reason_display()}]'

    class Meta:
        ordering = ['-returned_at']

from django.contrib import admin
from .models import Product, Worker, DispatchRecord, Location, StockLevel, StockMovement, ReturnRecord, StockTransfer


@admin.register(Product)
class ProductAdmin(admin.ModelAdmin):
    list_display = ('sku_code', 'product_name', 'brand', 'barcode_value', 'reorder_level', 'is_active', 'created_at')
    search_fields = ('sku_code', 'product_name', 'barcode_value')
    list_filter = ('brand', 'is_active')
    readonly_fields = ('barcode_value', 'created_at')


@admin.register(Worker)
class WorkerAdmin(admin.ModelAdmin):
    list_display = ('worker_id', 'name', 'is_active')
    search_fields = ('worker_id', 'name')
    list_filter = ('is_active',)


@admin.register(DispatchRecord)
class DispatchRecordAdmin(admin.ModelAdmin):
    list_display = ('order_id', 'awb_number', 'product', 'brand', 'worker_id', 'worker_name', 'scanned_at')
    search_fields = ('order_id', 'awb_number', 'worker_id', 'product__sku_code', 'product__product_name')
    list_filter = ('brand', 'scanned_at')
    date_hierarchy = 'scanned_at'
    readonly_fields = ('scanned_at',)


@admin.register(Location)
class LocationAdmin(admin.ModelAdmin):
    list_display = ('name', 'description', 'is_active')
    search_fields = ('name',)
    list_filter = ('is_active',)


@admin.register(StockLevel)
class StockLevelAdmin(admin.ModelAdmin):
    list_display = ('product', 'location', 'qty_on_hand', 'reorder_level_display', 'status_display')
    search_fields = ('product__sku_code', 'product__product_name', 'location__name')
    list_filter = ('location', 'product__brand')
    readonly_fields = ('product', 'location')

    @admin.display(description='Reorder Level')
    def reorder_level_display(self, obj):
        return obj.product.reorder_level

    @admin.display(description='Status')
    def status_display(self, obj):
        if obj.is_out:
            return '🔴 OUT OF STOCK'
        if obj.is_low:
            return '🟡 LOW STOCK'
        return '🟢 OK'


@admin.register(StockMovement)
class StockMovementAdmin(admin.ModelAdmin):
    list_display = ('timestamp', 'movement_type', 'product', 'location', 'qty_change', 'reference', 'performed_by')
    search_fields = ('product__sku_code', 'product__product_name', 'reference', 'performed_by')
    list_filter = ('movement_type', 'location', 'product__brand', 'timestamp')
    date_hierarchy = 'timestamp'
    readonly_fields = ('timestamp',)


@admin.register(StockTransfer)
class StockTransferAdmin(admin.ModelAdmin):
    list_display = ('transferred_at', 'product', 'from_location', 'to_location',
                    'quantity', 'reason', 'performed_by')
    search_fields = ('product__sku_code', 'product__product_name',
                     'performed_by', 'notes')
    list_filter  = ('reason', 'from_location', 'to_location', 'transferred_at')
    date_hierarchy = 'transferred_at'
    readonly_fields = ('transferred_at',)


@admin.register(ReturnRecord)
class ReturnRecordAdmin(admin.ModelAdmin):
    list_display = ('returned_at', 'order_id', 'product', 'platform',
                    'return_reason', 'disposition', 'location',
                    'mismatch_flag', 'worker_id', 'worker_name')
    search_fields = ('order_id', 'product__sku_code', 'product__product_name',
                     'worker_id', 'worker_name')
    list_filter   = ('return_reason', 'disposition', 'location',
                     'mismatch_flag', 'platform', 'returned_at')
    date_hierarchy = 'returned_at'
    readonly_fields = ('returned_at', 'original_dispatch', 'mismatch_flag', 'platform')

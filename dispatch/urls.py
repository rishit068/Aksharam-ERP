from django.urls import path
from . import views

urlpatterns = [
    # Central Dashboard
    path('dashboard/',          views.dashboard,         name='dashboard'),

    # Module 1 — Dispatch Scanner
    path('',                    views.scanner,           name='scanner'),
    path('identify/',           views.identify,          name='identify'),
    path('confirm/',            views.confirm,           name='confirm'),
    path('records/',            views.records,           name='records'),
    path('records/export/',     views.export_xlsx,       name='export_xlsx'),
    path('barcodes/',           views.barcodes,          name='barcodes'),

    # Module 2 — Inventory Manager
    path('inventory/',                  views.inventory_dashboard,   name='inventory'),
    path('inventory/stock-in/',         views.stock_in,              name='stock_in'),
    path('inventory/adjust/',           views.stock_adjust,          name='stock_adjust'),
    path('inventory/movements/',        views.movements_log,         name='movements_log'),
    path('inventory/movements/export/', views.export_movements_xlsx, name='export_movements_xlsx'),
    path('inventory/transfer/',         views.transfer_form,         name='transfer_form'),
    path('inventory/transfer/scan/',    views.transfer_scan,         name='transfer_scan'),
    path('inventory/transfer/confirm/', views.transfer_confirm,      name='transfer_confirm'),
    path('inventory/transfer/log/',     views.transfer_log,          name='transfer_log'),
    path('api/locations/',              views.locations_api,         name='locations_api'),
    path('api/products/',               views.products_api,          name='products_api'),
    path('api/stock-levels/',           views.stock_levels_api,      name='stock_levels_api'),

    # Module 8 — Location Management
    path('locations/',                   views.location_list,   name='location_list'),
    path('locations/add/',               views.location_add,    name='location_add'),
    path('locations/<int:pk>/',          views.location_detail, name='location_detail'),
    path('locations/<int:pk>/edit/',     views.location_edit,   name='location_edit'),
    path('locations/<int:pk>/toggle/',   views.location_toggle, name='location_toggle'),

    # Module 7 — Worker Management
    path('workers/',                     views.worker_list,    name='worker_list'),
    path('workers/add/',                 views.worker_add,     name='worker_add'),
    path('workers/<int:pk>/',            views.worker_profile, name='worker_profile'),
    path('workers/<int:pk>/edit/',       views.worker_edit,    name='worker_edit'),
    path('workers/<int:pk>/toggle/',     views.worker_toggle,  name='worker_toggle'),

    # Module 6 — Product Management
    path('products/',                    views.product_list,   name='product_list'),
    path('products/add/',                views.product_add,    name='product_add'),
    path('products/import/',             views.product_import, name='product_import'),
    path('products/<int:pk>/edit/',      views.product_edit,   name='product_edit'),
    path('products/<int:pk>/toggle/',    views.product_toggle, name='product_toggle'),

    # Module 3 — Returns & RMA
    path('returns/',                    views.returns_scanner,       name='returns_scanner'),
    path('returns/identify/',           views.returns_identify,      name='returns_identify'),
    path('returns/confirm/',            views.returns_confirm,       name='returns_confirm'),
    path('returns/records/',            views.returns_records,       name='returns_records'),
    path('returns/records/export/',     views.export_returns_xlsx,   name='export_returns_xlsx'),
]

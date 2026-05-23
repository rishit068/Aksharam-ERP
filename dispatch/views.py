import json
import io
from datetime import date, timedelta

from django.shortcuts import render, get_object_or_404
from django.http import JsonResponse, HttpResponse
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST, require_GET
from django.utils import timezone
from django.db import transaction
from django.db.models import Sum, Q, Count, Max as models_max

import openpyxl
from openpyxl.styles import Font, PatternFill, Alignment

from .models import Product, Worker, DispatchRecord, Location, StockLevel, StockMovement, ReturnRecord, StockTransfer
from .utils import classify_scan, barcode_to_svg, FLIPKART_RE, AMAZON_RE


# ── Central Dashboard ──────────────────────────────────────────────────────────

def dashboard(request):
    today      = timezone.localdate()
    yesterday  = today - timedelta(days=1)
    week_start = today - timedelta(days=6)

    # ── Dispatch KPIs ──────────────────────────────────────────────────────────
    today_dispatches     = DispatchRecord.objects.filter(scanned_at__date=today).count()
    yesterday_dispatches = DispatchRecord.objects.filter(scanned_at__date=yesterday).count()
    week_dispatches      = DispatchRecord.objects.filter(scanned_at__date__gte=week_start).count()

    dispatch_delta = today_dispatches - yesterday_dispatches

    # AWB capture rate today (how many dispatches have AWB scanned)
    today_with_awb = DispatchRecord.objects.filter(
        scanned_at__date=today).exclude(awb_number='').count()
    awb_rate = round(today_with_awb / today_dispatches * 100) if today_dispatches else 0

    # 7-day trend for bar chart
    trend = []
    max_trend = 1
    for i in range(6, -1, -1):
        d = today - timedelta(days=i)
        cnt = DispatchRecord.objects.filter(scanned_at__date=d).count()
        trend.append({'label': d.strftime('%a'), 'date': d.strftime('%d %b'), 'count': cnt, 'is_today': i == 0})
        if cnt > max_trend:
            max_trend = cnt

    # ── Worker performance today ───────────────────────────────────────────────
    workers_today = list(
        DispatchRecord.objects
        .filter(scanned_at__date=today)
        .values('worker_id', 'worker_name')
        .annotate(count=Count('id'))
        .order_by('-count')[:10]
    )
    max_worker_count = workers_today[0]['count'] if workers_today else 1

    # Attach Worker PK so leaderboard names can link to profiles
    worker_pk_map = {
        w.worker_id: w.pk for w in Worker.objects.filter(
            worker_id__in=[r['worker_id'] for r in workers_today]
        )
    }
    for r in workers_today:
        r['worker_pk'] = worker_pk_map.get(r['worker_id'])

    # ── Returns KPIs ──────────────────────────────────────────────────────────
    today_returns      = ReturnRecord.objects.filter(returned_at__date=today)
    today_return_count = today_returns.count()
    week_return_count  = ReturnRecord.objects.filter(returned_at__date__gte=week_start).count()
    mismatch_today     = today_returns.filter(mismatch_flag=True).count()
    mismatch_week      = ReturnRecord.objects.filter(
        returned_at__date__gte=week_start, mismatch_flag=True).count()

    # Return reasons breakdown this week
    reason_map = dict(ReturnRecord.REASON_CHOICES)
    top_reasons = list(
        ReturnRecord.objects
        .filter(returned_at__date__gte=week_start)
        .values('return_reason')
        .annotate(count=Count('id'))
        .order_by('-count')[:6]
    )
    max_reason_count = top_reasons[0]['count'] if top_reasons else 1
    for r in top_reasons:
        r['label'] = reason_map.get(r['return_reason'], r['return_reason'])

    # ── Stock alerts ──────────────────────────────────────────────────────────
    product_totals = list(
        StockLevel.objects
        .values('product__id', 'product__product_name', 'product__sku_code',
                'product__brand', 'product__reorder_level')
        .annotate(total_qty=Sum('qty_on_hand'))
        .order_by('total_qty')
    )
    out_of_stock = [p for p in product_totals if p['total_qty'] <= 0]
    low_stock    = [p for p in product_totals
                    if p['total_qty'] > 0
                    and p['product__reorder_level'] > 0
                    and p['total_qty'] <= p['product__reorder_level']]

    # ── Recent dispatches (last 8) ─────────────────────────────────────────────
    recent = DispatchRecord.objects.select_related('product').order_by('-scanned_at')[:8]

    return render(request, 'dispatch/dashboard.html', {
        'today': today,
        # Dispatch
        'today_dispatches':     today_dispatches,
        'yesterday_dispatches': yesterday_dispatches,
        'week_dispatches':      week_dispatches,
        'dispatch_delta':       dispatch_delta,
        'awb_rate':             awb_rate,
        'trend':                trend,
        'max_trend':            max_trend,
        # Workers
        'workers_today':        workers_today,
        'max_worker_count':     max_worker_count,
        # Returns
        'today_return_count':   today_return_count,
        'week_return_count':    week_return_count,
        'mismatch_today':       mismatch_today,
        'mismatch_week':        mismatch_week,
        'top_reasons':          top_reasons,
        'max_reason_count':     max_reason_count,
        # Stock
        'out_of_stock':         out_of_stock,
        'low_stock':            low_stock,
        # Recent
        'recent':               recent,
    })


# ── Scanner ────────────────────────────────────────────────────────────────────

def scanner(request):
    locations = Location.objects.filter(is_active=True).order_by('name')
    return render(request, 'dispatch/scanner.html', {'locations': locations})


# ── Identify (AJAX) ────────────────────────────────────────────────────────────

@csrf_exempt
@require_POST
def identify(request):
    try:
        data = json.loads(request.body)
        raw = data.get('scan', '').strip()
    except (json.JSONDecodeError, AttributeError):
        return JsonResponse({'type': 'unknown', 'error': 'Invalid request.'}, status=400)

    if not raw:
        return JsonResponse({'type': 'unknown', 'error': 'Empty scan.'})

    result = classify_scan(raw, Product.objects)

    if result['type'] == 'product':
        p = result['product']
        photo_url = p.photo.url if p.photo else None
        return JsonResponse({
            'type': 'product',
            'sku': p.sku_code,
            'name': p.product_name,
            'brand': p.brand,
            'barcode': p.barcode_value,
            'photo_url': photo_url,
        })

    if result['type'] == 'order':
        return JsonResponse({
            'type': 'order',
            'platform': result['platform'],
            'value': result['value'],
        })

    if result['type'] == 'awb':
        return JsonResponse({
            'type': 'awb',
            'value': result['value'],
        })

    return JsonResponse({'type': 'unknown', 'error': result['error']})


# ── Confirm (AJAX) ─────────────────────────────────────────────────────────────

@csrf_exempt
@require_POST
def confirm(request):
    try:
        data = json.loads(request.body)
        awb_number  = data.get('awb_number',  '').strip()   # PRIMARY — required
        order_id    = data.get('order_id',    '').strip()   # optional
        barcode     = data.get('barcode',     '').strip()   # optional
        worker_id   = data.get('worker_id',   '').strip()
        worker_name = data.get('worker_name', '').strip()
        location_id = data.get('location_id', '').strip()
    except (json.JSONDecodeError, AttributeError):
        return JsonResponse({'ok': False, 'error': 'Invalid request.'}, status=400)

    # ── Required fields ────────────────────────────────────────────────────────
    if not worker_id:
        return JsonResponse({'ok': False, 'error': 'No worker set. Please enter your Worker ID.'})
    if not awb_number:
        return JsonResponse({'ok': False, 'error': 'No AWB / tracking number scanned.'})

    # ── Duplicate check — AWB is the primary key for duplicates ───────────────
    existing_awb = DispatchRecord.objects.filter(awb_number=awb_number).first()
    if existing_awb:
        scanned_at_ist = timezone.localtime(existing_awb.scanned_at)
        pname = existing_awb.product.product_name if existing_awb.product else '(no product)'
        return JsonResponse({
            'ok': False,
            'error': (
                f'DUPLICATE — AWB {awb_number} was already dispatched by '
                f'{existing_awb.worker_name or existing_awb.worker_id} '
                f'on {scanned_at_ist:%d %b %Y at %H:%M}. '
                f'Product: {pname}.'
            ),
        })

    # ── Optional: validate Order ID format if provided ────────────────────────
    if order_id:
        if not (FLIPKART_RE.match(order_id) or AMAZON_RE.match(order_id)):
            return JsonResponse({'ok': False, 'error': f'Invalid Order ID format: {order_id}'})
        existing_order = DispatchRecord.objects.filter(order_id=order_id).first()
        if existing_order:
            scanned_at_ist = timezone.localtime(existing_order.scanned_at)
            return JsonResponse({
                'ok': False,
                'error': (
                    f'DUPLICATE — Order {order_id} was already dispatched by '
                    f'{existing_order.worker_name or existing_order.worker_id} '
                    f'on {scanned_at_ist:%d %b %Y at %H:%M}.'
                ),
            })

    # ── Optional: product lookup ───────────────────────────────────────────────
    product = None
    if barcode:
        try:
            product = Product.objects.get(barcode_value=barcode, is_active=True)
        except Product.DoesNotExist:
            return JsonResponse({'ok': False, 'error': f'Unknown product barcode: {barcode}'})

    # ── Optional: location for stock deduction ────────────────────────────────
    location = None
    if location_id:
        try:
            location = Location.objects.get(pk=location_id, is_active=True)
        except Location.DoesNotExist:
            pass

    stock_warning = None

    with transaction.atomic():
        rec = DispatchRecord.objects.create(
            awb_number=awb_number,
            order_id=order_id,
            product=product,
            brand=product.brand if product else '',
            worker_id=worker_id,
            worker_name=worker_name,
            scanned_at=timezone.now(),
        )

        # Deduct stock only when both product AND location are known
        if product and location:
            sl, _ = StockLevel.objects.select_for_update().get_or_create(
                product=product,
                location=location,
                defaults={'qty_on_hand': 0},
            )
            sl.qty_on_hand -= 1
            sl.save()

            StockMovement.objects.create(
                product=product,
                location=location,
                movement_type='DISPATCH',
                qty_change=-1,
                reference=order_id or awb_number,
                performed_by=worker_name or worker_id,
            )

            if sl.qty_on_hand <= 0:
                stock_warning = (
                    f'⚠️ Stock at {location.name} is now '
                    f'{"ZERO" if sl.qty_on_hand == 0 else "NEGATIVE (" + str(sl.qty_on_hand) + ")"}!'
                )
            elif sl.is_low:
                stock_warning = f'⚠️ Stock at {location.name} is LOW ({sl.qty_on_hand} units remaining).'

    photo_url = product.photo.url if product and product.photo else None
    scanned_at_ist = timezone.localtime(rec.scanned_at)

    return JsonResponse({
        'ok': True,
        'awb_number':   awb_number,
        'order_id':     order_id,
        'product_name': product.product_name if product else None,
        'sku':          product.sku_code     if product else None,
        'brand':        product.brand        if product else None,
        'photo_url':    photo_url,
        'timestamp':    scanned_at_ist.strftime('%d %b %Y, %H:%M:%S'),
        'stock_warning': stock_warning,
        'location':     location.name if location else None,
    })


# ── Records ────────────────────────────────────────────────────────────────────

def records(request):
    qs = DispatchRecord.objects.select_related('product').all()

    q      = request.GET.get('q', '').strip()
    brand  = request.GET.get('brand', '').strip()
    date_f = request.GET.get('date', '').strip()

    if q:
        qs = qs.filter(
            Q(order_id__icontains=q) |
            Q(awb_number__icontains=q) |
            Q(worker_id__icontains=q) |
            Q(product__sku_code__icontains=q) |
            Q(product__product_name__icontains=q)
        )
    if brand:
        qs = qs.filter(brand=brand)
    if date_f:
        try:
            d = date.fromisoformat(date_f)
            qs = qs.filter(scanned_at__date=d)
        except ValueError:
            pass

    today_count = DispatchRecord.objects.filter(scanned_at__date=timezone.localdate()).count()

    return render(request, 'dispatch/records.html', {
        'records': qs[:500],
        'today_count': today_count,
        'q': q,
        'brand': brand,
        'date_f': date_f,
        'brands': Product.BRAND_CHOICES,
    })


# ── Export XLSX (dispatch) ─────────────────────────────────────────────────────

def export_xlsx(request):
    qs = DispatchRecord.objects.select_related('product').all()
    q      = request.GET.get('q', '').strip()
    brand  = request.GET.get('brand', '').strip()
    date_f = request.GET.get('date', '').strip()

    if q:
        qs = qs.filter(
            Q(order_id__icontains=q) | Q(worker_id__icontains=q) |
            Q(product__sku_code__icontains=q) | Q(product__product_name__icontains=q)
        )
    if brand:
        qs = qs.filter(brand=brand)
    if date_f:
        try:
            d = date.fromisoformat(date_f)
            qs = qs.filter(scanned_at__date=d)
        except ValueError:
            pass

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = 'Dispatch Records'
    hf = Font(bold=True, color='FFFFFF')
    hfill = PatternFill('solid', fgColor='1a1a2e')
    headers = ['AWB / Tracking No.', 'Order ID', 'Platform', 'Product Name', 'SKU', 'Brand',
               'Worker ID', 'Worker Name', 'Scanned At (IST)']
    for col, h in enumerate(headers, 1):
        cell = ws.cell(row=1, column=col, value=h)
        cell.font = hf; cell.fill = hfill
        cell.alignment = Alignment(horizontal='center')

    for rec in qs:
        if rec.order_id:
            platform = 'Flipkart' if rec.order_id.startswith('OD') else 'Amazon'
        else:
            platform = '—'
        ws.append([
            rec.awb_number,
            rec.order_id or '—',
            platform,
            rec.product.product_name if rec.product else '—',
            rec.product.sku_code     if rec.product else '—',
            rec.brand or '—',
            rec.worker_id,
            rec.worker_name,
            timezone.localtime(rec.scanned_at).strftime('%Y-%m-%d %H:%M:%S'),
        ])

    for col in ws.columns:
        ws.column_dimensions[col[0].column_letter].width = min(
            max(len(str(c.value or '')) for c in col) + 4, 40)

    buf = io.BytesIO()
    wb.save(buf); buf.seek(0)
    fname = f'dispatch_{timezone.localdate().isoformat()}.xlsx'
    response = HttpResponse(buf.read(),
        content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
    response['Content-Disposition'] = f'attachment; filename="{fname}"'
    return response


# ── Barcodes ───────────────────────────────────────────────────────────────────

def barcodes(request):
    products = Product.objects.filter(is_active=True)
    items = []
    for p in products:
        try:
            svg = barcode_to_svg(p.barcode_value, bar_width=2, bar_height=56)
        except Exception:
            svg = '<span style="color:red">Barcode error</span>'
        items.append({'product': p, 'svg': svg})
    return render(request, 'dispatch/barcodes.html', {'items': items})


# ══════════════════════════════════════════════════════════════════════════════
# Module 2 — Inventory
# ══════════════════════════════════════════════════════════════════════════════

def inventory_dashboard(request):
    brand  = request.GET.get('brand', '').strip()
    loc_id = request.GET.get('location', '').strip()
    q      = request.GET.get('q', '').strip()

    products = Product.objects.filter(is_active=True)
    if brand:
        products = products.filter(brand=brand)
    if q:
        products = products.filter(
            Q(sku_code__icontains=q) | Q(product_name__icontains=q)
        )

    locations = Location.objects.filter(is_active=True)

    # Build product rows with per-location stock and totals
    rows = []
    low_count = 0
    out_count = 0
    total_units = 0

    for p in products:
        sl_qs = StockLevel.objects.filter(product=p).select_related('location')
        if loc_id:
            sl_qs = sl_qs.filter(location_id=loc_id)

        loc_stocks = {sl.location.name: sl.qty_on_hand for sl in sl_qs}
        total_qty = sum(loc_stocks.values()) if loc_stocks else 0
        total_units += max(total_qty, 0)

        is_out = total_qty <= 0
        is_low = not is_out and total_qty <= p.reorder_level and p.reorder_level > 0

        if is_out:
            out_count += 1
        elif is_low:
            low_count += 1

        rows.append({
            'product': p,
            'loc_stocks': loc_stocks,
            'total_qty': total_qty,
            'is_low': is_low,
            'is_out': is_out,
        })

    # Sort: out first, then low, then by name
    rows.sort(key=lambda r: (0 if r['is_out'] else 1 if r['is_low'] else 2, r['product'].product_name))

    return render(request, 'inventory/dashboard.html', {
        'rows': rows,
        'locations': locations,
        'brands': Product.BRAND_CHOICES,
        'selected_brand': brand,
        'selected_location': loc_id,
        'q': q,
        'total_skus': len(rows),
        'total_units': total_units,
        'low_count': low_count,
        'out_count': out_count,
        'all_location_names': [l.name for l in locations],
    })


def stock_in(request):
    locations = Location.objects.filter(is_active=True)
    products  = Product.objects.filter(is_active=True).order_by('brand', 'product_name')
    message   = None
    error     = None

    if request.method == 'POST':
        product_id  = request.POST.get('product', '').strip()
        location_id = request.POST.get('location', '').strip()
        qty_str     = request.POST.get('quantity', '').strip()
        performed_by = request.POST.get('performed_by', '').strip()
        notes       = request.POST.get('notes', '').strip()

        try:
            qty = int(qty_str)
            if qty <= 0:
                raise ValueError
        except ValueError:
            error = 'Quantity must be a positive whole number.'
        else:
            try:
                product  = Product.objects.get(pk=product_id, is_active=True)
                location = Location.objects.get(pk=location_id, is_active=True)
            except (Product.DoesNotExist, Location.DoesNotExist):
                error = 'Invalid product or location.'
            else:
                with transaction.atomic():
                    sl, _ = StockLevel.objects.select_for_update().get_or_create(
                        product=product, location=location, defaults={'qty_on_hand': 0})
                    sl.qty_on_hand += qty
                    sl.save()
                    StockMovement.objects.create(
                        product=product, location=location,
                        movement_type='STOCK_IN', qty_change=qty,
                        performed_by=performed_by, notes=notes,
                    )
                message = (f'✓ Added {qty} units of {product.product_name} '
                           f'to {location.name}. New stock: {sl.qty_on_hand}.')

    return render(request, 'inventory/stock_in.html', {
        'locations': locations,
        'products': products,
        'message': message,
        'error': error,
    })


def stock_adjust(request):
    locations = Location.objects.filter(is_active=True)
    products  = Product.objects.filter(is_active=True).order_by('brand', 'product_name')
    message   = None
    error     = None

    ADJUST_TYPES = [
        ('ADJUSTMENT', 'Manual Adjustment (+/-)'),
        ('DAMAGE',     'Damage Write-off (removes stock)'),
        ('RECOUNT',    'Recount / Set exact quantity'),
        ('RETURN',     'Return (adds stock back)'),
    ]

    if request.method == 'POST':
        product_id   = request.POST.get('product', '').strip()
        location_id  = request.POST.get('location', '').strip()
        adj_type     = request.POST.get('adj_type', '').strip()
        qty_str      = request.POST.get('quantity', '').strip()
        direction    = request.POST.get('direction', 'add').strip()
        performed_by = request.POST.get('performed_by', '').strip()
        notes        = request.POST.get('notes', '').strip()

        qty = None
        try:
            qty = int(qty_str)
            if qty < 0:
                raise ValueError
        except ValueError:
            error = 'Quantity must be a non-negative whole number.'

        if error is None and adj_type not in dict(ADJUST_TYPES):
            error = 'Invalid adjustment type.'

        if error is None:
            try:
                product  = Product.objects.get(pk=product_id, is_active=True)
                location = Location.objects.get(pk=location_id, is_active=True)
            except (Product.DoesNotExist, Location.DoesNotExist):
                error = 'Invalid product or location.'
            else:
                with transaction.atomic():
                    sl, _ = StockLevel.objects.select_for_update().get_or_create(
                        product=product, location=location, defaults={'qty_on_hand': 0})

                    if adj_type == 'RECOUNT':
                        change = qty - sl.qty_on_hand
                        sl.qty_on_hand = qty
                    elif adj_type == 'DAMAGE':
                        change = -qty
                        sl.qty_on_hand += change
                    else:
                        change = qty if direction == 'add' else -qty
                        sl.qty_on_hand += change

                    sl.save()
                    StockMovement.objects.create(
                        product=product, location=location,
                        movement_type=adj_type, qty_change=change,
                        performed_by=performed_by, notes=notes,
                    )
                sign = '+' if change >= 0 else ''
                message = (f'✓ Adjustment recorded: {sign}{change} units for '
                           f'{product.product_name} @ {location.name}. '
                           f'New stock: {sl.qty_on_hand}.')

    return render(request, 'inventory/stock_adjust.html', {
        'locations': locations,
        'products': products,
        'message': message,
        'error': error,
        'adjust_types': ADJUST_TYPES,
    })


def movements_log(request):
    qs = StockMovement.objects.select_related('product', 'location').all()

    q        = request.GET.get('q', '').strip()
    move_type = request.GET.get('type', '').strip()
    loc_id   = request.GET.get('location', '').strip()
    date_f   = request.GET.get('date', '').strip()

    if q:
        qs = qs.filter(
            Q(product__sku_code__icontains=q) |
            Q(product__product_name__icontains=q) |
            Q(reference__icontains=q) |
            Q(performed_by__icontains=q)
        )
    if move_type:
        qs = qs.filter(movement_type=move_type)
    if loc_id:
        qs = qs.filter(location_id=loc_id)
    if date_f:
        try:
            d = date.fromisoformat(date_f)
            qs = qs.filter(timestamp__date=d)
        except ValueError:
            pass

    locations = Location.objects.filter(is_active=True)

    return render(request, 'inventory/movements.html', {
        'movements': qs[:1000],
        'locations': locations,
        'move_types': StockMovement.MOVE_CHOICES,
        'q': q,
        'selected_type': move_type,
        'selected_location': loc_id,
        'date_f': date_f,
    })


def export_movements_xlsx(request):
    qs = StockMovement.objects.select_related('product', 'location').all()
    q        = request.GET.get('q', '').strip()
    move_type = request.GET.get('type', '').strip()
    loc_id   = request.GET.get('location', '').strip()
    date_f   = request.GET.get('date', '').strip()

    if q:
        qs = qs.filter(
            Q(product__sku_code__icontains=q) | Q(product__product_name__icontains=q) |
            Q(reference__icontains=q) | Q(performed_by__icontains=q)
        )
    if move_type:
        qs = qs.filter(movement_type=move_type)
    if loc_id:
        qs = qs.filter(location_id=loc_id)
    if date_f:
        try:
            d = date.fromisoformat(date_f)
            qs = qs.filter(timestamp__date=d)
        except ValueError:
            pass

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = 'Stock Movements'
    hf = Font(bold=True, color='FFFFFF')
    hfill = PatternFill('solid', fgColor='1a1a2e')
    headers = ['Timestamp (IST)', 'Type', 'Product Name', 'SKU', 'Brand',
               'Location', 'Qty Change', 'Reference', 'Performed By', 'Notes']
    for col, h in enumerate(headers, 1):
        cell = ws.cell(row=1, column=col, value=h)
        cell.font = hf; cell.fill = hfill
        cell.alignment = Alignment(horizontal='center')

    for m in qs:
        ws.append([
            timezone.localtime(m.timestamp).strftime('%Y-%m-%d %H:%M:%S'),
            m.get_movement_type_display(),
            m.product.product_name, m.product.sku_code, m.product.brand,
            m.location.name, m.qty_change, m.reference, m.performed_by, m.notes,
        ])

    for col in ws.columns:
        ws.column_dimensions[col[0].column_letter].width = min(
            max(len(str(c.value or '')) for c in col) + 4, 40)

    buf = io.BytesIO()
    wb.save(buf); buf.seek(0)
    fname = f'movements_{timezone.localdate().isoformat()}.xlsx'
    response = HttpResponse(buf.read(),
        content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
    response['Content-Disposition'] = f'attachment; filename="{fname}"'
    return response


# ── Location list API (for scanner dropdown) ───────────────────────────────────

def locations_api(request):
    locs = list(Location.objects.filter(is_active=True).values('id', 'name'))
    return JsonResponse({'locations': locs})


# ══════════════════════════════════════════════════════════════════════════════
# Module 5 — Stock Transfer
# ══════════════════════════════════════════════════════════════════════════════

def _execute_transfer(product, from_loc, to_loc, qty, reason, performed_by, notes):
    """
    Atomic helper used by both the form view and the scanner AJAX endpoint.
    Returns (transfer, new_from_qty, new_to_qty, warning_msg).
    """
    with transaction.atomic():
        sl_out, _ = StockLevel.objects.select_for_update().get_or_create(
            product=product, location=from_loc, defaults={'qty_on_hand': 0})
        sl_in, _ = StockLevel.objects.select_for_update().get_or_create(
            product=product, location=to_loc, defaults={'qty_on_hand': 0})

        sl_out.qty_on_hand -= qty
        sl_in.qty_on_hand  += qty
        sl_out.save()
        sl_in.save()

        ref = f'TRF-{from_loc.name[:4].upper()}-{to_loc.name[:4].upper()}'
        StockMovement.objects.create(
            product=product, location=from_loc,
            movement_type='TRANSFER_OUT', qty_change=-qty,
            reference=ref, performed_by=performed_by,
            notes=f'→ {to_loc.name}' + (f' | {notes}' if notes else ''),
        )
        StockMovement.objects.create(
            product=product, location=to_loc,
            movement_type='TRANSFER_IN', qty_change=+qty,
            reference=ref, performed_by=performed_by,
            notes=f'← {from_loc.name}' + (f' | {notes}' if notes else ''),
        )
        transfer = StockTransfer.objects.create(
            product=product, from_location=from_loc, to_location=to_loc,
            quantity=qty, reason=reason, notes=notes, performed_by=performed_by,
        )

    warning = None
    if sl_out.qty_on_hand < 0:
        warning = f'⚠️ {from_loc.name} stock is now negative ({sl_out.qty_on_hand}). Please recount.'
    elif sl_out.qty_on_hand == 0:
        warning = f'⚠️ {from_loc.name} is now out of stock for this product.'
    return transfer, sl_out.qty_on_hand, sl_in.qty_on_hand, warning


def transfer_form(request):
    """Desktop / tablet form — single transfer per submit, full log below."""
    locations = Location.objects.filter(is_active=True).order_by('name')
    products  = Product.objects.filter(is_active=True).order_by('brand', 'product_name')
    reasons   = StockTransfer.REASON_CHOICES
    message   = None
    error     = None
    last      = None

    if request.method == 'POST':
        product_id   = request.POST.get('product',      '').strip()
        from_loc_id  = request.POST.get('from_location','').strip()
        to_loc_id    = request.POST.get('to_location',  '').strip()
        qty_str      = request.POST.get('quantity',     '').strip()
        reason       = request.POST.get('reason',       '').strip()
        performed_by = request.POST.get('performed_by', '').strip()
        notes        = request.POST.get('notes',        '').strip()

        try:
            qty = int(qty_str)
            if qty <= 0:
                raise ValueError
        except ValueError:
            qty = None
            error = 'Quantity must be a positive whole number.'

        if not error and from_loc_id == to_loc_id:
            error = 'Source and destination locations must be different.'
        if not error and reason not in dict(StockTransfer.REASON_CHOICES):
            error = 'Please select a valid transfer reason.'
        if not error:
            try:
                product  = Product.objects.get(pk=product_id,  is_active=True)
                from_loc = Location.objects.get(pk=from_loc_id, is_active=True)
                to_loc   = Location.objects.get(pk=to_loc_id,   is_active=True)
            except (Product.DoesNotExist, Location.DoesNotExist):
                error = 'Invalid product or location selected.'
            else:
                transfer, from_qty, to_qty, warning = _execute_transfer(
                    product, from_loc, to_loc, qty, reason, performed_by, notes)
                message = (
                    f'✓ Transferred {qty} × {product.product_name} '
                    f'from {from_loc.name} → {to_loc.name}. '
                    f'{from_loc.name} now: {from_qty} | {to_loc.name} now: {to_qty}.'
                )
                if warning:
                    message += ' ' + warning
                last = transfer

    recent = StockTransfer.objects.select_related(
        'product', 'from_location', 'to_location').all()[:50]

    return render(request, 'inventory/transfer.html', {
        'locations':    locations,
        'products':     products,
        'reasons':      reasons,
        'message':      message,
        'error':        error,
        'last':         last,
        'recent':       recent,
    })


def transfer_scan(request):
    """Mobile scanner page — product barcode scan + form."""
    locations = Location.objects.filter(is_active=True).order_by('name')
    reasons   = StockTransfer.REASON_CHOICES
    return render(request, 'inventory/transfer_scan.html', {
        'locations': locations,
        'reasons':   reasons,
    })


@csrf_exempt
@require_POST
def transfer_confirm(request):
    """AJAX endpoint used by the mobile transfer scanner."""
    try:
        data         = json.loads(request.body)
        barcode      = data.get('barcode',       '').strip()
        from_loc_id  = data.get('from_location', '').strip()
        to_loc_id    = data.get('to_location',   '').strip()
        qty_raw      = data.get('quantity',      0)
        reason       = data.get('reason',        '').strip()
        performed_by = data.get('performed_by',  '').strip()
        notes        = data.get('notes',         '').strip()
    except (json.JSONDecodeError, AttributeError):
        return JsonResponse({'ok': False, 'error': 'Invalid request.'}, status=400)

    if not barcode:
        return JsonResponse({'ok': False, 'error': 'No product barcode provided.'})
    if not performed_by:
        return JsonResponse({'ok': False, 'error': 'Worker ID is required.'})
    if from_loc_id == to_loc_id:
        return JsonResponse({'ok': False, 'error': 'Source and destination must be different.'})
    if reason not in dict(StockTransfer.REASON_CHOICES):
        return JsonResponse({'ok': False, 'error': 'Select a valid transfer reason.'})

    try:
        qty = int(qty_raw)
        if qty <= 0:
            raise ValueError
    except (ValueError, TypeError):
        return JsonResponse({'ok': False, 'error': 'Quantity must be a positive number.'})

    try:
        product  = Product.objects.get(barcode_value=barcode, is_active=True)
    except Product.DoesNotExist:
        return JsonResponse({'ok': False, 'error': f'Unknown product barcode: {barcode}'})
    try:
        from_loc = Location.objects.get(pk=from_loc_id, is_active=True)
        to_loc   = Location.objects.get(pk=to_loc_id,   is_active=True)
    except Location.DoesNotExist:
        return JsonResponse({'ok': False, 'error': 'Invalid location selected.'})

    transfer, from_qty, to_qty, warning = _execute_transfer(
        product, from_loc, to_loc, qty, reason, performed_by, notes)

    ts = timezone.localtime(transfer.transferred_at).strftime('%d %b %Y, %H:%M:%S')
    return JsonResponse({
        'ok':           True,
        'product_name': product.product_name,
        'sku':          product.sku_code,
        'brand':        product.brand,
        'from_loc':     from_loc.name,
        'to_loc':       to_loc.name,
        'quantity':     qty,
        'from_qty':     from_qty,
        'to_qty':       to_qty,
        'reason':       transfer.get_reason_display(),
        'timestamp':    ts,
        'warning':      warning,
    })


def transfer_log(request):
    """Full paginated transfer history with filters."""
    qs = StockTransfer.objects.select_related('product', 'from_location', 'to_location').all()

    q       = request.GET.get('q',        '').strip()
    reason  = request.GET.get('reason',   '').strip()
    loc_id  = request.GET.get('location', '').strip()
    date_f  = request.GET.get('date',     '').strip()

    if q:
        qs = qs.filter(
            Q(product__sku_code__icontains=q)      |
            Q(product__product_name__icontains=q)  |
            Q(performed_by__icontains=q)
        )
    if reason:
        qs = qs.filter(reason=reason)
    if loc_id:
        qs = qs.filter(Q(from_location_id=loc_id) | Q(to_location_id=loc_id))
    if date_f:
        try:
            qs = qs.filter(transferred_at__date=date.fromisoformat(date_f))
        except ValueError:
            pass

    locations = Location.objects.filter(is_active=True)
    today_count = StockTransfer.objects.filter(
        transferred_at__date=timezone.localdate()).count()

    return render(request, 'inventory/transfer_log.html', {
        'transfers':   qs[:500],
        'today_count': today_count,
        'locations':   locations,
        'reasons':     StockTransfer.REASON_CHOICES,
        'q':           q,
        'sel_reason':  reason,
        'sel_loc':     loc_id,
        'date_f':      date_f,
    })


# ── Stock levels API (for live preview in transfer form) ──────────────────────

def stock_levels_api(request):
    """
    GET /api/stock-levels/?product=<id>
    Returns {location_id: qty_on_hand, ...} for every location that has a
    StockLevel record for this product.  Missing locations return 0.
    """
    product_id = request.GET.get('product', '').strip()
    if not product_id:
        return JsonResponse({}, status=400)
    try:
        product = Product.objects.get(pk=product_id, is_active=True)
    except Product.DoesNotExist:
        return JsonResponse({}, status=404)

    levels = StockLevel.objects.filter(product=product).values('location_id', 'qty_on_hand')
    data = {str(row['location_id']): row['qty_on_hand'] for row in levels}
    return JsonResponse(data)


# ── Products list API (for Phase 1 scanner dropdown) ──────────────────────────

def products_api(request):
    products = list(
        Product.objects.filter(is_active=True)
        .order_by('brand', 'product_name')
        .values('id', 'sku_code', 'product_name', 'brand', 'barcode_value')
    )
    return JsonResponse({'products': products})


# ══════════════════════════════════════════════════════════════════════════════
# Module 6 — Product Management
# ══════════════════════════════════════════════════════════════════════════════

import csv
import io as _io

def product_list(request):
    """Searchable, filterable product catalog."""
    q      = request.GET.get('q',      '').strip()
    brand  = request.GET.get('brand',  '').strip()
    status = request.GET.get('status', 'active').strip()   # active | inactive | all

    qs = Product.objects.all()
    if status == 'active':
        qs = qs.filter(is_active=True)
    elif status == 'inactive':
        qs = qs.filter(is_active=False)

    if brand:
        qs = qs.filter(brand=brand)
    if q:
        qs = qs.filter(
            Q(sku_code__icontains=q) |
            Q(product_name__icontains=q) |
            Q(barcode_value__icontains=q)
        )

    # Annotate total stock for each product
    stock_map = {
        row['product_id']: row['total']
        for row in StockLevel.objects.values('product_id').annotate(total=Sum('qty_on_hand'))
    }

    rows = []
    for p in qs:
        rows.append({
            'product': p,
            'total_stock': stock_map.get(p.id, 0),
        })

    active_count   = Product.objects.filter(is_active=True).count()
    inactive_count = Product.objects.filter(is_active=False).count()

    return render(request, 'products/list.html', {
        'rows':           rows,
        'q':              q,
        'sel_brand':      brand,
        'sel_status':     status,
        'brands':         Product.BRAND_CHOICES,
        'active_count':   active_count,
        'inactive_count': inactive_count,
    })


def product_add(request):
    """Create a new product."""
    error   = None
    message = None

    if request.method == 'POST':
        sku         = request.POST.get('sku_code',     '').strip().upper()
        name        = request.POST.get('product_name', '').strip()
        brand       = request.POST.get('brand',        '').strip()
        reorder_raw = request.POST.get('reorder_level','0').strip()

        if not sku:
            error = 'SKU code is required.'
        elif not name:
            error = 'Product name is required.'
        elif brand not in dict(Product.BRAND_CHOICES):
            error = 'Please select a valid brand.'
        elif Product.objects.filter(sku_code=sku).exists():
            error = f'SKU "{sku}" already exists.'
        else:
            try:
                reorder = int(reorder_raw)
                if reorder < 0:
                    raise ValueError
            except ValueError:
                reorder = 0

            product = Product.objects.create(
                sku_code=sku,
                product_name=name,
                brand=brand,
                reorder_level=reorder,
            )
            message = f'✓ Product "{product.product_name}" ({product.sku_code}) created.'

    return render(request, 'products/form.html', {
        'mode':    'add',
        'brands':  Product.BRAND_CHOICES,
        'error':   error,
        'message': message,
        'product': None,
    })


def product_edit(request, pk):
    """Edit an existing product."""
    product = get_object_or_404(Product, pk=pk)
    error   = None
    message = None

    if request.method == 'POST':
        name        = request.POST.get('product_name', '').strip()
        brand       = request.POST.get('brand',        '').strip()
        reorder_raw = request.POST.get('reorder_level','0').strip()

        if not name:
            error = 'Product name is required.'
        elif brand not in dict(Product.BRAND_CHOICES):
            error = 'Please select a valid brand.'
        else:
            try:
                reorder = int(reorder_raw)
                if reorder < 0:
                    raise ValueError
            except ValueError:
                reorder = 0

            product.product_name  = name
            product.brand         = brand
            product.reorder_level = reorder
            product.save()
            message = '✓ Product updated.'

    # Build barcode SVG for preview
    try:
        barcode_svg = barcode_to_svg(product.barcode_value, bar_width=2, bar_height=52)
    except Exception:
        barcode_svg = ''

    stock_by_loc = list(
        StockLevel.objects.filter(product=product)
        .select_related('location')
        .order_by('location__name')
    )

    return render(request, 'products/form.html', {
        'mode':        'edit',
        'brands':      Product.BRAND_CHOICES,
        'error':       error,
        'message':     message,
        'product':     product,
        'barcode_svg': barcode_svg,
        'stock_by_loc': stock_by_loc,
    })


@csrf_exempt
@require_POST
def product_toggle(request, pk):
    """Toggle is_active on a product — called via fetch() from the list page."""
    product = get_object_or_404(Product, pk=pk)
    product.is_active = not product.is_active
    product.save(update_fields=['is_active'])
    return JsonResponse({'ok': True, 'is_active': product.is_active})


def product_import(request):
    """Bulk CSV import.  Expected columns: sku_code, product_name, brand, reorder_level"""
    error   = None
    results = None

    if request.method == 'POST':
        csv_file = request.FILES.get('csv_file')
        if not csv_file:
            error = 'Please choose a CSV file to upload.'
        elif not csv_file.name.lower().endswith('.csv'):
            error = 'File must be a .csv file.'
        else:
            try:
                text    = csv_file.read().decode('utf-8-sig')
                reader  = csv.DictReader(_io.StringIO(text))
                created = 0
                updated = 0
                skipped = []

                for i, row in enumerate(reader, start=2):   # start=2 → row 1 is header
                    sku   = (row.get('sku_code') or '').strip().upper()
                    name  = (row.get('product_name') or '').strip()
                    brand = (row.get('brand') or '').strip()
                    try:
                        reorder = int(row.get('reorder_level') or 0)
                    except (ValueError, TypeError):
                        reorder = 0

                    if not sku or not name:
                        skipped.append(f'Row {i}: missing sku_code or product_name.')
                        continue
                    if brand not in dict(Product.BRAND_CHOICES):
                        skipped.append(f'Row {i} ({sku}): unknown brand "{brand}".')
                        continue

                    obj, is_new = Product.objects.update_or_create(
                        sku_code=sku,
                        defaults={
                            'product_name':  name,
                            'brand':         brand,
                            'reorder_level': reorder,
                            'is_active':     True,
                        }
                    )
                    if is_new:
                        created += 1
                    else:
                        updated += 1

                results = {'created': created, 'updated': updated, 'skipped': skipped}
            except Exception as exc:
                error = f'Could not parse CSV: {exc}'

    return render(request, 'products/import.html', {
        'error':   error,
        'results': results,
        'brands':  Product.BRAND_CHOICES,
        'sample':  'sku_code,product_name,brand,reorder_level\nHMX-001,Premium Sofa 3-Seater,Homixo,5\nPCH-002,Dining Table Set,PC Homes,3',
    })


# ══════════════════════════════════════════════════════════════════════════════
# Module 8 — Location Management
# ══════════════════════════════════════════════════════════════════════════════

def location_list(request):
    q      = request.GET.get('q',      '').strip()
    status = request.GET.get('status', 'active').strip()

    qs = Location.objects.all()
    if status == 'active':
        qs = qs.filter(is_active=True)
    elif status == 'inactive':
        qs = qs.filter(is_active=False)
    if q:
        qs = qs.filter(Q(name__icontains=q) | Q(description__icontains=q))

    # Per-location totals from StockLevel
    stock_totals = {
        row['location_id']: {'units': row['units'], 'skus': row['skus']}
        for row in StockLevel.objects
            .values('location_id')
            .annotate(units=Sum('qty_on_hand'), skus=Count('id'))
    }
    # Low/out SKU counts per location
    low_counts = {}
    out_counts = {}
    for sl in StockLevel.objects.select_related('product', 'location').all():
        lid = sl.location_id
        if sl.qty_on_hand <= 0:
            out_counts[lid] = out_counts.get(lid, 0) + 1
        elif sl.is_low:
            low_counts[lid] = low_counts.get(lid, 0) + 1

    # Recent transfer counts (in or out) in last 7 days
    week_start = timezone.localdate() - timedelta(days=6)
    from django.db.models import Q as DQ
    transfer_counts = {}
    for t in StockTransfer.objects.filter(transferred_at__date__gte=week_start):
        for lid in (t.from_location_id, t.to_location_id):
            transfer_counts[lid] = transfer_counts.get(lid, 0) + 1

    rows = []
    for loc in qs:
        st = stock_totals.get(loc.id, {'units': 0, 'skus': 0})
        rows.append({
            'location':        loc,
            'total_units':     st['units'] or 0,
            'total_skus':      st['skus']  or 0,
            'low_skus':        low_counts.get(loc.id, 0),
            'out_skus':        out_counts.get(loc.id, 0),
            'week_transfers':  transfer_counts.get(loc.id, 0),
        })
    rows.sort(key=lambda r: (-r['total_units'], r['location'].name))

    active_count   = Location.objects.filter(is_active=True).count()
    inactive_count = Location.objects.filter(is_active=False).count()

    return render(request, 'locations/list.html', {
        'rows':           rows,
        'q':              q,
        'sel_status':     status,
        'active_count':   active_count,
        'inactive_count': inactive_count,
    })


def location_add(request):
    error   = None
    message = None

    if request.method == 'POST':
        city      = request.POST.get('city',          '').strip()
        loc_name  = request.POST.get('location_name', '').strip()
        rack      = request.POST.get('rack',          '').strip()
        desc      = request.POST.get('description',   '').strip()

        if not city:
            error = 'City is required.'
        elif not loc_name:
            error = 'Location name is required.'
        elif not rack:
            error = 'Rack / zone is required.'
        else:
            # Build the auto-name to check uniqueness before saving
            auto_name = f'{city} › {loc_name} › {rack}'
            if Location.objects.filter(name=auto_name).exists():
                error = f'A location "{auto_name}" already exists.'
            else:
                loc = Location(city=city, location_name=loc_name, rack=rack, description=desc)
                loc.save()
                message = f'✓ Location "{loc.name}" created.'

    # Autocomplete suggestions from existing locations
    city_suggestions = list(Location.objects.exclude(city='').values_list('city', flat=True).distinct())
    loc_suggestions  = list(Location.objects.exclude(location_name='').values_list('location_name', flat=True).distinct())

    return render(request, 'locations/form.html', {
        'mode':             'add',
        'location':         None,
        'error':            error,
        'message':          message,
        'city_suggestions': city_suggestions,
        'loc_suggestions':  loc_suggestions,
    })


def location_edit(request, pk):
    location = get_object_or_404(Location, pk=pk)
    error    = None
    message  = None

    if request.method == 'POST':
        city     = request.POST.get('city',          '').strip()
        loc_name = request.POST.get('location_name', '').strip()
        rack     = request.POST.get('rack',          '').strip()
        desc     = request.POST.get('description',   '').strip()

        if not city:
            error = 'City is required.'
        elif not loc_name:
            error = 'Location name is required.'
        elif not rack:
            error = 'Rack / zone is required.'
        else:
            auto_name = f'{city} › {loc_name} › {rack}'
            if Location.objects.filter(name=auto_name).exclude(pk=pk).exists():
                error = f'Another location "{auto_name}" already exists.'
            else:
                location.city          = city
                location.location_name = loc_name
                location.rack          = rack
                location.description   = desc
                location.save()
                message = f'✓ Location updated to "{location.name}".'

    city_suggestions = list(Location.objects.exclude(city='').values_list('city', flat=True).distinct())
    loc_suggestions  = list(Location.objects.exclude(location_name='').values_list('location_name', flat=True).distinct())

    return render(request, 'locations/form.html', {
        'mode':             'edit',
        'location':         location,
        'error':            error,
        'message':          message,
        'city_suggestions': city_suggestions,
        'loc_suggestions':  loc_suggestions,
    })


def location_detail(request, pk):
    location = get_object_or_404(Location, pk=pk)

    # Stock snapshot — all products at this location, sorted: out → low → ok
    stock_levels = list(
        StockLevel.objects
        .filter(location=location)
        .select_related('product')
        .order_by('product__brand', 'product__product_name')
    )
    stock_levels.sort(key=lambda sl: (
        0 if sl.qty_on_hand <= 0 else
        1 if sl.is_low else 2,
        sl.product.product_name
    ))

    total_units = sum(max(sl.qty_on_hand, 0) for sl in stock_levels)
    total_skus  = len(stock_levels)
    out_count   = sum(1 for sl in stock_levels if sl.qty_on_hand <= 0)
    low_count   = sum(1 for sl in stock_levels if sl.qty_on_hand > 0 and sl.is_low)

    # Recent transfers (in or out)
    recent_transfers = list(
        StockTransfer.objects
        .filter(Q(from_location=location) | Q(to_location=location))
        .select_related('product', 'from_location', 'to_location')
        .order_by('-transferred_at')[:40]
    )

    # 7-day inbound / outbound counts for mini chart
    today = timezone.localdate()
    trend = []
    max_trend = 1
    for i in range(6, -1, -1):
        d     = today - timedelta(days=i)
        out_c = StockTransfer.objects.filter(from_location=location, transferred_at__date=d).count()
        in_c  = StockTransfer.objects.filter(to_location=location,   transferred_at__date=d).count()
        trend.append({'label': d.strftime('%a'), 'in': in_c, 'out': out_c,
                      'total': in_c + out_c, 'is_today': i == 0})
        if in_c + out_c > max_trend:
            max_trend = in_c + out_c

    # Recent dispatch records FROM this location
    recent_dispatches = DispatchRecord.objects.filter(
        product__stocklevel__location=location
    ).select_related('product').distinct().order_by('-scanned_at')[:20]

    return render(request, 'locations/detail.html', {
        'location':         location,
        'stock_levels':     stock_levels,
        'total_units':      total_units,
        'total_skus':       total_skus,
        'out_count':        out_count,
        'low_count':        low_count,
        'recent_transfers': recent_transfers,
        'trend':            trend,
        'max_trend':        max_trend,
    })


@csrf_exempt
@require_POST
def location_toggle(request, pk):
    location = get_object_or_404(Location, pk=pk)
    location.is_active = not location.is_active
    location.save(update_fields=['is_active'])
    return JsonResponse({'ok': True, 'is_active': location.is_active})


# ══════════════════════════════════════════════════════════════════════════════
# Module 7 — Worker Management
# ══════════════════════════════════════════════════════════════════════════════

def worker_list(request):
    q      = request.GET.get('q',      '').strip()
    status = request.GET.get('status', 'active').strip()

    qs = Worker.objects.all()
    if status == 'active':
        qs = qs.filter(is_active=True)
    elif status == 'inactive':
        qs = qs.filter(is_active=False)
    if q:
        qs = qs.filter(Q(worker_id__icontains=q) | Q(name__icontains=q))

    today      = timezone.localdate()
    week_start = today - timedelta(days=6)

    # Aggregate dispatch counts per worker_id
    all_dispatch_counts = {
        r['worker_id']: r['cnt']
        for r in DispatchRecord.objects.values('worker_id').annotate(cnt=Count('id'))
    }
    today_dispatch_counts = {
        r['worker_id']: r['cnt']
        for r in DispatchRecord.objects.filter(scanned_at__date=today)
                               .values('worker_id').annotate(cnt=Count('id'))
    }
    week_dispatch_counts = {
        r['worker_id']: r['cnt']
        for r in DispatchRecord.objects.filter(scanned_at__date__gte=week_start)
                               .values('worker_id').annotate(cnt=Count('id'))
    }
    return_counts = {
        r['worker_id']: r['cnt']
        for r in ReturnRecord.objects.values('worker_id').annotate(cnt=Count('id'))
    }
    # Last active date
    last_active = {
        r['worker_id']: r['last']
        for r in DispatchRecord.objects.values('worker_id')
                               .annotate(last=models_max('scanned_at'))
    }

    rows = []
    for w in qs:
        rows.append({
            'worker':        w,
            'total_dispatch': all_dispatch_counts.get(w.worker_id, 0),
            'today_dispatch': today_dispatch_counts.get(w.worker_id, 0),
            'week_dispatch':  week_dispatch_counts.get(w.worker_id, 0),
            'total_returns':  return_counts.get(w.worker_id, 0),
            'last_active':    last_active.get(w.worker_id),
        })

    # Sort by today's dispatches descending, then total
    rows.sort(key=lambda r: (-r['today_dispatch'], -r['total_dispatch']))

    active_count   = Worker.objects.filter(is_active=True).count()
    inactive_count = Worker.objects.filter(is_active=False).count()

    return render(request, 'workers/list.html', {
        'rows':           rows,
        'q':              q,
        'sel_status':     status,
        'active_count':   active_count,
        'inactive_count': inactive_count,
    })


def worker_add(request):
    error   = None
    message = None

    if request.method == 'POST':
        worker_id = request.POST.get('worker_id', '').strip().upper()
        name      = request.POST.get('name',      '').strip()

        if not worker_id:
            error = 'Worker ID is required.'
        elif not name:
            error = 'Worker name is required.'
        elif Worker.objects.filter(worker_id=worker_id).exists():
            error = f'Worker ID "{worker_id}" already exists.'
        else:
            Worker.objects.create(worker_id=worker_id, name=name)
            message = f'✓ Worker "{name}" ({worker_id}) created.'

    return render(request, 'workers/form.html', {
        'mode':    'add',
        'worker':  None,
        'error':   error,
        'message': message,
    })


def worker_edit(request, pk):
    worker  = get_object_or_404(Worker, pk=pk)
    error   = None
    message = None

    if request.method == 'POST':
        name = request.POST.get('name', '').strip()
        if not name:
            error = 'Worker name is required.'
        else:
            worker.name = name
            worker.save(update_fields=['name'])
            message = '✓ Worker name updated.'

    return render(request, 'workers/form.html', {
        'mode':    'edit',
        'worker':  worker,
        'error':   error,
        'message': message,
    })


def worker_profile(request, pk):
    worker = get_object_or_404(Worker, pk=pk)
    today      = timezone.localdate()
    week_start = today - timedelta(days=6)

    # 7-day dispatch trend
    trend = []
    max_trend = 1
    for i in range(6, -1, -1):
        d   = today - timedelta(days=i)
        cnt = DispatchRecord.objects.filter(
            worker_id=worker.worker_id, scanned_at__date=d).count()
        trend.append({'label': d.strftime('%a'), 'date': d.strftime('%d %b'),
                      'count': cnt, 'is_today': i == 0})
        if cnt > max_trend:
            max_trend = cnt

    total_dispatches  = DispatchRecord.objects.filter(worker_id=worker.worker_id).count()
    today_dispatches  = DispatchRecord.objects.filter(
        worker_id=worker.worker_id, scanned_at__date=today).count()
    week_dispatches   = DispatchRecord.objects.filter(
        worker_id=worker.worker_id, scanned_at__date__gte=week_start).count()
    total_returns     = ReturnRecord.objects.filter(worker_id=worker.worker_id).count()

    recent_dispatches = DispatchRecord.objects.filter(
        worker_id=worker.worker_id).select_related('product').order_by('-scanned_at')[:30]
    recent_returns    = ReturnRecord.objects.filter(
        worker_id=worker.worker_id).select_related('product').order_by('-returned_at')[:20]

    # Rank among active workers today
    today_leaderboard = list(
        DispatchRecord.objects.filter(scanned_at__date=today)
        .values('worker_id').annotate(cnt=Count('id')).order_by('-cnt')
    )
    rank = next((i + 1 for i, r in enumerate(today_leaderboard)
                 if r['worker_id'] == worker.worker_id), None)

    return render(request, 'workers/profile.html', {
        'worker':           worker,
        'trend':            trend,
        'max_trend':        max_trend,
        'total_dispatches': total_dispatches,
        'today_dispatches': today_dispatches,
        'week_dispatches':  week_dispatches,
        'total_returns':    total_returns,
        'recent_dispatches': recent_dispatches,
        'recent_returns':   recent_returns,
        'rank':             rank,
        'total_workers_today': len(today_leaderboard),
    })


@csrf_exempt
@require_POST
def worker_toggle(request, pk):
    worker = get_object_or_404(Worker, pk=pk)
    worker.is_active = not worker.is_active
    worker.save(update_fields=['is_active'])
    return JsonResponse({'ok': True, 'is_active': worker.is_active})


# ══════════════════════════════════════════════════════════════════════════════
# Module 3 — Returns & RMA
# ══════════════════════════════════════════════════════════════════════════════

def returns_scanner(request):
    locations = Location.objects.filter(is_active=True).order_by('name')
    reasons   = ReturnRecord.REASON_CHOICES
    dispositions = ReturnRecord.DISPOSITION_CHOICES
    return render(request, 'returns/scanner.html', {
        'locations':    locations,
        'reasons':      reasons,
        'dispositions': dispositions,
    })


@csrf_exempt
@require_POST
def returns_identify(request):
    """Same classify logic as dispatch identify — reused for returns scanner."""
    try:
        data = json.loads(request.body)
        raw  = data.get('scan', '').strip()
    except (json.JSONDecodeError, AttributeError):
        return JsonResponse({'type': 'unknown', 'error': 'Invalid request.'}, status=400)

    if not raw:
        return JsonResponse({'type': 'unknown', 'error': 'Empty scan.'})

    result = classify_scan(raw, Product.objects)

    if result['type'] == 'product':
        p = result['product']
        return JsonResponse({
            'type': 'product',
            'sku': p.sku_code,
            'name': p.product_name,
            'brand': p.brand,
            'barcode': p.barcode_value,
            'photo_url': p.photo.url if p.photo else None,
        })

    if result['type'] == 'order':
        # Try to find original dispatch
        original = DispatchRecord.objects.filter(order_id=result['value']).first()
        orig_info = None
        if original:
            orig_info = {
                'product_name':  original.product.product_name  if original.product else 'Not recorded',
                'sku':           original.product.sku_code      if original.product else '—',
                'brand':         original.product.brand         if original.product else '—',
                'barcode':       original.product.barcode_value if original.product else None,
                'dispatched_by': original.worker_name or original.worker_id,
                'dispatched_at': timezone.localtime(original.scanned_at).strftime('%d %b %Y, %H:%M'),
            }
        return JsonResponse({
            'type':     'order',
            'platform': result['platform'],
            'value':    result['value'],
            'original': orig_info,
        })

    return JsonResponse({'type': 'unknown', 'error': result['error']})


@csrf_exempt
@require_POST
def returns_confirm(request):
    try:
        data        = json.loads(request.body)
        order_id    = data.get('order_id',    '').strip()
        barcode     = data.get('barcode',     '').strip()
        location_id = data.get('location_id', '').strip()
        worker_id   = data.get('worker_id',   '').strip()
        worker_name = data.get('worker_name', '').strip()
        reason      = data.get('reason',      '').strip()
        disposition = data.get('disposition', '').strip()
        notes       = data.get('notes',       '').strip()
        platform    = data.get('platform',    '').strip()
    except (json.JSONDecodeError, AttributeError):
        return JsonResponse({'ok': False, 'error': 'Invalid request.'}, status=400)

    # Basic validation
    if not worker_id:
        return JsonResponse({'ok': False, 'error': 'No Worker ID set.'})
    if not order_id:
        return JsonResponse({'ok': False, 'error': 'No Order ID scanned.'})
    if not barcode:
        return JsonResponse({'ok': False, 'error': 'No product barcode scanned.'})
    if reason not in dict(ReturnRecord.REASON_CHOICES):
        return JsonResponse({'ok': False, 'error': 'Please select a return reason.'})
    if disposition not in dict(ReturnRecord.DISPOSITION_CHOICES):
        return JsonResponse({'ok': False, 'error': 'Please select a disposition.'})

    if not (FLIPKART_RE.match(order_id) or AMAZON_RE.match(order_id)):
        return JsonResponse({'ok': False, 'error': f'Invalid Order ID format: {order_id}'})

    # Product lookup
    try:
        product = Product.objects.get(barcode_value=barcode, is_active=True)
    except Product.DoesNotExist:
        return JsonResponse({'ok': False, 'error': f'Unknown product barcode: {barcode}'})

    # Location lookup
    try:
        location = Location.objects.get(pk=location_id, is_active=True)
    except (Location.DoesNotExist, ValueError):
        return JsonResponse({'ok': False, 'error': 'Invalid location selected.'})

    # Find original dispatch (nullable)
    original_dispatch = DispatchRecord.objects.filter(order_id=order_id).first()

    # Mismatch detection (only possible when original dispatch had a product recorded)
    mismatch = False
    if original_dispatch and original_dispatch.product_id and original_dispatch.product_id != product.pk:
        mismatch = True

    # Duplicate return guard
    if ReturnRecord.objects.filter(order_id=order_id, product=product).exists():
        return JsonResponse({
            'ok': False,
            'error': f'This return has already been recorded for Order {order_id} / {product.sku_code}.',
        })

    with transaction.atomic():
        rec = ReturnRecord.objects.create(
            order_id=order_id,
            product=product,
            original_dispatch=original_dispatch,
            location=location,
            platform=platform,
            return_reason=reason,
            disposition=disposition,
            mismatch_flag=mismatch,
            notes=notes,
            worker_id=worker_id,
            worker_name=worker_name,
            returned_at=timezone.now(),
        )

        # Auto-restock if disposition = RESTOCK
        if disposition == 'RESTOCK':
            sl, _ = StockLevel.objects.select_for_update().get_or_create(
                product=product, location=location, defaults={'qty_on_hand': 0})
            sl.qty_on_hand += 1
            sl.save()
            StockMovement.objects.create(
                product=product, location=location,
                movement_type='RETURN',
                qty_change=+1,
                reference=order_id,
                performed_by=worker_name or worker_id,
                notes=f'Return: {rec.get_return_reason_display()}',
            )

    returned_at_ist = timezone.localtime(rec.returned_at)
    photo_url = product.photo.url if product.photo else None

    return JsonResponse({
        'ok': True,
        'order_id':      order_id,
        'product_name':  product.product_name,
        'sku':           product.sku_code,
        'brand':         product.brand,
        'photo_url':     photo_url,
        'reason_label':  rec.get_return_reason_display(),
        'disp_label':    rec.get_disposition_display(),
        'location':      location.name,
        'timestamp':     returned_at_ist.strftime('%d %b %Y, %H:%M:%S'),
        'mismatch':      mismatch,
        'restocked':     disposition == 'RESTOCK',
        'pkg_damage':    reason == 'PKG_DAMAGE',
    })


def returns_records(request):
    qs = ReturnRecord.objects.select_related('product', 'location', 'original_dispatch').all()

    q          = request.GET.get('q',          '').strip()
    reason     = request.GET.get('reason',     '').strip()
    disp       = request.GET.get('disposition','').strip()
    loc_id     = request.GET.get('location',   '').strip()
    date_f     = request.GET.get('date',       '').strip()

    if q:
        qs = qs.filter(
            Q(order_id__icontains=q) |
            Q(product__sku_code__icontains=q) |
            Q(product__product_name__icontains=q) |
            Q(worker_id__icontains=q)
        )
    if reason:
        qs = qs.filter(return_reason=reason)
    if disp:
        qs = qs.filter(disposition=disp)
    if loc_id:
        qs = qs.filter(location_id=loc_id)
    if date_f:
        try:
            qs = qs.filter(returned_at__date=date.fromisoformat(date_f))
        except ValueError:
            pass

    today_count = ReturnRecord.objects.filter(returned_at__date=timezone.localdate()).count()
    locations   = Location.objects.filter(is_active=True)

    return render(request, 'returns/records.html', {
        'records':     qs[:500],
        'today_count': today_count,
        'locations':   locations,
        'reasons':     ReturnRecord.REASON_CHOICES,
        'dispositions':ReturnRecord.DISPOSITION_CHOICES,
        'q':           q,
        'sel_reason':  reason,
        'sel_disp':    disp,
        'sel_loc':     loc_id,
        'date_f':      date_f,
    })


def export_returns_xlsx(request):
    qs = ReturnRecord.objects.select_related('product', 'location').all()
    q      = request.GET.get('q',          '').strip()
    reason = request.GET.get('reason',     '').strip()
    disp   = request.GET.get('disposition','').strip()
    loc_id = request.GET.get('location',  '').strip()
    date_f = request.GET.get('date',      '').strip()

    if q:
        qs = qs.filter(
            Q(order_id__icontains=q) | Q(product__sku_code__icontains=q) |
            Q(product__product_name__icontains=q) | Q(worker_id__icontains=q)
        )
    if reason:  qs = qs.filter(return_reason=reason)
    if disp:    qs = qs.filter(disposition=disp)
    if loc_id:  qs = qs.filter(location_id=loc_id)
    if date_f:
        try:    qs = qs.filter(returned_at__date=date.fromisoformat(date_f))
        except ValueError: pass

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = 'Returns'
    hf    = Font(bold=True, color='FFFFFF')
    hfill = PatternFill('solid', fgColor='1a1a2e')
    headers = ['Returned At (IST)', 'Order ID', 'Platform', 'Product Name',
               'SKU', 'Brand', 'Return Reason', 'Disposition',
               'Location', 'Mismatch?', 'Worker ID', 'Worker Name', 'Notes']
    for col, h in enumerate(headers, 1):
        cell = ws.cell(row=1, column=col, value=h)
        cell.font = hf; cell.fill = hfill
        cell.alignment = Alignment(horizontal='center')

    for rec in qs:
        ws.append([
            timezone.localtime(rec.returned_at).strftime('%Y-%m-%d %H:%M:%S'),
            rec.order_id,
            rec.platform,
            rec.product.product_name,
            rec.product.sku_code,
            rec.product.brand,
            rec.get_return_reason_display(),
            rec.get_disposition_display(),
            rec.location.name,
            'YES' if rec.mismatch_flag else 'NO',
            rec.worker_id,
            rec.worker_name,
            rec.notes,
        ])

    for col in ws.columns:
        ws.column_dimensions[col[0].column_letter].width = min(
            max(len(str(c.value or '')) for c in col) + 4, 40)

    buf = io.BytesIO()
    wb.save(buf); buf.seek(0)
    fname = f'returns_{timezone.localdate().isoformat()}.xlsx'
    response = HttpResponse(buf.read(),
        content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
    response['Content-Disposition'] = f'attachment; filename="{fname}"'
    return response

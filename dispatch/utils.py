import re

# Standard Code 128 bar patterns (indices 0-105, then stop)
_PATTERNS = [
    "11011001100", "11001101100", "11001100110", "10010011000", "10010001100",
    "10001001100", "10011001000", "10011000100", "10001100100", "11001001000",
    "11001000100", "11000100100", "10110011100", "10011011100", "10011001110",
    "10111001100", "10011101100", "10011100110", "11001110010", "11001011100",
    "11001001110", "11011100100", "11001110100", "11101101110", "11101001100",
    "11100101100", "11100100110", "11101100100", "11100110100", "11100110010",
    "11011011000", "11011000110", "11000110110", "10100011000", "10001011000",
    "10001000110", "10110001000", "10001101000", "10001100010", "11010001000",
    "11000101000", "11000100010", "10110111000", "10110001110", "10001101110",
    "10111011000", "10111000110", "10001110110", "11101110110", "11010001110",
    "11000101110", "11011101000", "11011100010", "11011101110", "11101011000",
    "11101000110", "11100010110", "11101101000", "11101100010", "11100011010",
    "11101111010", "11001000010", "11110001010", "10100110000", "10100001100",
    "10010110000", "10010000110", "10000101100", "10000100110", "10110010000",
    "10110000100", "10011010000", "10011000010", "10000110100", "10000110010",
    "11000010010", "11001010000", "11110111010", "11000010100", "10001111010",
    "10100111100", "10010111100", "10010011110", "10111100100", "10011110100",
    "10011110010", "11110100100", "11110010100", "11110010010", "11011011110",
    "11011110110", "11110110110", "10101111000", "10100011110", "10001011110",
    "10111101000", "10111100010", "11110101000", "11110100010", "10111011110",
    "10111101110", "11101011110", "11110101110", "11010000100", "11010010000",
    "11010011100",  # 105 = Start C
]
_START_B = "11010010000"   # index 104
_STOP    = "1100011101011"  # 13 modules

# Code B: ASCII 32-126 → values 0-94
def _code_b_value(ch):
    v = ord(ch) - 32
    if not (0 <= v <= 94):
        raise ValueError(f"Character {ch!r} not in Code 128B range")
    return v


def barcode_to_svg(text, bar_width=2, bar_height=60):
    """Return an inline SVG string of a Code 128B barcode for *text*."""
    values = [_code_b_value(c) for c in text]

    # Checksum: start_B value (104) + sum of (position * value)
    check = (104 + sum((i + 1) * v for i, v in enumerate(values))) % 103

    # Build bit string: quiet(10) + start_B + data + check + stop + quiet(10)
    bits = "0" * 10
    bits += _START_B
    for v in values:
        bits += _PATTERNS[v]
    bits += _PATTERNS[check]
    bits += _STOP
    bits += "0" * 10

    width = len(bits) * bar_width
    height = bar_height

    rects = []
    x = 0
    i = 0
    while i < len(bits):
        bit = bits[i]
        run = 1
        while i + run < len(bits) and bits[i + run] == bit:
            run += 1
        if bit == '1':
            rects.append(
                f'<rect x="{x}" y="0" width="{run * bar_width}" height="{height}" fill="black"/>'
            )
        x += run * bar_width
        i += run

    svg = (
        f'<svg xmlns="http://www.w3.org/2000/svg" '
        f'width="{width}" height="{height}" '
        f'style="display:block;background:white">'
        + "".join(rects)
        + "</svg>"
    )
    return svg


# ── Scan classification ────────────────────────────────────────────────────────

FLIPKART_RE = re.compile(r'^OD\d{14,20}$')
AMAZON_RE   = re.compile(r'^\d{3}-\d{7}-\d{7}$')


def classify_scan(raw, product_qs):
    """
    Returns dict with keys:
      type: 'order' | 'product' | 'awb' | 'unknown'
      platform: 'Flipkart' | 'Amazon'  (only when type='order')
      product: Product instance         (only when type='product')
      value: str                        (only when type='order' or 'awb')
      error: str                        (only when type='unknown')

    AWB / tracking number: anything that is NOT an Order ID and NOT a product
    barcode, but is at least 6 characters long (all real courier AWBs are ≥ 8).
    """
    raw = raw.strip()

    # 1. Order ID
    if FLIPKART_RE.match(raw):
        return {'type': 'order', 'platform': 'Flipkart', 'value': raw}
    if AMAZON_RE.match(raw):
        return {'type': 'order', 'platform': 'Amazon', 'value': raw}

    # 2. Product barcode  (PRD-... format stored in our system)
    #    If it looks like our barcode format but isn't in the DB → hard error, not AWB
    if raw.upper().startswith('PRD-'):
        try:
            product = product_qs.get(barcode_value=raw.upper(), is_active=True)
            return {'type': 'product', 'product': product}
        except product_qs.model.DoesNotExist:
            return {'type': 'unknown', 'error': f'Unknown product barcode: {raw} — not found in system.'}
    try:
        product = product_qs.get(barcode_value=raw, is_active=True)
        return {'type': 'product', 'product': product}
    except product_qs.model.DoesNotExist:
        pass

    # 3. AWB / tracking number — any alphanumeric string ≥ 6 chars
    #    Covers Ekart, Delhivery, Xpressbees, Blue Dart, Amazon Logistics, etc.
    AWB_RE = re.compile(r'^[A-Za-z0-9\-]{6,}$')
    if AWB_RE.match(raw):
        return {'type': 'awb', 'value': raw}

    return {
        'type': 'unknown',
        'error': f'Unrecognised scan: "{raw}". Not a valid Order ID, product barcode, or AWB number.',
    }

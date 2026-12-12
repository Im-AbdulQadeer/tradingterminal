"""App icons (step 9), drawn by the server itself as PNG files, so the repository holds no pictures and the web app is installable.
Three candles (red, green, green) on the dark app colour. Kinds:
  any       rounded square with transparent corners (Android / desktop install icon)
  maskable  full square, the picture kept inside the middle 60% (the phone cuts its own shape)
  apple     full square without transparency (iPhone home screen icon)
  badge     white candles on transparent (small status bar icon of a push message)
Pure Python (zlib + struct), no picture library. Each size is drawn once and kept in memory."""
import functools, struct, zlib

BG = (16, 24, 35)
UP, DOWN, WHITE = (80, 201, 144), (255, 128, 119), (255, 255, 255)
# (centre x, wick top, wick bottom, body top, body bottom, colour) in a 0..1 box
CANDLES = ((0.20, 0.24, 0.84, 0.36, 0.66, DOWN), (0.50, 0.10, 0.74, 0.22, 0.58, UP), (0.80, 0.02, 0.52, 0.10, 0.40, UP))
BODY_HALF, WICK_HALF = 0.10, 0.022
SIZES = {"any": (192, 512), "maskable": (192, 512), "apple": (180,), "badge": (96,)}
SHARE = {"any": 0.66, "maskable": 0.52, "apple": 0.66, "badge": 0.82}      # how much of the icon the candles use
RADIUS = 0.22

def rects(size, kind):
    """The coloured rectangles (x0, y0, x1, y1, colour) in pixels."""
    box = size * SHARE[kind]
    ox, oy = (size - box) / 2, (size - box) / 2 + box * 0.04
    out = []
    for cx, w0, w1, b0, b1, colour in CANDLES:
        colour = WHITE if kind == "badge" else colour
        out.append((ox + (cx - WICK_HALF) * box, oy + w0 * box, ox + (cx + WICK_HALF) * box, oy + w1 * box, colour))
        out.append((ox + (cx - BODY_HALF) * box, oy + b0 * box, ox + (cx + BODY_HALF) * box, oy + b1 * box, colour))
    return out

def png(width, height, rows):
    """RGBA PNG from a list of rows (bytes of width * 4)."""
    raw = b"".join(b"\x00" + bytes(r) for r in rows)
    def chunk(tag, data):
        body = tag + data
        return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body) & 0xFFFFFFFF)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b""))

@functools.lru_cache(maxsize=16)
def render(kind, size):
    if kind not in SIZES: raise ValueError("unknown icon kind")
    clear = kind == "badge"
    base = bytes((0, 0, 0, 0)) if clear else bytes((*BG, 255))
    shapes = rects(size, kind)
    radius = RADIUS * size if kind == "any" else 0
    rows = []
    for y in range(size):
        row = bytearray(base * size)
        for x0, y0, x1, y1, colour in shapes:
            if y0 <= y + 0.5 < y1:
                a, b = max(0, round(x0)), min(size, round(x1))
                if b > a: row[a * 4:b * 4] = bytes((*colour, 255)) * (b - a)
        if radius and (y < radius or y >= size - radius):
            cy = radius if y < radius else size - radius
            for x in list(range(0, int(radius) + 2)) + list(range(size - int(radius) - 2, size)):
                cx = radius if x < size / 2 else size - radius
                inside = radius - ((x + 0.5 - cx) ** 2 + (y + 0.5 - cy) ** 2) ** 0.5       # > 0 inside the rounded corner
                if (x + 0.5 < radius or x + 0.5 > size - radius) and inside < 0.5:
                    alpha = max(0.0, min(1.0, inside + 0.5))
                    row[x * 4 + 3] = round(row[x * 4 + 3] * alpha)
        rows.append(row)
    return png(size, size, rows)

def by_name(name):
    """'192', '512', 'maskable-512', 'apple-180', 'badge' -> PNG bytes, or None for an unknown name."""
    table = {"192": ("any", 192), "512": ("any", 512), "maskable-192": ("maskable", 192), "maskable-512": ("maskable", 512),
             "apple-180": ("apple", 180), "badge": ("badge", 96)}
    return render(*table[name]) if name in table else None

"""Draws the textures of the arrow shapes (DDS, DXT5 compressed as ESOUI recommends), for each shape:
  textures/<name>.dds       the shape, white with a darker rim
  textures/<name>_body.dds  the same shape without rim, for the copies that form its side

Shapes: arrow (navigation arrow), arrow_shaft (block arrow with shaft), compass (simple compass rose).

Usage (from the repository folder):  python tools/make_arrow_texture.py [preview folder]

Every shape points up (north), white with a darker rim, so the addon can tint it with SetColor. It has no light direction drawn in: the texture is rotated freely, and a drawn highlight would turn
with it (seen from below when the arrow points backwards). The 3D look comes from the addon (tilt and copies).

The textures are only gray with alpha, so the DXT5 color endpoints lie on the gray line. The written file is decoded
again and compared with the drawing; the preview shows the decoded texture.
"""
import os
import struct
import sys
import zlib

SIZE = 128
MIP_LEVELS = 2            # only the largest mipmaps: on a tilted control the game picks far too small ones
SAMPLES = 8               # supersampling per axis for smooth edges
RIM_WIDTH = 0.025         # width of the darker rim, relative to the texture size
RIM_GRAY = 0.55           # brightness of the rim (multiplied with the arrow color in game)

MAX_RADIUS = 0.49         # every point stays this close to the middle, so the rotated texture is never cut off
COMPASS_SIDE_GRAY = 0.7   # brightness of the east, south and west points of the compass rose

# x to the right, y down, 0..1
SHAPES = {
    # tip, right corner, notch, left corner
    "arrow": [(0.5, 0.06), (0.84, 0.88), (0.5, 0.70), (0.16, 0.88)],
    # tip, right end of the head, shaft (right top, right bottom, left bottom, left top), left end of the head
    "arrow_shaft": [(0.5, 0.04), (0.90, 0.48), (0.67, 0.48), (0.67, 0.96), (0.33, 0.96), (0.33, 0.48), (0.10, 0.48)],
    # four points around the middle, north longer than the others; turns around the middle, not its centroid
    "compass": [(0.5, 0.03), (0.60, 0.40), (0.86, 0.5), (0.60, 0.60), (0.5, 0.86), (0.40, 0.60),
                (0.14, 0.5), (0.40, 0.40)],
}

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def centered(points):
    """Moves the polygon so that its area centroid lies in the middle: the texture rotates around it."""
    area = cx = cy = 0.0
    for (x1, y1), (x2, y2) in zip(points, points[1:] + points[:1]):
        cross = x1 * y2 - x2 * y1
        area += cross
        cx += (x1 + x2) * cross
        cy += (y1 + y2) * cross
    cx, cy = cx / (3 * area), cy / (3 * area)
    return [(x + 0.5 - cx, y + 0.5 - cy) for x, y in points]


def fitted(points):
    """Shrinks the polygon around the middle if a point lies farther than MAX_RADIUS from it."""
    radius = max(((x - 0.5) ** 2 + (y - 0.5) ** 2) ** 0.5 for x, y in points)
    factor = min(1.0, MAX_RADIUS / radius)
    return [(0.5 + (x - 0.5) * factor, 0.5 + (y - 0.5) * factor) for x, y in points]


def compass_fill(x, y):
    """The north point of the compass rose is bright, the others darker: the main direction is clear."""
    return 1.0 if y < 0.5 and abs(x - 0.5) < 0.5 - y else COMPASS_SIDE_GRAY


def inside(points, x, y):
    result = False
    for (x1, y1), (x2, y2) in zip(points, points[1:] + points[:1]):
        if (y1 > y) != (y2 > y) and x < x1 + (y - y1) * (x2 - x1) / (y2 - y1):
            result = not result
    return result


def edge_distance(points, x, y):
    best = 1.0
    for (x1, y1), (x2, y2) in zip(points, points[1:] + points[:1]):
        dx, dy = x2 - x1, y2 - y1
        t = max(0.0, min(1.0, ((x - x1) * dx + (y - y1) * dy) / (dx * dx + dy * dy)))
        px, py = x1 + t * dx - x, y1 + t * dy - y
        best = min(best, (px * px + py * py) ** 0.5)
    return best


def draw(points, rim_gray, fill=lambda x, y: 1.0):
    """Returns rows of (gray, alpha) pairs, both 0..1. The rim is rim_gray times the fill brightness."""
    xs = [p[0] for p in points]
    ys = [p[1] for p in points]
    pixels = []
    for row in range(SIZE):
        line = []
        for col in range(SIZE):
            coverage = gray_sum = 0.0
            if min(xs) - 0.01 <= (col + 1) / SIZE and (col / SIZE) <= max(xs) + 0.01 \
                    and min(ys) - 0.01 <= (row + 1) / SIZE and (row / SIZE) <= max(ys) + 0.01:
                for sy in range(SAMPLES):
                    for sx in range(SAMPLES):
                        x = (col + (sx + 0.5) / SAMPLES) / SIZE
                        y = (row + (sy + 0.5) / SAMPLES) / SIZE
                        if inside(points, x, y):
                            coverage += 1
                            gray = fill(x, y)
                            gray_sum += gray * rim_gray if edge_distance(points, x, y) < RIM_WIDTH else gray
            n = SAMPLES * SAMPLES
            # transparent pixels get the edge brightness, so filtering at the edge does not blend in black
            line.append((gray_sum / coverage if coverage else rim_gray, coverage / n))
        pixels.append(line)
    return pixels


def downsample(pixels):
    size = len(pixels) // 2
    result = []
    for row in range(size):
        line = []
        for col in range(size):
            block = [pixels[2 * row + r][2 * col + c] for r in (0, 1) for c in (0, 1)]
            alpha = sum(a for _, a in block)
            gray = sum(g * a for g, a in block) / alpha if alpha else sum(g for g, _ in block) / 4
            line.append((gray, alpha / 4))
        result.append(line)
    return result


def to_565(gray):
    """16-bit color of a gray value 0..255 and the gray it decodes to."""
    r, g = round(gray * 31 / 255), round(gray * 63 / 255)
    return (r << 11) | (g << 5) | r, (r * 255 / 31 * 2 + g * 255 / 63) / 3


def alpha_palette(a0, a1):
    # codes 0 and 1 are a0 and a1, codes 2..7 lie between them
    return [a0, a1] + [((8 - i) * a0 + (i - 1) * a1) / 7 for i in range(2, 8)]


def encode_block(block):
    """DXT5 block of 16 (gray, alpha) pairs (0..255): 8 bytes alpha, 8 bytes color."""
    alphas = [a for _, a in block]
    a0, a1 = max(alphas), min(alphas)
    alpha_bits = 0
    if a0 != a1:
        palette = alpha_palette(a0, a1)
        for i, a in enumerate(alphas):
            alpha_bits |= min(range(8), key=lambda c: abs(palette[c] - a)) << (3 * i)

    visible = [g for g, a in block if a > 0] or [g for g, _ in block]
    color0, gray0 = to_565(max(visible))
    color1, gray1 = to_565(min(visible))
    # DXT5 always uses four colors: color0, color1 and two between them
    palette = [gray0, gray1, (2 * gray0 + gray1) / 3, (gray0 + 2 * gray1) / 3]
    color_bits = 0
    for i, (gray, _) in enumerate(block):
        color_bits |= min(range(4), key=lambda c: abs(palette[c] - gray)) << (2 * i)
    return struct.pack("<BB", a0, a1) + alpha_bits.to_bytes(6, "little") + struct.pack("<HHI", color0, color1, color_bits)


def to_dxt5(pixels):
    size = len(pixels)
    data = bytearray()
    for by in range(0, size, 4):
        for bx in range(0, size, 4):
            block = [(round(pixels[by + y][bx + x][0] * 255), round(pixels[by + y][bx + x][1] * 255))
                     for y in range(4) for x in range(4)]
            data += encode_block(block)
    return bytes(data)


def decode_dxt5(data, size):
    """Rows of (gray, alpha) pairs (0..1) of one level, to check the encoder."""
    pixels = [[None] * size for _ in range(size)]
    blocks = size // 4
    for index in range(blocks * blocks):
        chunk = data[16 * index:16 * index + 16]
        a0, a1 = chunk[0], chunk[1]
        alpha_bits = int.from_bytes(chunk[2:8], "little")
        alphas = alpha_palette(a0, a1)
        color0, color1, color_bits = struct.unpack("<HHI", chunk[8:16])
        grays = []
        for color in (color0, color1):
            r, g = color >> 11, (color >> 5) & 63
            grays.append((r * 255 / 31 * 2 + g * 255 / 63) / 3)
        colors = grays + [(2 * grays[0] + grays[1]) / 3, (grays[0] + 2 * grays[1]) / 3]
        by, bx = divmod(index, blocks)
        for i in range(16):
            gray = colors[(color_bits >> (2 * i)) & 3]
            alpha = alphas[(alpha_bits >> (3 * i)) & 7] if a0 != a1 else a0
            pixels[4 * by + i // 4][4 * bx + i % 4] = (gray / 255, alpha / 255)
    return pixels


def write_dds(path, encoded, size):
    flags = 0x1 | 0x2 | 0x4 | 0x1000 | 0x20000 | 0x80000  # caps, height, width, pixel format, mipmaps, linear size
    pixel_format = struct.pack("<2I4s5I", 32, 0x4, b"DXT5", 0, 0, 0, 0, 0)
    caps = 0x1000 | 0x8 | 0x400000                        # texture, complex, mipmap
    header = struct.pack("<7I", 124, flags, size, size, len(encoded[0]), 0, len(encoded)) + b"\0" * 44 \
        + pixel_format + struct.pack("<5I", caps, 0, 0, 0, 0)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(b"DDS " + header)
        for level in encoded:
            f.write(level)


def write_png(path, pixels, background=(90, 120, 160)):
    """Preview on a colored background, tinted light blue like the known-wayshrine color."""
    tint = (0.45, 0.85, 1.0)
    raw = bytearray()
    for line in pixels:
        raw.append(0)
        for gray, alpha in line:
            for channel in range(3):
                value = gray * tint[channel] * 255 * alpha + background[channel] * (1 - alpha)
                raw.append(round(value))
    size = len(pixels)

    def chunk(kind, payload):
        return struct.pack(">I", len(payload)) + kind + payload + struct.pack(">I", zlib.crc32(kind + payload))

    with open(path, "wb") as f:
        f.write(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">2I5B", size, size, 8, 2, 0, 0, 0))
                + chunk(b"IDAT", zlib.compress(bytes(raw), 9)) + chunk(b"IEND", b""))


def main():
    preview = sys.argv[1] if len(sys.argv) > 1 else None
    for name, polygon in SHAPES.items():
        points = fitted(polygon if name == "compass" else centered(polygon))
        fill = compass_fill if name == "compass" else (lambda x, y: 1.0)
        write_shape(name, points, fill, preview)


def write_shape(name, points, fill, preview):
    for suffix, rim_gray in (("", RIM_GRAY), ("_body", 1.0)):
        path = os.path.join(ROOT, "textures", name + suffix + ".dds")
        # the side has one color, a darker part would show up as a stripe
        levels = [draw(points, rim_gray, fill if not suffix else (lambda x, y: 1.0))]
        while len(levels) < MIP_LEVELS:
            levels.append(downsample(levels[-1]))
        encoded = [to_dxt5(level) for level in levels]
        write_dds(path, encoded, SIZE)
        decoded = decode_dxt5(encoded[0], SIZE)
        # error only where the texture is visible: the gray of transparent pixels does not matter
        error = max(max(abs(d[0] - o[0]) * o[1], abs(d[1] - o[1]))
                    for drow, orow in zip(decoded, levels[0]) for d, o in zip(drow, orow))
        print(f"Wrote {path} ({SIZE}x{SIZE}, DXT5, {len(levels)} mipmap levels, max error {error * 255:.1f}/255)")
        if preview and not suffix:
            os.makedirs(preview, exist_ok=True)
            png = os.path.join(preview, name + ".png")
            write_png(png, decoded)
            print(f"Preview {png}")


if __name__ == "__main__":
    main()

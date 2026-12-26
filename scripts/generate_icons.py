"""Generate high-resolution multi-size Windows .ico and SVG icons for TreeVCS.

Produces:
- scripts/app_icon.ico (16, 24, 32, 48, 64, 128, 256 px RGBA PNG-in-ICO)
- scripts/treeignore_icon.ico (16, 24, 32, 48, 64, 128, 256 px RGBA PNG-in-ICO)
- scripts/assets/treevcs_icon.svg
- scripts/assets/treeignore_icon.svg

Zero external dependencies required (uses stdlib math, struct, zlib).
"""

import math
import os
import struct
import zlib

SIZES = [16, 24, 32, 48, 64, 128, 256]


def _clamp(val, lo=0.0, hi=1.0):
    return lo if val < lo else hi if val > hi else val


def _smoothstep(edge0, edge1, x):
    t = _clamp((x - edge0) / (edge1 - edge0))
    return t * t * (3.0 - 2.0 * t)


def _sd_rounded_box(px, py, bx, by, r):
    qx = abs(px) - bx + r
    qy = abs(py) - by + r
    return (
        math.hypot(max(qx, 0.0), max(qy, 0.0))
        + min(max(qx, qy), 0.0)
        - r
    )


def _sd_segment(px, py, ax, ay, bx, by):
    pax, pay = px - ax, py - ay
    bax, bay = bx - ax, by - ay
    denom = bax * bax + bay * bay
    h = _clamp((pax * bax + pay * bay) / denom) if denom > 0 else 0.0
    return math.hypot(pax - bax * h, pay - bay * h)


def _blend(dst, src):
    """Alpha-composite premultiplied-free RGBA tuples (0..1)."""
    sr, sg, sb, sa = src
    dr, dg, db, da = dst
    out_a = sa + da * (1.0 - sa)
    if out_a <= 1e-6:
        return (0.0, 0.0, 0.0, 0.0)
    out_r = (sr * sa + dr * da * (1.0 - sa)) / out_a
    out_g = (sg * sa + dg * da * (1.0 - sa)) / out_a
    out_b = (sb * sa + db * da * (1.0 - sa)) / out_a
    return (out_r, out_g, out_b, out_a)


def _render_icon(size, ignore_variant=False):
    """Render icon in normalized [-1, 1] coordinate space with 3x3 supersampling."""
    pixels = bytearray(size * size * 4)
    ss = 3
    inv_ss = 1.0 / ss
    aa = 1.6 / size  # anti-aliasing band width in normalized units

    # Rotated diamond half-extent and corner radius (Git-style diamond)
    half_box = 0.61
    corner_r = 0.13
    cos45 = math.cos(math.pi / 4.0)
    sin45 = math.sin(math.pi / 4.0)

    # Branch graph geometry in normalized [-1, 1] coordinates
    # Main trunk from top-ish to bottom, plus two angled branches (Git-style tree graph)
    n_top = (0.0, -0.44)
    n_mid = (0.0, -0.02)
    n_bot = (0.0, 0.44)
    n_right = (0.34, 0.08)
    n_left = (-0.32, -0.22)

    stem_r = 0.072
    node_r = 0.122
    hole_r = 0.048

    for y in range(size):
        for x in range(size):
            acc_r = acc_g = acc_b = acc_a = 0.0
            for sy in range(ss):
                for sx in range(ss):
                    nx = ((x + (sx + 0.5) * inv_ss) / size) * 2.0 - 1.0
                    ny = ((y + (sy + 0.5) * inv_ss) / size) * 2.0 - 1.0

                    # Rotate 45 deg for diamond SDF
                    rx = nx * cos45 - ny * sin45
                    ry = nx * sin45 + ny * cos45
                    d_diamond = _sd_rounded_box(rx, ry, half_box, half_box, corner_r)

                    col = (0.0, 0.0, 0.0, 0.0)

                    # Soft drop shadow underneath
                    d_shadow = _sd_rounded_box(
                        (nx) * cos45 - (ny - 0.03) * sin45,
                        (nx) * sin45 + (ny - 0.03) * cos45,
                        half_box,
                        half_box,
                        corner_r,
                    )
                    if d_shadow < 0.08:
                        sh_a = (1.0 - _smoothstep(-0.02, 0.08, d_shadow)) * 0.22
                        col = _blend(col, (0.0, 0.0, 0.0, sh_a))

                    if d_diamond < aa:
                        alpha_bg = 1.0 - _smoothstep(-aa, aa, d_diamond)
                        t = _clamp((nx + ny + 1.4) / 2.8)
                        if ignore_variant:
                            # Slate-charcoal Git-ignore palette
                            r = (0.39 * (1 - t) + 0.22 * t)
                            g = (0.45 * (1 - t) + 0.27 * t)
                            b = (0.55 * (1 - t) + 0.35 * t)
                        else:
                            # Rich Git-inspired emerald-forest palette
                            r = (0.14 * (1 - t) + 0.06 * t)
                            g = (0.76 * (1 - t) + 0.50 * t)
                            b = (0.38 * (1 - t) + 0.25 * t)

                        # Subtle inner bevel highlight
                        if d_diamond > -0.04:
                            r = min(1.0, r + 0.06)
                            g = min(1.0, g + 0.06)
                            b = min(1.0, b + 0.06)

                        col = _blend(col, (r, g, b, alpha_bg))

                        # White branching tree graph
                        d_trunk = _sd_segment(nx, ny, n_top[0], n_top[1], n_bot[0], n_bot[1]) - stem_r
                        d_br1 = _sd_segment(nx, ny, n_mid[0], n_mid[1], n_right[0], n_right[1]) - stem_r
                        d_br2 = _sd_segment(nx, ny, n_mid[0], n_mid[1], n_left[0], n_left[1]) - stem_r
                        d_nodes = min(
                            math.hypot(nx - n_top[0], ny - n_top[1]) - node_r,
                            math.hypot(nx - n_bot[0], ny - n_bot[1]) - node_r,
                            math.hypot(nx - n_right[0], ny - n_right[1]) - node_r,
                            math.hypot(nx - n_left[0], ny - n_left[1]) - node_r,
                        )
                        d_graph = min(d_trunk, d_br1, d_br2, d_nodes)

                        if d_graph < aa:
                            g_alpha = (1.0 - _smoothstep(-aa, aa, d_graph)) * alpha_bg
                            if ignore_variant:
                                col = _blend(col, (0.90, 0.93, 0.96, g_alpha * 0.88))
                            else:
                                col = _blend(col, (1.0, 1.0, 1.0, g_alpha))

                        # Colored center pinholes inside commit nodes
                        d_holes = min(
                            math.hypot(nx - n_top[0], ny - n_top[1]) - hole_r,
                            math.hypot(nx - n_bot[0], ny - n_bot[1]) - hole_r,
                            math.hypot(nx - n_right[0], ny - n_right[1]) - hole_r,
                            math.hypot(nx - n_left[0], ny - n_left[1]) - hole_r,
                        )
                        if d_holes < aa:
                            h_alpha = (1.0 - _smoothstep(-aa, aa, d_holes)) * alpha_bg
                            col = _blend(col, (r, g, b, h_alpha))

                        # Prohibition diagonal slash for .treeignore icon
                        if ignore_variant:
                            d_ring = abs(math.hypot(nx, ny) - 0.44) - 0.055
                            d_slash = _sd_segment(nx, ny, -0.31, -0.31, 0.31, 0.31) - 0.055
                            d_ban = min(d_ring, d_slash)
                            if d_ban < aa:
                                b_alpha = (1.0 - _smoothstep(-aa, aa, d_ban)) * alpha_bg
                                col = _blend(col, (0.94, 0.27, 0.27, b_alpha))

                    acc_r += col[0]
                    acc_g += col[1]
                    acc_b += col[2]
                    acc_a += col[3]

            inv_samples = 1.0 / (ss * ss)
            idx = (y * size + x) * 4
            pixels[idx] = int(_clamp(acc_r * inv_samples) * 255 + 0.5)
            pixels[idx + 1] = int(_clamp(acc_g * inv_samples) * 255 + 0.5)
            pixels[idx + 2] = int(_clamp(acc_b * inv_samples) * 255 + 0.5)
            pixels[idx + 3] = int(_clamp(acc_a * inv_samples) * 255 + 0.5)

    return bytes(pixels)


def _encode_png(width, height, rgba_bytes):
    """Minimal valid RGBA PNG encoder using stdlib zlib."""
    def chunk(tag, data):
        body = tag + data
        return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body) & 0xFFFFFFFF)

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)
    raw = bytearray()
    stride = width * 4
    for y in range(height):
        raw.append(0)  # Filter type 0 (None)
        raw.extend(rgba_bytes[y * stride : (y + 1) * stride])
    idat = zlib.compress(bytes(raw), level=9)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", idat) + chunk(b"IEND", b"")


def write_ico(path, ignore_variant=False):
    images = []
    for sz in SIZES:
        rgba = _render_icon(sz, ignore_variant=ignore_variant)
        images.append((sz, _encode_png(sz, sz, rgba)))

    header = struct.pack("<HHH", 0, 1, len(images))
    offset = 6 + 16 * len(images)
    entries = bytearray()
    payload = bytearray()
    for sz, png_data in images:
        w_byte = 0 if sz >= 256 else sz
        h_byte = 0 if sz >= 256 else sz
        entries.extend(struct.pack("<BBBBHHII", w_byte, h_byte, 0, 0, 1, 32, len(png_data), offset))
        payload.extend(png_data)
        offset += len(png_data)

    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(header + bytes(entries) + bytes(payload))


def write_svgs(assets_dir):
    os.makedirs(assets_dir, exist_ok=True)
    app_svg = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 256 256">
  <defs>
    <linearGradient id="treeGrad" x1="0%" y1="0%" x2="100%" y2="100%">
      <stop offset="0%" stop-color="#22C55E"/>
      <stop offset="100%" stop-color="#15803D"/>
    </linearGradient>
  </defs>
  <g transform="translate(128 128) rotate(45)">
    <rect x="-78" y="-78" width="156" height="156" rx="22" fill="url(#treeGrad)"/>
  </g>
  <g stroke="#FFFFFF" stroke-width="18" stroke-linecap="round" fill="none">
    <line x1="128" y1="72" x2="128" y2="184"/>
    <line x1="128" y1="126" x2="172" y2="138"/>
    <line x1="128" y1="126" x2="86" y2="100"/>
  </g>
  <circle cx="128" cy="72" r="15" fill="#FFFFFF"/>
  <circle cx="128" cy="184" r="15" fill="#FFFFFF"/>
  <circle cx="172" cy="138" r="15" fill="#FFFFFF"/>
  <circle cx="86" cy="100" r="15" fill="#FFFFFF"/>
  <circle cx="128" cy="72" r="6" fill="#16A34A"/>
  <circle cx="128" cy="184" r="6" fill="#16A34A"/>
  <circle cx="172" cy="138" r="6" fill="#16A34A"/>
  <circle cx="86" cy="100" r="6" fill="#16A34A"/>
</svg>
"""
    ignore_svg = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 256 256">
  <defs>
    <linearGradient id="ignGrad" x1="0%" y1="0%" x2="100%" y2="100%">
      <stop offset="0%" stop-color="#64748B"/>
      <stop offset="100%" stop-color="#334155"/>
    </linearGradient>
  </defs>
  <g transform="translate(128 128) rotate(45)">
    <rect x="-78" y="-78" width="156" height="156" rx="22" fill="url(#ignGrad)"/>
  </g>
  <g stroke="#E2E8F0" stroke-width="16" stroke-linecap="round" fill="none" opacity="0.9">
    <line x1="128" y1="74" x2="128" y2="182"/>
    <line x1="128" y1="126" x2="170" y2="138"/>
    <line x1="128" y1="126" x2="88" y2="100"/>
  </g>
  <circle cx="128" cy="74" r="13" fill="#E2E8F0"/>
  <circle cx="128" cy="182" r="13" fill="#E2E8F0"/>
  <circle cx="170" cy="138" r="13" fill="#E2E8F0"/>
  <circle cx="88" cy="100" r="13" fill="#E2E8F0"/>
  <circle cx="128" cy="128" r="56" fill="none" stroke="#EF4444" stroke-width="14"/>
  <line x1="88" y1="88" x2="168" y2="168" stroke="#EF4444" stroke-width="14" stroke-linecap="round"/>
</svg>
"""
    with open(os.path.join(assets_dir, "treevcs_icon.svg"), "w", encoding="utf-8") as f:
        f.write(app_svg)
    with open(os.path.join(assets_dir, "treeignore_icon.svg"), "w", encoding="utf-8") as f:
        f.write(ignore_svg)


if __name__ == "__main__":
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    scripts_dir = os.path.join(root, "scripts")
    write_ico(os.path.join(scripts_dir, "app_icon.ico"), ignore_variant=False)
    write_ico(os.path.join(scripts_dir, "treeignore_icon.ico"), ignore_variant=True)
    write_svgs(os.path.join(scripts_dir, "assets"))
    print("Generated scripts/app_icon.ico, scripts/treeignore_icon.ico, and SVG assets.")

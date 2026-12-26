"""app_icon.py - Vector-quality icon renderer for WhisperTrad.

Generates:
1. The Concept C app icon (deep navy squircle + speech bubble turning cyan
   soundwave bars into off-white text lines) as a transparent multi-size
   Windows ``.ico`` (16..256 px) with small-size stroke tuning.
2. Transparent-background System Tray state icons (minimalist microphone
   outline matching ``bubble.py``'s state palette: idle / recording /
   processing / locked / error / paused).

Uses Pillow with 4x-8x supersampling so curves, rounded corners, and edges
stay crisp at every DPI with zero extra runtime dependencies.

Run directly to regenerate ``assets/whispertrad.ico``:
    py -3.10 app_icon.py
"""
import math
import os
import sys

# Palette aligned with settings.py (BRAND_ACCENT), settings_gui.py (_PALETTE),
# and bubble.py (state colours).
BG_TOP = (20, 32, 51)          # #142033
BG_BOTTOM = (11, 18, 32)       # #0B1220
BORDER_TOP = (72, 118, 158)    # subtle cyan-tinted steel edge
BORDER_BOTTOM = (28, 48, 72)
CYAN = (34, 210, 255)          # #22D2FF
OFF_WHITE = (241, 245, 249)    # #F1F5F9

TRAY_COLORS = {
    "idle": (203, 213, 225),        # #CBD5E1 (dark taskbar)
    "idle_light": (30, 41, 59),     # #1E293B (light taskbar)
    "recording": (34, 210, 255),    # #22D2FF (bubble.CYAN)
    "processing": (255, 194, 77),   # #FFC24D (bubble.AMBER)
    "locked": (170, 130, 255),      # #AA82FF (bubble.VIOLET)
    "error": (255, 93, 93),         # #FF5D5D (bubble.RED)
    "paused": (100, 116, 139),      # #64748B
}

ICO_SIZES = (16, 20, 24, 32, 48, 64, 128, 256)
DEFAULT_ICO_PATH = os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "assets", "whispertrad.ico")


def is_light_taskbar():
    """Return True if Windows taskbar uses the light theme; False on error."""
    if sys.platform != "win32":
        return False
    try:
        import winreg
        key_path = (r"Software\Microsoft\Windows\CurrentVersion"
                    r"\Themes\Personalize")
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key_path) as key:
            val, _ = winreg.QueryValueEx(key, "SystemUsesLightTheme")
            return bool(val)
    except Exception:
        return False


def _lerp_color(c0, c1, t):
    t = max(0.0, min(1.0, t))
    return tuple(int(round(a + (b - a) * t)) for a, b in zip(c0, c1))


def _vertical_gradient(size, c_top, c_bot):
    """Create a vertical RGBA gradient image."""
    from PIL import Image
    strip = Image.new("RGBA", (1, size))
    pixels = [_lerp_color(c_top, c_bot, y / max(1, size - 1)) + (255,)
              for y in range(size)]
    strip.putdata(pixels)
    return strip.resize((size, size), Image.NEAREST)


def _squircle_mask(size, margin, radius):
    """Anti-aliased rounded-square alpha mask (Windows 11 proportions)."""
    from PIL import Image, ImageDraw
    mask = Image.new("L", (size, size), 0)
    d = ImageDraw.Draw(mask)
    d.rounded_rectangle(
        (margin, margin, size - 1 - margin, size - 1 - margin),
        radius=radius,
        fill=255,
    )
    return mask


def _draw_thick_polyline(draw, pts, width, color):
    """Draw a smooth rounded-join, rounded-cap polyline.

    Pillow's ellipse bounds are pixel-inclusive (spanning ``2*r + 1`` px) while
    ``line(width=w)`` spans ``w`` px, so subtract 0.5 px from ``r`` to avoid
    1 px bumps at polyline vertices.
    """
    w = max(1, int(round(width)))
    r = max(0.0, (w - 1) / 2.0)
    for i in range(len(pts) - 1):
        draw.line((pts[i], pts[i + 1]), fill=color, width=w)
    for x, y in pts:
        draw.ellipse((x - r, y - r, x + r, y + r), fill=color)


def _arc_points(cx, cy, r, start_deg, end_deg, steps=24):
    pts = []
    for i in range(steps + 1):
        ang = math.radians(start_deg + (end_deg - start_deg) * (i / steps))
        pts.append((cx + r * math.cos(ang), cy + r * math.sin(ang)))
    return pts


def _draw_speech_bubble(canvas, cx, cy, w, h, stroke, color):
    """Draw a razor-smooth rounded-pill speech bubble with bottom-left tail.

    Uses exact outer-minus-inner rounded rectangles plus rounded tail edges
    instead of a segmented polyline, so curves stay silky at 256 px.
    """
    from PIL import Image, ImageChops, ImageDraw

    S = canvas.size[0]
    hw = stroke / 2.0
    r = h / 2.0
    left = cx - w / 2.0
    right = cx + w / 2.0
    top = cy - h / 2.0
    bot = cy + h / 2.0

    # Tail anchors along the lower-left pill edge (matching Concept C).
    tail_right_x = left + w * 0.42
    tail_tip_x = left + w * 0.25
    tail_tip_y = bot + h * 0.25
    tail_left_x = left + w * 0.23
    lcx = left + r
    dx = tail_left_x - lcx
    tail_join_y = cy + math.sqrt(max(0.0, r * r - dx * dx))

    # 1. Outer silhouette: pill + tail body (rounded via stroke-width edges).
    outer = Image.new("L", (S, S), 0)
    od = ImageDraw.Draw(outer)
    od.rounded_rectangle(
        (left - hw, top - hw, right + hw, bot + hw),
        radius=r + hw,
        fill=255,
    )
    od.polygon(
        [(tail_left_x, tail_join_y), (tail_tip_x, tail_tip_y),
         (tail_right_x, bot)],
        fill=255,
    )
    _draw_thick_polyline(
        od,
        [(tail_left_x, tail_join_y), (tail_tip_x, tail_tip_y),
         (tail_right_x, bot)],
        stroke,
        255,
    )

    # 2. Inner cutout: pill interior + sharp inner tail wedge so stroke stays
    # uniform around the tail tip and meets the bottom edge cleanly.
    inner = Image.new("L", (S, S), 0)
    idraw = ImageDraw.Draw(inner)
    inner_r = max(1.0, r - hw)
    idraw.rounded_rectangle(
        (left + hw, top + hw, right - hw, bot - hw),
        radius=inner_r,
        fill=255,
    )
    # Offset the two tail edges inward by hw along their inward normals so
    # the tail walls have exact uniform thickness matching the pill ring.
    def _inward_line(p0, p1, dist, ref_pt):
        vx, vy = p1[0] - p0[0], p1[1] - p0[1]
        length = math.hypot(vx, vy) or 1.0
        nx, ny = -vy / length, vx / length
        if (ref_pt[0] - p0[0]) * nx + (ref_pt[1] - p0[1]) * ny < 0:
            nx, ny = -nx, -ny
        return (
            (p0[0] + nx * dist, p0[1] + ny * dist),
            (p1[0] + nx * dist, p1[1] + ny * dist),
        )

    ref = ((tail_left_x + tail_right_x) / 2.0, bot - h * 0.25)
    l0, l1 = _inward_line((tail_left_x, tail_join_y), (tail_tip_x, tail_tip_y), hw, ref)
    r0, r1 = _inward_line((tail_tip_x, tail_tip_y), (tail_right_x, bot), hw, ref)
    # Intersect shifted left & right edges to find the exact inner tip.
    def _intersect(a0, a1, b0, b1):
        dax, day = a1[0] - a0[0], a1[1] - a0[1]
        dbx, dby = b1[0] - b0[0], b1[1] - b0[1]
        denom = dax * dby - day * dbx
        if abs(denom) < 1e-6:
            return a1
        t = ((b0[0] - a0[0]) * dby - (b0[1] - a0[1]) * dbx) / denom
        return (a0[0] + dax * t, a0[1] + day * t)

    def _extend_to_y(p0, p1, y_target):
        dy = p1[1] - p0[1]
        if abs(dy) < 1e-6:
            return p0
        t = (y_target - p0[1]) / dy
        return (p0[0] + (p1[0] - p0[0]) * t, y_target)

    inner_tip = _intersect(l0, l1, r0, r1)
    cut_y = bot - hw - r * 0.15
    inner_left_top = _extend_to_y(l0, l1, cut_y)
    inner_right_top = _extend_to_y(r0, r1, cut_y)
    idraw.polygon([inner_left_top, inner_tip, inner_right_top], fill=255)

    ring_mask = ImageChops.subtract(outer, inner)
    layer = Image.new("RGBA", (S, S), color)
    canvas.paste(layer, (0, 0), ring_mask)


def _rounded_bar(draw, cx, cy, bw, bh, color):
    """Draw a vertical or horizontal capsule bar centred at (cx, cy)."""
    r = min(bw, bh) / 2.0
    draw.rounded_rectangle(
        (cx - bw / 2.0, cy - bh / 2.0, cx + bw / 2.0, cy + bh / 2.0),
        radius=r,
        fill=color,
    )


def render_app_icon(size=256):
    """Render the Concept C WhisperTrad app icon at ``size`` x ``size`` RGBA."""
    from PIL import Image, ImageDraw, ImageFilter

    # Small icons get extra stroke weight & tighter bubble padding so the
    # speech bubble, soundwave bars, and text lines stay distinct at 16-24 px.
    small = size <= 24
    medium = 24 < size <= 48
    ss = 8 if size <= 64 else 4
    S = size * ss

    # Outer Windows 11 squircle margin
    margin = int(round(S * (0.04 if small else 0.07)))
    radius = int(round((S - 2 * margin) * 0.24))

    # 1. Deep navy vertical gradient clipped to squircle
    bg = _vertical_gradient(S, BG_TOP, BG_BOTTOM)

    # Subtle cyan radial glow behind the speech bubble
    glow = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    gd = ImageDraw.Draw(glow)
    glow_r = S * 0.30
    gd.ellipse(
        (S * 0.48 - glow_r, S * 0.47 - glow_r,
         S * 0.48 + glow_r, S * 0.47 + glow_r),
        fill=(CYAN[0], CYAN[1], CYAN[2], 78),
    )
    glow = glow.filter(ImageFilter.GaussianBlur(radius=S * 0.14))
    bg = Image.alpha_composite(bg, glow)

    # Thin crisp edge highlight (stronger at top, softer at bottom)
    border_grad = _vertical_gradient(S, BORDER_TOP, BORDER_BOTTOM)
    outer_mask = _squircle_mask(S, margin, radius)
    border_px = max(ss, int(round(S * (0.020 if small else 0.015))))
    inner_mask = _squircle_mask(
        S, margin + border_px, max(1, radius - border_px))
    border_layer = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    border_layer.paste(border_grad, (0, 0), outer_mask)
    inner_bg = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    inner_bg.paste(bg, (0, 0), inner_mask)

    canvas = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    canvas.paste(border_layer, (0, 0), outer_mask)
    canvas = Image.alpha_composite(canvas, inner_bg)

    # 2. Speech bubble emblem (Concept C)
    draw = ImageDraw.Draw(canvas)
    inner_span = S - 2 * margin
    cx = S * 0.50
    cy = S * (0.450 if not small else 0.455)
    if small:
        bw = inner_span * 0.80
        bh = inner_span * 0.58
        stroke = inner_span * 0.082
    elif medium:
        bw = inner_span * 0.75
        bh = inner_span * 0.53
        stroke = inner_span * 0.068
    else:
        bw = inner_span * 0.70
        bh = inner_span * 0.49
        stroke = inner_span * 0.060

    _draw_speech_bubble(canvas, cx, cy, bw, bh, stroke, OFF_WHITE + (255,))
    draw = ImageDraw.Draw(canvas)

    # Soft cyan bloom behind soundwave bars (adds depth on larger sizes only;
    # at <= 48 px it blurs the gaps between the 3 bars).
    if size > 48:
        bar_glow = Image.new("RGBA", (S, S), (0, 0, 0, 0))
        bgd = ImageDraw.Draw(bar_glow)
        wave_cx = cx - bw * 0.21
        bar_w = bw * 0.052
        bar_step = bw * 0.105
        for idx, frac in enumerate((0.20, 0.44, 0.26)):
            bx = wave_cx + (idx - 1) * bar_step
            _rounded_bar(bgd, bx, cy, bar_w * 1.35, bh * frac * 1.04,
                         CYAN + (110,))
        bar_glow = bar_glow.filter(ImageFilter.GaussianBlur(radius=S * 0.020))
        canvas = Image.alpha_composite(canvas, bar_glow)
        draw = ImageDraw.Draw(canvas)

    # Left: 3 vertical rounded cyan soundwave bars (short, tall, medium)
    if small:
        wave_cx = cx - bw * 0.21
        bar_w = bw * 0.068
        bar_step = bw * 0.145
        bar_fracs = (0.26, 0.52, 0.34)
        line_x0 = cx + bw * 0.065
        line_h = bh * 0.130
        line_gap = bh * 0.255
        line_lens = (bw * 0.27, bw * 0.19)
    elif medium:
        wave_cx = cx - bw * 0.21
        bar_w = bw * 0.058
        bar_step = bw * 0.122
        bar_fracs = (0.24, 0.48, 0.30)
        line_x0 = cx + bw * 0.060
        line_h = bh * 0.115
        line_gap = bh * 0.235
        line_lens = (bw * 0.275, bw * 0.195)
    else:
        wave_cx = cx - bw * 0.208
        bar_w = bw * 0.056
        bar_step = bw * 0.105
        bar_fracs = (0.22, 0.46, 0.28)
        line_x0 = cx + bw * 0.055
        line_h = bh * 0.102
        line_gap = bh * 0.218
        line_lens = (bw * 0.280, bw * 0.200)

    for idx, frac in enumerate(bar_fracs):
        bx = wave_cx + (idx - 1) * bar_step
        _rounded_bar(draw, bx, cy, bar_w, bh * frac, CYAN + (255,))

    # Right: 2 horizontal rounded off-white text lines (left-aligned)
    for idx, length in enumerate(line_lens):
        ly = cy + (idx - 0.5) * line_gap
        _rounded_bar(draw, line_x0 + length / 2.0, ly, length, line_h,
                     OFF_WHITE + (255,))

    return canvas.resize((size, size), Image.LANCZOS)


def render_tray_icon(state="idle", size=64, light_taskbar=False):
    """Render a transparent-background minimalist mic icon for the system tray.

    ``state`` is one of ``idle``, ``recording``, ``processing``, ``locked``,
    ``error``, ``paused``. Matches the colour grammar in ``bubble.py``.
    """
    from PIL import Image, ImageDraw, ImageFilter

    key = "idle_light" if (state == "idle" and light_taskbar) else state
    color = TRAY_COLORS.get(key, TRAY_COLORS["idle"])

    ss = 4 if size >= 32 else 8
    S = size * ss
    canvas = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    stroke = S * 0.088
    cx = S * 0.50

    # Capsule head (outlined in idle/paused/processing/locked, softly filled in
    # recording so active dictation jumps out immediately at 16 px).
    cap_w = S * 0.34
    cap_h = S * 0.52
    cap_top = S * 0.10
    cap_bot = cap_top + cap_h
    cap_box = (cx - cap_w / 2.0, cap_top, cx + cap_w / 2.0, cap_bot)
    cap_r = cap_w / 2.0

    if state in ("recording", "locked", "error"):
        glow = Image.new("RGBA", (S, S), (0, 0, 0, 0))
        gd = ImageDraw.Draw(glow)
        gd.rounded_rectangle(cap_box, radius=cap_r, fill=color + (135,))
        glow = glow.filter(ImageFilter.GaussianBlur(radius=S * 0.09))
        canvas = Image.alpha_composite(canvas, glow)

    draw = ImageDraw.Draw(canvas)
    fill_inside = color + (255,) if state == "recording" else None
    draw.rounded_rectangle(
        cap_box,
        radius=cap_r,
        fill=fill_inside,
        outline=color + (255,),
        width=int(round(stroke)),
    )

    # U-cradle arc around lower half of capsule
    arc_r = S * 0.275
    arc_cy = cap_bot - cap_r * 0.90
    arc_pts = _arc_points(cx, arc_cy, arc_r, 8, 172, steps=36)
    _draw_thick_polyline(draw, arc_pts, stroke, color + (255,))

    # Stem and foot
    stem_top = arc_cy + arc_r - stroke * 0.2
    stem_bot = S * 0.88
    _draw_thick_polyline(draw, [(cx, stem_top), (cx, stem_bot)],
                         stroke, color + (255,))
    foot_hw = S * 0.165
    _draw_thick_polyline(draw, [(cx - foot_hw, stem_bot), (cx + foot_hw, stem_bot)],
                         stroke, color + (255,))

    # Paused state: crisp diagonal slash with transparent knockout gap
    if state == "paused":
        slash_p0 = (S * 0.14, S * 0.15)
        slash_p1 = (S * 0.86, S * 0.82)
        erase = Image.new("L", (S, S), 255)
        ed = ImageDraw.Draw(erase)
        _draw_thick_polyline(ed, [slash_p0, slash_p1], stroke * 2.2, 0)
        r, g, b, a = canvas.split()
        from PIL import ImageChops
        a = ImageChops.multiply(a, erase)
        canvas = Image.merge("RGBA", (r, g, b, a))
        draw = ImageDraw.Draw(canvas)
        _draw_thick_polyline(draw, [slash_p0, slash_p1],
                             stroke * 0.95, color + (255,))

    return canvas.resize((size, size), Image.LANCZOS)


def generate_ico(out_path=DEFAULT_ICO_PATH, sizes=ICO_SIZES):
    """Write a multi-size RGBA ``.ico`` file for Windows exe/window chrome."""
    parent = os.path.dirname(os.path.abspath(out_path))
    if parent:
        os.makedirs(parent, exist_ok=True)
    # Pillow embeds each requested size; pass the largest image as master and
    # supply explicit per-size renders via append_images so small-size stroke
    # tuning actually lands in the 16/20/24 px layers.
    ordered = sorted(set(sizes), reverse=True)
    frames = [render_app_icon(sz) for sz in ordered]
    frames[0].save(
        out_path,
        format="ICO",
        sizes=[(sz, sz) for sz in ordered],
        append_images=frames[1:],
    )
    return out_path


if __name__ == "__main__":
    dest = sys.argv[1] if len(sys.argv) > 1 else DEFAULT_ICO_PATH
    path = generate_ico(dest)
    print("wrote %s (%d bytes)" % (path, os.path.getsize(path)))

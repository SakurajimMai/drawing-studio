"""Pure-Pillow C-accelerated manga halftone screentone filter, speech bubbles, and page/webtoon compositor."""
from __future__ import annotations

import functools
import io
import math
from pathlib import Path
import subprocess

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont, ImageOps

from .blueprints import MAX_CANVAS_DIM, MAX_WEBTOON_HEIGHT, MIN_CANVAS_DIM

_FONT_CANDIDATES = (
    '/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc',
    '/usr/share/fonts/opentype/noto/NotoSansCJK-Medium.ttc',
    '/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc',
    '/usr/share/fonts/noto-cjk/NotoSansCJK-Regular.ttc',
    '/usr/share/fonts/truetype/wqy/wqy-microhei.ttc',
    '/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc',
    '/usr/share/fonts/truetype/droid/DroidSansFallbackFull.ttf',
    '/usr/share/fonts/truetype/arphic/uming.ttc',
    '/system/fonts/NotoSansCJK-Regular.ttc',
    '/system/fonts/NotoSansSC-Regular.otf',
    '/system/fonts/DroidSansFallback.ttf',
    '/System/Library/Fonts/PingFang.ttc',
    '/System/Library/Fonts/Hiragino Sans GB.ttc',
    '/System/Library/Fonts/STHeiti Light.ttc',
    'C:/Windows/Fonts/msyh.ttc',
    'C:/Windows/Fonts/simhei.ttf',
    'C:/Windows/Fonts/YuGothR.ttc',
)

_LATIN_FALLBACK_FONTS = (
    '/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf',
    '/usr/share/fonts/TTF/DejaVuSans.ttf',
)


@functools.lru_cache(maxsize=1)
def _discover_fontconfig_cjk() -> str | None:
    for query in ('sans-serif:lang=zh', 'sans-serif:lang=ja'):
        try:
            proc = subprocess.run(
                ['fc-match', '-f', '%{file}', query],
                capture_output=True,
                text=True,
                timeout=2.0,
                check=False,
            )
            candidate = (proc.stdout or '').strip()
            if candidate and Path(candidate).is_file():
                low = Path(candidate).name.lower()
                if 'dejavu' not in low and 'liberation' not in low:
                    return candidate
        except Exception:
            continue
    return None


@functools.lru_cache(maxsize=32)
def _load_font(size: int):
    px = max(12, min(120, int(size)))
    fc_cjk = _discover_fontconfig_cjk()
    search_order = (
        *(_FONT_CANDIDATES[:7]),
        *([fc_cjk] if fc_cjk else []),
        *(_FONT_CANDIDATES[7:]),
        *_LATIN_FALLBACK_FONTS,
    )
    for candidate in search_order:
        try:
            if candidate and Path(candidate).is_file():
                return ImageFont.truetype(candidate, px)
        except Exception:
            continue
    try:
        return ImageFont.load_default(size=px)
    except TypeError:
        return ImageFont.load_default()


# 8x8 45-degree clustered-dot halftone threshold matrix (values 48..228)
_HALFTONE_8X8 = bytes([
    196, 172, 132, 156, 204, 220, 228, 212,
    164,  96,  64, 108, 180, 216, 224, 200,
    124,  56,  48,  76, 144, 188, 192, 168,
    148,  88,  72, 116, 160, 176, 152, 136,
    204, 180, 144, 160, 196, 172, 132, 156,
    220, 216, 188, 176, 164,  96,  64, 108,
    228, 224, 192, 152, 124,  56,  48,  76,
    212, 200, 168, 136, 148,  88,  72, 116,
])


def _build_tiled_halftone(width: int, height: int, dot_scale: int = 1) -> Image.Image:
    tile = Image.frombytes('L', (8, 8), _HALFTONE_8X8)
    if dot_scale > 1:
        nearest = getattr(getattr(Image, 'Resampling', Image), 'NEAREST', 0)
        tile = tile.resize((8 * dot_scale, 8 * dot_scale), nearest)
    tw, th = tile.size
    canvas = Image.new('L', (max(width, tw), max(height, th)))
    canvas.paste(tile, (0, 0))
    cur_w, cur_h = tw, th
    while cur_w < width:
        strip = canvas.crop((0, 0, cur_w, cur_h))
        canvas.paste(strip, (cur_w, 0))
        cur_w *= 2
    while cur_h < height:
        strip = canvas.crop((0, 0, width, cur_h))
        canvas.paste(strip, (0, cur_h))
        cur_h *= 2
    return canvas.crop((0, 0, width, height))


def apply_manga_tone(image: Image.Image, tone_mode: str = 'color') -> Image.Image:
    mode = str(tone_mode or 'color').strip().lower()
    rgb = image.convert('RGB')
    if mode == 'color':
        return rgb

    gray = ImageOps.autocontrast(rgb.convert('L'), cutoff=2)
    if mode == 'manga_ink':
        lut = [
            0 if i < 42 else 255 if i > 230 else int(max(0, min(255, round(((i - 42) / 188.0) ** 0.88 * 255))))
            for i in range(256)
        ]
        sharpened = gray.filter(ImageFilter.SHARPEN).point(lut)
        return sharpened.convert('RGB')

    if mode == 'screentone':
        w, h = gray.size
        dot_scale = 2 if min(w, h) >= 900 else 1
        threshold = _build_tiled_halftone(w, h, dot_scale=dot_scale)
        diff = ImageChops.subtract(gray, threshold)
        dots = diff.point([0] + [255] * 255)
        sharp_gray = gray.filter(ImageFilter.SHARPEN)
        highlight_mask = sharp_gray.point([0 if i < 228 else 255 for i in range(256)])
        ink_mask = sharp_gray.point([255 if i < 62 else 0 for i in range(256)])
        white = Image.new('L', (w, h), 255)
        black = Image.new('L', (w, h), 0)
        toned = Image.composite(white, dots, highlight_mask)
        toned = Image.composite(black, toned, ink_mask)
        return toned.convert('RGB')

    return rgb


def _wrap_bubble_text(text: str, max_chars_per_line: int = 11) -> list[str]:
    clean = str(text or '').strip()
    if not clean:
        return []
    lines = []
    for para in clean.splitlines():
        p = para.strip()
        if not p:
            continue
        buf = ''
        weight = 0.0
        for ch in p:
            w = 0.55 if ord(ch) < 128 else 1.0
            if weight + w > max_chars_per_line and buf:
                lines.append(buf)
                buf = ch
                weight = w
            else:
                buf += ch
                weight += w
        if buf:
            lines.append(buf)
    return lines[:6]


def _draw_speech_bubble(draw: ImageDraw.ImageDraw, panel_rect: tuple[int, int, int, int], bubble: dict) -> None:
    text = str(bubble.get('text') or '').strip()
    if not text:
        return
    px1, py1, px2, py2 = panel_rect
    pw = max(80, px2 - px1)
    ph = max(80, py2 - py1)
    style = str(bubble.get('style') or 'speech').strip().lower()

    font_size = max(15, min(32, int(round(min(pw, ph) * 0.055))))
    if bubble.get('font_size') is not None:
        font_size = max(12, min(48, int(bubble['font_size'])))
    font = _load_font(font_size)
    max_units = max(6, min(16, int(pw / (font_size * 1.15)) - 2))
    lines = _wrap_bubble_text(text, max_chars_per_line=max_units)
    if not lines:
        return

    line_widths = []
    line_h = int(round(font_size * 1.34))
    for ln in lines:
        try:
            bbox = draw.textbbox((0, 0), ln, font=font)
            line_widths.append(max(10, bbox[2] - bbox[0]))
        except Exception:
            line_widths.append(len(ln) * font_size)

    pad_x = int(round(font_size * 0.95))
    pad_y = int(round(font_size * 0.72))
    bw = min(pw - 16, max(line_widths) + pad_x * 2)
    bh = min(ph - 16, len(lines) * line_h + pad_y * 2)

    try:
        rx = max(0.08, min(0.92, float(bubble.get('rx', 0.72))))
        ry = max(0.08, min(0.92, float(bubble.get('ry', 0.20))))
    except (TypeError, ValueError):
        rx, ry = 0.72, 0.20

    cx = int(round(px1 + rx * pw))
    cy = int(round(py1 + ry * ph))
    bx1 = max(px1 + 8, min(px2 - 8 - bw, cx - bw // 2))
    by1 = max(py1 + 8, min(py2 - 8 - bh, cy - bh // 2))
    bx2 = bx1 + bw
    by2 = by1 + bh
    bcx = (bx1 + bx2) // 2
    bcy = (by1 + by2) // 2

    stroke_w = max(2, int(round(font_size * 0.11)))

    if style == 'narration':
        draw.rectangle([bx1, by1, bx2, by2], fill=(255, 255, 255), outline=(18, 18, 22), width=stroke_w)
        inset = stroke_w + 3
        if bx2 - bx1 > inset * 3 and by2 - by1 > inset * 3:
            draw.rectangle([bx1 + inset, by1 + inset, bx2 - inset, by2 - inset], outline=(18, 18, 22), width=1)
    elif style == 'shout':
        spikes = 16
        pts = []
        rx_outer = bw * 0.58
        ry_outer = bh * 0.62
        for k in range(spikes * 2):
            ang = (math.pi * k) / spikes
            scale = 1.08 if k % 2 == 0 else 0.84
            pts.append((
                int(round(bcx + math.cos(ang) * rx_outer * scale)),
                int(round(bcy + math.sin(ang) * ry_outer * scale)),
            ))
        draw.polygon(pts, fill=(255, 255, 255), outline=(18, 18, 22))
        draw.line(pts + [pts[0]], fill=(18, 18, 22), width=stroke_w + 1)
    elif style == 'thought':
        draw.rounded_rectangle(
            [bx1, by1, bx2, by2],
            radius=max(18, min(bw, bh) // 2),
            fill=(255, 255, 255),
            outline=(18, 18, 22),
            width=stroke_w,
        )
        dot_y = min(py2 - 10, by2 + 8)
        draw.ellipse(
            [bcx - 6, dot_y - 5, bcx + 6, dot_y + 5],
            fill=(255, 255, 255),
            outline=(18, 18, 22),
            width=max(1, stroke_w - 1),
        )
        dot2_y = min(py2 - 5, dot_y + 11)
        draw.ellipse(
            [bcx - 12, dot2_y - 3, bcx - 5, dot2_y + 3],
            fill=(255, 255, 255),
            outline=(18, 18, 22),
            width=max(1, stroke_w - 1),
        )
    else:
        radius = max(14, min(28, min(bw, bh) // 3))
        tail_tip_x = bcx - int(bw * 0.14) if rx >= 0.5 else bcx + int(bw * 0.14)
        tail_tip_y = min(py2 - 6, by2 + int(round(font_size * 0.78)))
        tail_poly = [
            (bcx - 8, by2 - 2),
            (bcx + 8, by2 - 2),
            (tail_tip_x, tail_tip_y),
        ]
        draw.rounded_rectangle(
            [bx1, by1, bx2, by2],
            radius=radius,
            fill=(255, 255, 255),
            outline=(18, 18, 22),
            width=stroke_w,
        )
        if tail_tip_y > by2 + 3:
            draw.polygon(tail_poly, fill=(255, 255, 255))
            draw.line([tail_poly[0], tail_poly[2], tail_poly[1]], fill=(18, 18, 22), width=stroke_w)

    text_top = bcy - (len(lines) * line_h) // 2
    for idx, (ln, lw) in enumerate(zip(lines, line_widths)):
        tx = bcx - lw // 2
        ty = text_top + idx * line_h
        draw.text((tx, ty), ln, fill=(16, 18, 22), font=font)


def _parse_hex_color(value: str, fallback=(255, 255, 255)) -> tuple[int, int, int]:
    raw = str(value or '').strip().lstrip('#')
    if len(raw) == 6 and all(c in '0123456789abcdefABCDEF' for c in raw):
        return (int(raw[0:2], 16), int(raw[2:4], 16), int(raw[4:6], 16))
    return fallback


def render_composed_page_bytes(
    panel_pil_images: list[Image.Image | None],
    *,
    template: dict,
    canvas_width: int | None = None,
    canvas_height: int | None = None,
    margin: int = 36,
    gutter: int = 20,
    border_width: int = 4,
    background: str = '#ffffff',
    tone_mode: str = 'color',
    bubbles: list[dict] | None = None,
    page_footer: str = '',
) -> bytes:
    cw = max(MIN_CANVAS_DIM, min(MAX_CANVAS_DIM, int(canvas_width or template.get('canvas_width') or 1200)))
    ch = max(MIN_CANVAS_DIM, min(MAX_CANVAS_DIM, int(canvas_height or template.get('canvas_height') or 1700)))
    margin = max(0, min(160, int(margin)))
    gutter = max(0, min(100, int(gutter)))
    border_width = max(0, min(16, int(border_width)))
    bg_rgb = _parse_hex_color(background, (255, 255, 255))
    is_dark_bg = (bg_rgb[0] * 0.299 + bg_rgb[1] * 0.587 + bg_rgb[2] * 0.114) < 90
    border_rgb = (240, 242, 245) if is_dark_bg else (18, 18, 22)

    footer_space = 42 if str(page_footer or '').strip() else 0
    inner_w = max(120, cw - margin * 2)
    inner_h = max(120, ch - margin * 2 - footer_space)

    page = Image.new('RGB', (cw, ch), bg_rgb)
    draw = ImageDraw.Draw(page)
    lanczos = getattr(getattr(Image, 'Resampling', Image), 'LANCZOS', Image.BICUBIC)

    panels_spec = template.get('panels') or [{'label': 'Panel 1', 'box': [0.0, 0.0, 1.0, 1.0]}]
    half_g = gutter // 2
    panel_rects = []

    for idx, p_spec in enumerate(panels_spec):
        rx1, ry1, rx2, ry2 = [float(v) for v in p_spec['box']]
        x1 = margin + int(round(rx1 * inner_w)) + (half_g if rx1 > 0.001 else 0)
        y1 = margin + int(round(ry1 * inner_h)) + (half_g if ry1 > 0.001 else 0)
        x2 = margin + int(round(rx2 * inner_w)) - (half_g if rx2 < 0.999 else 0)
        y2 = margin + int(round(ry2 * inner_h)) - (half_g if ry2 < 0.999 else 0)
        pw = max(32, x2 - x1)
        ph = max(32, y2 - y1)
        x2, y2 = x1 + pw, y1 + ph
        panel_rects.append((x1, y1, x2, y2))

        src_img = panel_pil_images[idx] if idx < len(panel_pil_images) else None
        if src_img is not None:
            fitted = ImageOps.fit(src_img.convert('RGB'), (pw, ph), method=lanczos,
                                  centering=p_spec.get('centering', (0.5, 0.38)))
            fitted = apply_manga_tone(fitted, tone_mode)
            page.paste(fitted, (x1, y1))
        else:
            placeholder_bg = (34, 38, 46) if is_dark_bg else (244, 245, 248)
            draw.rectangle([x1, y1, x2, y2], fill=placeholder_bg)
            lbl = str(p_spec.get('label') or f'第 {idx + 1} 格')
            fnt = _load_font(22)
            draw.text((x1 + 18, y1 + 18), lbl, fill=(140, 146, 158), font=fnt)

        if border_width > 0:
            draw.rectangle([x1, y1, x2, y2], outline=border_rgb, width=border_width)

    reading_order = str(template.get('reading_order') or 'rtl').lower()
    default_rx = 0.76 if reading_order == 'rtl' else 0.24
    for b in bubbles or []:
        if not isinstance(b, dict) or not str(b.get('text') or '').strip():
            continue
        try:
            p_idx = int(b.get('panel_index', 0))
        except (TypeError, ValueError):
            continue
        if 0 <= p_idx < len(panel_rects):
            b_copy = {'rx': default_rx, 'ry': 0.20, **b}
            _draw_speech_bubble(draw, panel_rects[p_idx], b_copy)

    if footer_space:
        f_font = _load_font(18)
        f_text = str(page_footer).strip()[:60]
        try:
            fb = draw.textbbox((0, 0), f_text, font=f_font)
            fw = fb[2] - fb[0]
        except Exception:
            fw = len(f_text) * 14
        draw.text(((cw - fw) // 2, ch - margin - 26), f_text, fill=(120, 124, 132), font=f_font)

    out = io.BytesIO()
    page.save(out, format='PNG', optimize=True)
    return out.getvalue()


def render_webtoon_strip_bytes(
    paths: list[Path],
    *,
    target_width: int = 960,
    gap: int = 0,
    background: str = '#ffffff',
    tone_mode: str = 'color',
) -> bytes:
    tw = max(480, min(1600, int(target_width or 960)))
    gap = max(0, min(160, int(gap or 0)))
    bg_rgb = _parse_hex_color(background, (255, 255, 255))
    lanczos = getattr(getattr(Image, 'Resampling', Image), 'LANCZOS', Image.BICUBIC)

    resized = []
    total_h = 0
    for p in paths:
        with Image.open(p) as im:
            rgb = apply_manga_tone(im.convert('RGB'), tone_mode)
            ow, oh = rgb.size
            nh = max(64, int(round(oh * (tw / max(1, ow)))))
            if total_h + nh + (gap if resized else 0) > MAX_WEBTOON_HEIGHT:
                if not resized:
                    nh = MAX_WEBTOON_HEIGHT
                else:
                    break
            total_h += nh + (gap if resized else 0)
            resized.append(rgb.resize((tw, nh), lanczos))

    if not resized:
        raise ValueError('没有可拼接的有效图片')

    strip = Image.new('RGB', (tw, total_h), bg_rgb)
    y = 0
    for im in resized:
        strip.paste(im, (0, y))
        y += im.size[1] + gap

    out = io.BytesIO()
    strip.save(out, format='PNG', optimize=True)
    return out.getvalue()


def resolve_compose_template(body: dict, page_templates: list[dict]) -> dict:
    """Resolve either a registered page template or an ad-hoc validated `panels` layout."""
    template_id = str(body.get('template_id') or 'manga-rtl-4').strip()
    template = next((t for t in page_templates if t['id'] == template_id), None)
    custom_panels = body.get('panels')
    if isinstance(custom_panels, list) and custom_panels:
        if len(custom_panels) > 12:
            raise ValueError('单页最多支持 12 个分格')
        validated_panels = []
        for idx, cp in enumerate(custom_panels):
            if not isinstance(cp, dict) or not isinstance(cp.get('box'), (list, tuple)) or len(cp['box']) != 4:
                raise ValueError(f'第 {idx + 1} 个自定义分格 box 无效')
            try:
                bx1, by1, bx2, by2 = [float(v) for v in cp['box']]
            except (TypeError, ValueError) as exc:
                raise ValueError(f'第 {idx + 1} 个自定义分格 box 须为数字') from exc
            if not (0.0 <= bx1 < bx2 <= 1.0 and 0.0 <= by1 < by2 <= 1.0):
                raise ValueError(f'第 {idx + 1} 个自定义分格 box 须在 [0, 1] 归一化区间内')
            try:
                center = (float(cp.get('cropX', 50))/100, float(cp.get('cropY', 38))/100)
            except (ValueError, TypeError) as exc:
                raise ValueError('裁切焦点须为数字') from exc
            if not all(0 <= n <= 1 for n in center):
                raise ValueError('裁切焦点超出范围')
            validated_panels.append({'label': str(cp.get('label') or f'第 {idx + 1} 格'),
                                     'box': [bx1, by1, bx2, by2], 'centering': center})
        try:
            custom_cw = int(body.get('canvas_width') or 1200)
            custom_ch = int(body.get('canvas_height') or 1700)
        except (TypeError, ValueError) as exc:
            raise ValueError('画布宽高须为整数') from exc
        return {
            'id': 'custom',
            'name': '自定义漫画分格',
            'canvas_width': custom_cw,
            'canvas_height': custom_ch,
            'reading_order': str(body.get('reading_order') or 'rtl'),
            'panels': validated_panels,
        }
    if template is None:
        raise ValueError(f'未知的拼版模板：{template_id}')
    return {
        **template,
        'reading_order': str(body.get('reading_order') or template.get('reading_order') or 'rtl'),
    }


def compose_page_from_paths(paths: list[Path | None], *, template: dict, body: dict, tone_mode: str) -> bytes:
    """Open local image files safely, render composed manga page PNG bytes, and close handles."""
    opened = []
    try:
        for p in paths:
            if p is None:
                opened.append(None)
            else:
                im = Image.open(p)
                im.load()
                opened.append(im)
        raw_margin, raw_gutter, raw_border = body.get('margin'), body.get('gutter'), body.get('border_width')
        return render_composed_page_bytes(
            opened,
            template=template,
            canvas_width=body.get('canvas_width'),
            canvas_height=body.get('canvas_height'),
            margin=36 if raw_margin is None else int(raw_margin),
            gutter=20 if raw_gutter is None else int(raw_gutter),
            border_width=4 if raw_border is None else int(raw_border),
            background=str(body.get('background') or '#ffffff'),
            tone_mode=tone_mode,
            bubbles=body.get('bubbles') if isinstance(body.get('bubbles'), list) else [],
            page_footer=str(body.get('page_footer') or ''),
        )
    finally:
        for im in opened:
            if im is not None:
                try:
                    im.close()
                except Exception:
                    pass

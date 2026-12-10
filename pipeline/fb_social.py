"""Facebook Page social card renderer & publisher (local Windows + cloud Linux).

Completely independent from Claude's video pipeline (fb_post.py / publish_all.py).
Uses Pillow for rich backgrounds/compositing and FFmpeg libass (Kanit, Spacing=0)
for crisp Thai typography without vowel/tone mark breakage.

Subcommands:
  python pipeline/fb_social.py render <plan.json>
  python pipeline/fb_social.py preview <plan.json>
  python pipeline/fb_social.py post <plan.json> [--id <post_id> | --all] [--go]
  python pipeline/fb_social.py list-scheduled
"""
from __future__ import annotations

import argparse
import json
import math
import mimetypes
import os
import shutil
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageFont

SCRIPT_DIR = Path(__file__).resolve().parent
ROOT = SCRIPT_DIR.parent
TH = timezone(timedelta(hours=7))
VER = os.getenv("FB_GRAPH_VERSION", "v27.0")
GRAPH = f"https://graph.facebook.com/{VER}"

# Team default colors (RGB) for badges & accent bars
TEAM_COLORS: dict[str, tuple[int, int, int]] = {
    "CHE": (3, 70, 148),
    "LIV": (200, 16, 46),
    "MUN": (218, 41, 28),
    "ARS": (239, 1, 7),
    "MCI": (108, 171, 221),
    "TOT": (19, 34, 87),
    "COV": (67, 161, 213),
    "BRE": (210, 0, 16),
    "NEW": (36, 31, 32),
    "AVL": (103, 14, 54),
    "BHA": (0, 87, 184),
    "WHU": (122, 38, 58),
    "EVE": (0, 51, 153),
    "FUL": (24, 24, 24),
    "CRY": (27, 69, 143),
    "LEE": (255, 205, 0),
    "SUN": (235, 23, 43),
    "NFO": (221, 0, 0),
    "BOU": (181, 14, 18),
    "IPS": (58, 100, 163),
    "HUL": (245, 151, 29),
    "BAR": (0, 77, 152),
    "RMA": (214, 168, 52),
    "BAY": (220, 5, 45),
    "PSG": (0, 65, 112),
    "INT": (1, 14, 128),
    "JUV": (24, 24, 28),
    "UDI": (32, 32, 36),
    "ACM": (195, 16, 36),
    "PAR": (232, 184, 32),
    "ATH": (205, 22, 38),
    "ATM": (203, 53, 36),
    "BET": (11, 150, 74),
    "LAZ": (135, 206, 235),
    "ATA": (22, 74, 148),
    "GEN": (180, 22, 42),
    "TOR": (136, 30, 44),
    "OSA": (190, 22, 42),
    "VAL": (235, 120, 24),
    "GET": (0, 89, 153),
    "ELC": (18, 130, 62),
}


def _load_env_if_needed() -> None:
    if os.getenv("FB_PAGE_ID") and os.getenv("FB_PAGE_TOKEN"):
        return
    for env_path in (ROOT / ".env", Path.cwd() / ".env"):
        if env_path.exists():
            try:
                from dotenv import load_dotenv
                load_dotenv(env_path, override=False)
            except ImportError:
                for line in env_path.read_text(encoding="utf-8").splitlines():
                    s = line.strip()
                    if not s or s.startswith("#") or "=" not in s:
                        continue
                    k, v = s.split("=", 1)
                    os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))
            break


def _get_fb_creds() -> tuple[str, str]:
    _load_env_if_needed()
    page_id = os.getenv("FB_PAGE_ID", "").strip()
    token = os.getenv("FB_PAGE_TOKEN", "").strip()
    if not page_id or not token:
        raise RuntimeError("FB_PAGE_ID / FB_PAGE_TOKEN missing (set env vars or F:\\YOUTUBE\\.env)")
    if not page_id.isdigit() or " " in token:
        raise RuntimeError("FB_PAGE_ID / FB_PAGE_TOKEN appear invalid or placeholder")
    return page_id, token


def _find_ffmpeg() -> str:
    ff = shutil.which("ffmpeg")
    if ff:
        return ff
    try:
        sys.path.insert(0, str(SCRIPT_DIR))
        import add_music  # type: ignore
        if Path(add_music.FFMPEG).exists():
            return add_music.FFMPEG
    except Exception:
        pass
    raise RuntimeError("ffmpeg binary not found in PATH or add_music.FFMPEG")


def _find_fonts_dir() -> Path:
    candidates = [
        ROOT / "library" / "fonts",
        SCRIPT_DIR / "fonts",
        Path.cwd() / "fonts",
        Path.cwd() / "library" / "fonts",
    ]
    for p in candidates:
        if p.exists() and any(p.glob("Kanit*.ttf")):
            return p
    raise RuntimeError("Kanit font directory not found")


def _find_editorial_fonts_dir() -> Path:
    candidates = [
        ROOT / "social_posts" / "assets" / "fonts",
        SCRIPT_DIR / "assets" / "fonts",
        SCRIPT_DIR / "fonts",
        Path.cwd() / "assets" / "fonts",
        Path.cwd() / "fonts",
    ]
    for p in candidates:
        if p.exists() and any(p.glob("Prompt*.ttf")):
            return p
    return _find_fonts_dir()


def _find_channel_logo() -> Path | None:
    candidates = [
        ROOT / "social_posts" / "assets" / "channel_icon.png",
        ROOT / "logo" / "final" / "profile-800.png",
        SCRIPT_DIR / "assets" / "channel_icon.png",
        Path.cwd() / "assets" / "channel_icon.png",
        ROOT / "logo" / "football-mee-rueang-logo.png",
        SCRIPT_DIR / "logo" / "football-mee-rueang-logo.png",
        Path.cwd() / "logo" / "football-mee-rueang-logo.png",
        SCRIPT_DIR / "assets" / "football-mee-rueang-logo.png",
    ]
    for p in candidates:
        if p.exists():
            return p
    return None


def _find_club_logo(code: str, base_dir: Path | None = None) -> Path | None:
    if not code:
        return None
    c = code.strip().upper()
    search_dirs = []
    if base_dir:
        search_dirs.extend([base_dir / "assets" / "logos", base_dir.parent / "assets" / "logos"])
    search_dirs.extend([
        ROOT / "social_posts" / "assets" / "logos",
        SCRIPT_DIR / "assets" / "logos",
        Path.cwd() / "assets" / "logos",
        Path.cwd() / "social_posts" / "assets" / "logos",
    ])
    for d in search_dirs:
        for name in (f"{c}.png", f"{c.lower()}.png"):
            p = d / name
            if p.exists():
                return p
    return None


def _resolve_asset(rel_or_abs: str | None, base_dir: Path | None) -> Path | None:
    if not rel_or_abs:
        return None
    p = Path(rel_or_abs)
    if p.is_absolute() and p.exists():
        return p
    for root in [base_dir, base_dir.parent if base_dir else None, ROOT / "social_posts", ROOT, Path.cwd()]:
        if root is not None:
            cand = root / p
            if cand.exists():
                return cand
    return None


# ---------- ASS / Typography helpers ----------

def _ass_color(rgb: tuple[int, int, int], alpha: int = 0) -> str:
    """Convert RGB + ASS alpha (00=opaque, FF=transparent) to &HAABBGGRR."""
    r, g, b = rgb
    return f"&H{alpha:02X}{b:02X}{g:02X}{r:02X}"


def _ass_escape(text: str) -> str:
    s = str(text).replace("{", "｛").replace("}", "｝")
    return s.replace("\r\n", "\n").replace("\n", r"\N")


def _approx_width(text: str, size: int, fonts_dir: Path, font_pref: str = "Prompt") -> float:
    candidates = (
        [f"{font_pref}-Bold.ttf", f"{font_pref}-ExtraBold.ttf", "Prompt-Bold.ttf", "Kanit-Bold.ttf"]
        if font_pref
        else ["Prompt-Bold.ttf", "Kanit-Bold.ttf"]
    )
    font_path = next((fonts_dir / n for n in candidates if (fonts_dir / n).exists()), None)
    if font_path is None:
        font_path = next(fonts_dir.glob("*.ttf"), None)
    if font_path is None:
        return len(text) * size * 0.55
    try:
        return ImageFont.truetype(str(font_path), size).getlength(text) * 0.74
    except Exception:
        return len(text) * size * 0.55


def _fit_size(lines: list[str], base_size: int, max_width: int, fonts_dir: Path, min_size: int = 28) -> int:
    size = base_size
    while size > min_size:
        widest = max((_approx_width(ln, size, fonts_dir) for ln in lines if ln), default=0)
        if widest <= max_width:
            break
        size -= 3
    return size


def _wrap_thai_lines(text: str, size: int, max_width: int, fonts_dir: Path, max_lines: int = 4) -> list[str]:
    """Simple space/punctuation-aware wrapping with fallback character split for long unbroken Thai text."""
    raw_lines = str(text).replace("\r\n", "\n").split("\n")
    out: list[str] = []
    for raw in raw_lines:
        raw = raw.strip()
        if not raw:
            continue
        if _approx_width(raw, size, fonts_dir) <= max_width:
            out.append(raw)
            continue
        words = raw.split(" ")
        cur = ""
        for w in words:
            cand = f"{cur} {w}".strip() if cur else w
            if _approx_width(cand, size, fonts_dir) <= max_width:
                cur = cand
            else:
                if cur:
                    out.append(cur)
                    cur = w
                else:
                    # Break long unspaced Thai string cleanly
                    buf = ""
                    for ch in w:
                        if _approx_width(buf + ch, size, fonts_dir) > max_width and buf:
                            out.append(buf)
                            buf = ch
                        else:
                            buf += ch
                    cur = buf
        if cur:
            out.append(cur)
    return out[:max_lines]


def _run_libass(bg_img: Image.Image, ass_styles: list[str], ass_events: list[str],
                W: int, H: int, out_path: Path, fonts_dir: Path) -> None:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_dir = out_path.parent / f"_tmp_{uuid.uuid4().hex[:8]}"
    tmp_dir.mkdir(parents=True, exist_ok=True)
    try:
        bg_path = tmp_dir / "bg.png"
        ass_path = tmp_dir / "card.ass"
        rendered_path = tmp_dir / "out.png"
        bg_img.convert("RGB").save(bg_path, "PNG")

        header = (
            "[Script Info]\n"
            "ScriptType: v4.00+\n"
            f"PlayResX: {W}\n"
            f"PlayResY: {H}\n"
            "WrapStyle: 2\n\n"
            "[V4+ Styles]\n"
            "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, "
            "Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, "
            "Shadow, Alignment, MarginL, MarginR, MarginV, Encoding\n"
            + "\n".join(ass_styles)
            + "\n\n[Events]\n"
            "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
            + "\n".join(ass_events)
            + "\n"
        )
        ass_path.write_text(header, encoding="utf-8-sig")

        rel_fonts = os.path.relpath(fonts_dir, tmp_dir).replace("\\", "/")
        ffmpeg = _find_ffmpeg()
        cmd = [
            ffmpeg, "-y", "-loglevel", "error",
            "-i", "bg.png",
            "-vf", f"subtitles=card.ass:fontsdir={rel_fonts}",
            "-frames:v", "1",
            "out.png",
        ]
        r = subprocess.run(cmd, cwd=tmp_dir, capture_output=True, text=True, encoding="utf-8", errors="replace")
        if r.returncode != 0:
            raise RuntimeError(f"FFmpeg libass failed: {r.stderr[-800:]}")
        shutil.move(str(rendered_path), str(out_path))
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)


def _style_line(name: str, size: int, color: tuple[int, int, int], align: int = 5,
                outline_color: tuple[int, int, int] = (0, 0, 0), outline: float = 0,
                shadow: float = 0, bold: int = -1, margin_lr: int = 60,
                fontname: str = "Kanit") -> str:
    # Spacing MUST stay 0 so libass does not detach Thai vowels/tone marks
    return (
        f"Style: {name},{fontname},{size},{_ass_color(color)},&H000000FF,"
        f"{_ass_color(outline_color)},&H80000000,{bold},0,0,0,100,100,0,0,1,"
        f"{outline},{shadow},{align},{margin_lr},{margin_lr},0,1"
    )


def _ev(style: str, x: int, y: int, text: str, layer: int = 0) -> str:
    return f"Dialogue: {layer},0:00:00.00,0:00:05.00,{style},,0,0,0,,{{\\pos({x},{y})}}{_ass_escape(text)}"


# ---------- Drawing helpers ----------

def _gradient_bg(W: int, H: int, top_rgb: tuple[int, int, int], bot_rgb: tuple[int, int, int],
                 glow_rgb: tuple[int, int, int] | None = None, glow_center: tuple[float, float] = (0.5, 0.35),
                 stripes: bool = True, grain: float = 4.5, seed: int = 11) -> Image.Image:
    y = np.linspace(0.0, 1.0, H, dtype=np.float32)[:, None]
    x = np.linspace(0.0, 1.0, W, dtype=np.float32)[None, :]
    arr = np.zeros((H, W, 3), dtype=np.float32)
    for c in range(3):
        arr[..., c] = top_rgb[c] * (1.0 - y) + bot_rgb[c] * y

    if glow_rgb is not None:
        gx, gy = glow_center
        dist2 = ((x - gx) * (W / max(W, H))) ** 2 + ((y - gy) * (H / max(W, H))) ** 2
        glow = np.exp(-dist2 * 5.2)[..., None]
        for c in range(3):
            arr[..., c] = arr[..., c] + glow[..., 0] * (glow_rgb[c] - arr[..., c]) * 0.42

    if stripes:
        band = ((np.arange(W)[None, :] // 110) % 2).astype(np.float32)
        arr += (band[..., None] - 0.5) * 6.0

    if grain > 0:
        rng = np.random.default_rng(seed)
        arr += rng.normal(0.0, grain, (H, W, 1)).astype(np.float32)

    rgba = np.dstack([np.clip(arr, 0, 255).astype(np.uint8), np.full((H, W), 255, dtype=np.uint8)])
    return Image.fromarray(rgba, "RGBA")


def _draw_pitch_lines(img: Image.Image, color: tuple[int, int, int, int] = (255, 255, 255, 24),
                      width: int = 4) -> None:
    W, H = img.size
    ov = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(ov)
    pad = 44
    d.rounded_rectangle([pad, pad, W - pad, H - pad], radius=24, outline=color, width=width)
    d.line([(pad, H // 2), (W - pad, H // 2)], fill=color, width=width)
    r = int(min(W, H) * 0.16)
    d.ellipse([W // 2 - r, H // 2 - r, W // 2 + r, H // 2 + r], outline=color, width=width)
    d.ellipse([W // 2 - 8, H // 2 - 8, W // 2 + 8, H // 2 + 8], fill=color)
    img.alpha_composite(ov)


def _rounded_rect_layer(size: tuple[int, int], box: tuple[int, int, int, int], radius: int,
                        fill: tuple[int, int, int, int], outline: tuple[int, int, int, int] | None = None,
                        width: int = 2) -> Image.Image:
    ov = Image.new("RGBA", size, (0, 0, 0, 0))
    d = ImageDraw.Draw(ov)
    d.rounded_rectangle(list(box), radius=radius, fill=fill, outline=outline, width=width)
    return ov


def _paste_club_badge(canvas: Image.Image, cx: int, cy: int, diameter: int, code: str,
                      accent_rgb: tuple[int, int, int], base_dir: Path | None,
                      ass_events: list[str], fallback_style: str) -> None:
    """Draw a high-contrast circular glass emblem + club logo (or crisp fallback code)."""
    # Soft drop shadow
    sh = Image.new("RGBA", (diameter + 40, diameter + 40), (0, 0, 0, 0))
    sd = ImageDraw.Draw(sh)
    sd.ellipse([20, 26, diameter + 20, diameter + 26], fill=(0, 0, 0, 125))
    sh = sh.filter(ImageFilter.GaussianBlur(10))
    canvas.alpha_composite(sh, (cx - diameter // 2 - 20, cy - diameter // 2 - 20))

    logo_path = _find_club_logo(code, base_dir)
    if logo_path is not None:
        # Frosted white circle backing so dark crests (TOT/NEW/CHE) stay crisp on dark cards
        ring = Image.new("RGBA", (diameter, diameter), (0, 0, 0, 0))
        rd = ImageDraw.Draw(ring)
        rd.ellipse([0, 0, diameter - 1, diameter - 1], fill=(246, 248, 252, 242),
                   outline=accent_rgb + (235,), width=7)
        canvas.alpha_composite(ring, (cx - diameter // 2, cy - diameter // 2))
        try:
            crest = Image.open(logo_path).convert("RGBA")
            inner = int(diameter * 0.72)
            crest.thumbnail((inner, inner), Image.Resampling.LANCZOS)
            canvas.alpha_composite(crest, (cx - crest.width // 2, cy - crest.height // 2))
            return
        except Exception:
            pass

    # Fallback colored shield/circle + ASS 3-letter code
    badge = Image.new("RGBA", (diameter, diameter), (0, 0, 0, 0))
    bd = ImageDraw.Draw(badge)
    bd.ellipse([0, 0, diameter - 1, diameter - 1], fill=accent_rgb + (255,),
               outline=(245, 245, 245, 235), width=7)
    bd.ellipse([14, 14, diameter - 15, diameter - 15], outline=(255, 255, 255, 85), width=2)
    canvas.alpha_composite(badge, (cx - diameter // 2, cy - diameter // 2))
    ass_events.append(_ev(fallback_style, cx, cy, (code or "FC").upper(), layer=2))


def _paste_channel_footer(canvas: Image.Image, W: int, H: int, dark_bg: bool = True) -> tuple[int, int]:
    """Composite channel logo at bottom-left/center bar and return (text_x, text_y)."""
    logo_p = _find_channel_logo()
    bar_h = 84
    y0 = H - bar_h - 28
    bar = _rounded_rect_layer(
        (W, H), (44, y0, W - 44, y0 + bar_h), radius=22,
        fill=(12, 16, 24, 175) if dark_bg else (255, 252, 244, 215),
        outline=(255, 255, 255, 32) if dark_bg else (34, 28, 24, 45),
        width=2,
    )
    canvas.alpha_composite(bar)
    tx = 80
    if logo_p is not None:
        try:
            lg = Image.open(logo_p).convert("RGBA")
            lg.thumbnail((60, 60), Image.Resampling.LANCZOS)
            canvas.alpha_composite(lg, (66, y0 + (bar_h - lg.height) // 2))
            tx = 142
        except Exception:
            pass
    return tx, y0 + bar_h // 2


def _cover_crop(img: Image.Image, target_w: int, target_h: int, focus_x: float = 0.5,
                focus_y: float = 0.3, zoom: float = 1.0) -> Image.Image:
    src_w, src_h = img.size
    scale = max(target_w / src_w, target_h / src_h) * max(1.0, zoom)
    nw, nh = int(round(src_w * scale)), int(round(src_h * scale))
    resized = img.resize((nw, nh), Image.Resampling.LANCZOS)
    left = max(0, min(nw - target_w, int((nw - target_w) * focus_x)))
    top = max(0, min(nh - target_h, int((nh - target_h) * focus_y)))
    return resized.crop((left, top, left + target_w, top + target_h))


def _pill_box(canvas: Image.Image, cx: int, cy: int, w: int, h: int,
              fill: tuple[int, int, int, int], outline: tuple[int, int, int, int] | None = None) -> None:
    x0, y0, x1, y1 = cx - w // 2, cy - h // 2, cx + w // 2, cy + h // 2
    canvas.alpha_composite(_rounded_rect_layer(canvas.size, (x0, y0, x1, y1), radius=h // 2,
                                               fill=fill, outline=outline, width=2))


# Brand palette for 4:5 editorial templates
GOLD_RGB = (245, 183, 39)
EMERALD_RGB = (15, 110, 74)
ALERT_RED_RGB = (217, 56, 41)


def _bottom_fade(canvas: Image.Image, start_y: int, solid_y: int,
                 rgb: tuple[int, int, int] = (6, 7, 9), power: float = 1.6) -> None:
    W, H = canvas.size
    fade_h = max(1, H - start_y)
    arr = np.zeros((fade_h, W, 4), dtype=np.uint8)
    arr[..., 0], arr[..., 1], arr[..., 2] = rgb
    ramp_len = max(1, solid_y - start_y)
    alpha = np.ones(fade_h, dtype=np.float32)
    t = np.linspace(0.0, 1.0, ramp_len, dtype=np.float32) ** power
    alpha[:ramp_len] = t
    arr[..., 3] = (alpha[:, None] * 255).astype(np.uint8)
    canvas.alpha_composite(Image.fromarray(arr, "RGBA"), (0, start_y))


def _paste_top_right_logo(canvas: Image.Image, tag: str | None = None, tag_variant: str = "gold",
                          fonts_dir: Path | None = None, events: list[str] | None = None,
                          tag_style: str = "TopTag") -> None:
    W, _ = canvas.size
    box_size = 118
    bx, by = W - 40 - box_size, 34
    ring = Image.new("RGBA", (box_size + 16, box_size + 16), (0, 0, 0, 0))
    rd = ImageDraw.Draw(ring)
    rd.ellipse([4, 8, box_size + 12, box_size + 16], fill=(0, 0, 0, 145))
    ring = ring.filter(ImageFilter.GaussianBlur(5))
    canvas.alpha_composite(ring, (bx - 8, by - 4))

    badge = Image.new("RGBA", (box_size, box_size), (0, 0, 0, 0))
    bd = ImageDraw.Draw(badge)
    bd.ellipse([0, 0, box_size - 1, box_size - 1], fill=(10, 13, 18, 232), outline=GOLD_RGB + (220,), width=3)
    canvas.alpha_composite(badge, (bx, by))

    logo_p = _find_channel_logo()
    if logo_p is not None:
        try:
            lg = Image.open(logo_p).convert("RGBA")
            lg.thumbnail((102, 102), Image.Resampling.LANCZOS)
            canvas.alpha_composite(lg, (bx + (box_size - lg.width) // 2, by + (box_size - lg.height) // 2))
        except Exception:
            pass
    if tag and fonts_dir is not None and events is not None:
        pw = min(220, max(118, int(_approx_width(tag, 26, fonts_dir, "ChakraPetch")) + 42))
        cx = bx + box_size // 2
        cy = by + box_size + 28
        fill = ALERT_RED_RGB + (255,) if tag_variant == "red" else GOLD_RGB + (255,)
        _pill_box(canvas, cx, cy, pw, 42, fill=fill)
        events.append(_ev(tag_style, cx, cy, tag, layer=4))


def _add_editorial_footer(canvas: Image.Image, events: list[str], show_divider: bool = True) -> None:
    W, H = canvas.size
    if show_divider:
        canvas.alpha_composite(_rounded_rect_layer(
            (W, H), (140, H - 100, W - 140, H - 96), radius=2, fill=GOLD_RGB + (235,),
        ))
    events.append(_ev("EdFooter", W // 2, H - 52, "ฟุตบอลมีเรื่อง   ·   YouTube  |  Facebook  |  IG  |  TikTok", layer=4))


def _paste_square_crest(canvas: Image.Image, x: int, y: int, size: int, code: str,
                        accent_rgb: tuple[int, int, int], base_dir: Path | None,
                        events: list[str], fallback_style: str) -> None:
    sh = Image.new("RGBA", (size + 28, size + 28), (0, 0, 0, 0))
    ImageDraw.Draw(sh).rounded_rectangle([14, 18, size + 14, size + 18], radius=24, fill=(0, 0, 0, 150))
    sh = sh.filter(ImageFilter.GaussianBlur(8))
    canvas.alpha_composite(sh, (x - 14, y - 14))

    logo_p = _find_club_logo(code, base_dir)
    if logo_p is not None:
        canvas.alpha_composite(_rounded_rect_layer(
            canvas.size, (x, y, x + size, y + size), radius=22,
            fill=(248, 250, 252, 252), outline=accent_rgb + (240,), width=4,
        ))
        try:
            crest = Image.open(logo_p).convert("RGBA")
            inner = int(size * 0.78)
            crest.thumbnail((inner, inner), Image.Resampling.LANCZOS)
            canvas.alpha_composite(crest, (x + (size - crest.width) // 2, y + (size - crest.height) // 2))
            return
        except Exception:
            pass

    canvas.alpha_composite(_rounded_rect_layer(
        canvas.size, (x, y, x + size, y + size), radius=22,
        fill=accent_rgb + (255,), outline=(245, 245, 245, 240), width=4,
    ))
    events.append(_ev(fallback_style, x + size // 2, y + size // 2, (code or "FC").upper(), layer=4))


def _paste_mini_crest(canvas: Image.Image, cx: int, cy: int, diameter: int, code: str,
                      accent_rgb: tuple[int, int, int], base_dir: Path | None) -> None:
    ring = Image.new("RGBA", (diameter, diameter), (0, 0, 0, 0))
    rd = ImageDraw.Draw(ring)
    logo_p = _find_club_logo(code, base_dir)
    if logo_p is not None:
        rd.ellipse([0, 0, diameter - 1, diameter - 1], fill=(248, 250, 252, 248),
                   outline=accent_rgb + (230,), width=2)
        canvas.alpha_composite(ring, (cx - diameter // 2, cy - diameter // 2))
        try:
            crest = Image.open(logo_p).convert("RGBA")
            inner = int(diameter * 0.76)
            crest.thumbnail((inner, inner), Image.Resampling.LANCZOS)
            canvas.alpha_composite(crest, (cx - crest.width // 2, cy - crest.height // 2))
            return
        except Exception:
            pass
    rd.ellipse([0, 0, diameter - 1, diameter - 1], fill=accent_rgb + (255,), outline=(245, 245, 245, 230), width=2)
    canvas.alpha_composite(ring, (cx - diameter // 2, cy - diameter // 2))


# ---------- 4 Card Templates ----------

def _render_match_preview(spec: dict, out_path: Path, base_dir: Path | None, fonts_dir: Path) -> None:
    W, H = 1080, 1080
    home_code = str(spec.get("home_code", "HOM")).upper()
    away_code = str(spec.get("away_code", "AWY")).upper()
    home_col = tuple(spec.get("home_color") or TEAM_COLORS.get(home_code, (30, 90, 180)))
    away_col = tuple(spec.get("away_color") or TEAM_COLORS.get(away_code, (200, 40, 46)))

    bg = _gradient_bg(W, H, (12, 42, 34), (8, 17, 30), glow_rgb=(32, 130, 92), glow_center=(0.5, 0.42), seed=17)
    photo_p = _resolve_asset(spec.get("photo"), base_dir)
    if photo_p:
        try:
            ph = _cover_crop(Image.open(photo_p).convert("RGBA"), W, H)
            ph.putalpha(60)
            bg.alpha_composite(ph)
        except Exception:
            pass
    _draw_pitch_lines(bg, (255, 255, 255, 20), width=4)

    # Subtle team-color side glows behind logos
    for gx, gcol in ((0.24, home_col), (0.76, away_col)):
        glow = _gradient_bg(W, H, (0, 0, 0), (0, 0, 0), glow_rgb=gcol, glow_center=(gx, 0.43),
                            stripes=False, grain=0)
        g_arr = np.asarray(glow).astype(np.float32)
        alpha = np.clip(g_arr[..., :3].max(axis=-1) * 0.55, 0, 90).astype(np.uint8)
        g_rgba = Image.fromarray(np.dstack([g_arr[..., :3].astype(np.uint8), alpha]), "RGBA")
        bg.alpha_composite(g_rgba)

    # Main translucent center panel
    bg.alpha_composite(_rounded_rect_layer((W, H), (44, 152, W - 44, 690), radius=34,
                                           fill=(10, 18, 30, 165), outline=(255, 255, 255, 38), width=2))
    # Top colored team strips on panel
    bg.alpha_composite(_rounded_rect_layer((W, H), (56, 152, 480, 160), radius=4, fill=home_col + (240,)))
    bg.alpha_composite(_rounded_rect_layer((W, H), (600, 152, W - 56, 160), radius=4, fill=away_col + (240,)))

    # Top league pill + VS pill
    league_txt = f"{spec.get('league', 'บิ๊กแมตช์')}  ·  {spec.get('kickoff', '')}".strip(" ·")
    pill_w = min(W - 100, max(440, int(_approx_width(league_txt, 38, fonts_dir)) + 90))
    _pill_box(bg, W // 2, 88, pill_w, 66, fill=(240, 184, 48, 255))
    _pill_box(bg, W // 2, 365, 114, 114, fill=(208, 42, 42, 255), outline=(255, 240, 210, 230))

    events: list[str] = []
    _paste_club_badge(bg, 275, 365, 250, home_code, home_col, base_dir, events, "Code")
    _paste_club_badge(bg, 805, 365, 250, away_code, away_col, base_dir, events, "Code")

    tx, ty = _paste_channel_footer(bg, W, H, dark_bg=True)

    home_name = spec.get("home_name", home_code)
    away_name = spec.get("away_name", away_code)
    venue = spec.get("venue", "")
    headline = spec.get("headline", f"{home_name} ปะทะ {away_name}")
    hl_lines = _wrap_thai_lines(headline, 58, W - 130, fonts_dir, max_lines=2)
    hl_size = _fit_size(hl_lines, 58, W - 130, fonts_dir, min_size=36)
    team_size = _fit_size([home_name, away_name], 52, 370, fonts_dir, min_size=34)

    styles = [
        _style_line("Pill", 36, (24, 20, 16), align=5, bold=-1),
        _style_line("VS", 48, (255, 255, 255), align=5, bold=-1),
        _style_line("Code", 68, (255, 255, 255), align=5, bold=-1),
        _style_line("Team", team_size, (255, 255, 255), align=5, shadow=2),
        _style_line("Venue", 30, (195, 210, 224), align=5, bold=0),
        _style_line("Head", hl_size, (255, 220, 96), align=5, outline_color=(10, 14, 20), outline=2.5, shadow=2),
        _style_line("Brand", 34, (245, 247, 250), align=4, bold=-1),
        _style_line("SubBrand", 28, (180, 196, 212), align=6, bold=0),
    ]
    events.extend([
        _ev("Pill", W // 2, 88, league_txt, layer=3),
        _ev("VS", W // 2, 365, "VS", layer=3),
        _ev("Team", 275, 545, home_name, layer=3),
        _ev("Team", 805, 545, away_name, layer=3),
    ])
    if venue:
        events.append(_ev("Venue", W // 2, 636, venue, layer=3))

    hl_y0 = 815 if len(hl_lines) == 1 else 780
    for idx, ln in enumerate(hl_lines):
        events.append(_ev("Head", W // 2, hl_y0 + idx * (hl_size + 14), ln, layer=3))

    events.append(_ev("Brand", tx, ty, "ฟุตบอลมีเรื่อง", layer=3))
    events.append(_ev("SubBrand", W - 72, ty, spec.get("footer_tag", "พรีวิวแมตช์"), layer=3))

    _run_libass(bg, styles, events, W, H, out_path, fonts_dir)


def _render_score(spec: dict, out_path: Path, base_dir: Path | None, fonts_dir: Path) -> None:
    W, H = 1080, 1080
    home_code = str(spec.get("home_code", "HOM")).upper()
    away_code = str(spec.get("away_code", "AWY")).upper()
    home_col = tuple(spec.get("home_color") or TEAM_COLORS.get(home_code, (30, 90, 180)))
    away_col = tuple(spec.get("away_color") or TEAM_COLORS.get(away_code, (200, 40, 46)))

    bg = _gradient_bg(W, H, (17, 22, 34), (9, 12, 20), glow_rgb=(36, 70, 118), glow_center=(0.5, 0.30),
                      stripes=True, grain=3.5, seed=29)
    _draw_pitch_lines(bg, (255, 255, 255, 16), width=3)

    # Top team color accent bars
    bg.alpha_composite(_rounded_rect_layer((W, H), (0, 0, W // 2, 14), radius=0, fill=home_col + (255,)))
    bg.alpha_composite(_rounded_rect_layer((W, H), (W // 2, 0, W, 14), radius=0, fill=away_col + (255,)))

    status = spec.get("status", "FULL TIME")
    is_sample = "ตัวอย่าง" in status
    pill_fill = (240, 184, 48, 255) if is_sample else (210, 40, 42, 255)
    pill_txt_col = (24, 20, 16) if is_sample else (255, 255, 255)
    pw = min(W - 100, max(320, int(_approx_width(status, 36, fonts_dir)) + 90))
    _pill_box(bg, W // 2, 76, pw, 60, fill=pill_fill)

    # Scoreboard container
    bg.alpha_composite(_rounded_rect_layer((W, H), (44, 178, W - 44, 575), radius=32,
                                           fill=(20, 27, 42, 225), outline=(255, 255, 255, 42), width=2))
    # Scorers box
    bg.alpha_composite(_rounded_rect_layer((W, H), (44, 598, W - 44, 825), radius=26,
                                           fill=(14, 19, 31, 210), outline=(255, 255, 255, 28), width=2))
    # Center divider in scorers box
    ov = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    ImageDraw.Draw(ov).line([(W // 2, 622), (W // 2, 802)], fill=(255, 255, 255, 36), width=2)
    bg.alpha_composite(ov)

    events: list[str] = []
    _paste_club_badge(bg, 210, 345, 210, home_code, home_col, base_dir, events, "Code")
    _paste_club_badge(bg, 870, 345, 210, away_code, away_col, base_dir, events, "Code")

    tx, ty = _paste_channel_footer(bg, W, H, dark_bg=True)

    home_name = spec.get("home_name", home_code)
    away_name = spec.get("away_name", away_code)
    league = spec.get("league", "พรีเมียร์ลีก")
    hs = spec.get("home_score", "-")
    aws = spec.get("away_score", "-")
    score_str = f"{hs}  -  {aws}"

    team_size = _fit_size([home_name, away_name], 46, 330, fonts_dir, min_size=30)
    home_sc = [str(x) for x in (spec.get("home_scorers") or [])][:4]
    away_sc = [str(x) for x in (spec.get("away_scorers") or [])][:4]
    if not home_sc and not away_sc:
        home_sc = ["—"]
        away_sc = ["—"]

    footer_txt = spec.get("footer_text", "คิดเห็นยังไงกับเกมนี้ คอมเมนต์คุยกัน!")
    ft_lines = _wrap_thai_lines(footer_txt, 42, W - 120, fonts_dir, max_lines=2)
    ft_size = _fit_size(ft_lines, 42, W - 120, fonts_dir, min_size=28)

    styles = [
        _style_line("Pill", 34, pill_txt_col, align=5, bold=-1),
        _style_line("League", 32, (196, 210, 226), align=5, bold=0),
        _style_line("Code", 58, (255, 255, 255), align=5, bold=-1),
        _style_line("Score", 142, (255, 255, 255), align=5, outline_color=(0, 0, 0), outline=3, shadow=3, bold=-1),
        _style_line("Team", team_size, (245, 247, 250), align=5, bold=-1),
        _style_line("ScorerL", 34, (226, 232, 240), align=4, bold=0),
        _style_line("ScorerR", 34, (226, 232, 240), align=6, bold=0),
        _style_line("FooterQ", ft_size, (255, 218, 92), align=5, bold=-1),
        _style_line("Brand", 34, (245, 247, 250), align=4, bold=-1),
        _style_line("SubBrand", 28, (180, 196, 212), align=6, bold=0),
    ]

    events.extend([
        _ev("Pill", W // 2, 76, status, layer=3),
        _ev("League", W // 2, 138, league, layer=3),
        _ev("Score", W // 2, 355, score_str, layer=3),
        _ev("Team", 210, 510, home_name, layer=3),
        _ev("Team", 870, 510, away_name, layer=3),
    ])

    for i, sc in enumerate(home_sc):
        events.append(_ev("ScorerL", 78, 650 + i * 48, sc, layer=3))
    for i, sc in enumerate(away_sc):
        events.append(_ev("ScorerR", W - 78, 650 + i * 48, sc, layer=3))

    fy0 = 892 if len(ft_lines) == 1 else 875
    for i, ln in enumerate(ft_lines):
        events.append(_ev("FooterQ", W // 2, fy0 + i * (ft_size + 8), ln, layer=3))

    events.append(_ev("Brand", tx, ty, "ฟุตบอลมีเรื่อง", layer=3))
    events.append(_ev("SubBrand", W - 72, ty, spec.get("match_date", "ฟุตบอลยุโรป"), layer=3))

    _run_libass(bg, styles, events, W, H, out_path, fonts_dir)


def _render_news(spec: dict, out_path: Path, base_dir: Path | None, fonts_dir: Path) -> None:
    W, H = 1080, 1350
    bg = _gradient_bg(W, H, (18, 24, 38), (10, 14, 22), glow_rgb=(28, 86, 68), glow_center=(0.5, 0.7),
                      stripes=False, grain=3.5, seed=41)
    photo_p = _resolve_asset(spec.get("photo"), base_dir)
    if photo_p:
        try:
            ph_h = 800
            ph = _cover_crop(Image.open(photo_p).convert("RGBA"), W, ph_h)
            bg.paste(ph, (0, 0))
            # Smooth fade from photo into dark editorial lower half
            fade = Image.new("RGBA", (W, 340), (0, 0, 0, 0))
            f_arr = np.zeros((340, W, 4), dtype=np.uint8)
            t = np.linspace(0.0, 1.0, 340)[:, None] ** 1.5
            f_arr[..., 0] = 12
            f_arr[..., 1] = 16
            f_arr[..., 2] = 26
            f_arr[..., 3] = (t * 255).astype(np.uint8)
            fade = Image.fromarray(f_arr, "RGBA")
            bg.alpha_composite(fade, (0, ph_h - 340))
        except Exception:
            _draw_pitch_lines(bg, (255, 255, 255, 18), width=4)
    else:
        _draw_pitch_lines(bg, (255, 255, 255, 22), width=4)

    # Top accent bar + tag pill
    bg.alpha_composite(_rounded_rect_layer((W, H), (0, 0, W, 12), radius=0, fill=(240, 184, 48, 255)))
    tag = spec.get("tag", "ข่าวฟุตบอล")
    pw = min(W - 120, max(240, int(_approx_width(tag, 34, fonts_dir)) + 76))
    _pill_box(bg, 60 + pw // 2, 74, pw, 58, fill=(208, 42, 42, 245))

    # Accent vertical bar beside headline
    bg.alpha_composite(_rounded_rect_layer((W, H), (56, 765, 68, 1085), radius=6, fill=(240, 184, 48, 255)))

    tx, ty = _paste_channel_footer(bg, W, H, dark_bg=True)

    headline = spec.get("headline", "")
    accent_line = spec.get("accent_line", "")
    subtext = spec.get("subtext", "")
    hl_lines = _wrap_thai_lines(headline, 62, W - 150, fonts_dir, max_lines=2)
    ac_lines = _wrap_thai_lines(accent_line, 62, W - 150, fonts_dir, max_lines=2) if accent_line else []
    hl_size = _fit_size(hl_lines + ac_lines, 62, W - 150, fonts_dir, min_size=40)
    sub_lines = _wrap_thai_lines(subtext, 38, W - 150, fonts_dir, max_lines=3) if subtext else []

    styles = [
        _style_line("Tag", 34, (255, 255, 255), align=5, bold=-1),
        _style_line("Head", hl_size, (255, 255, 255), align=4, outline_color=(8, 10, 16), outline=2.0, bold=-1),
        _style_line("Accent", hl_size, (255, 214, 72), align=4, outline_color=(8, 10, 16), outline=2.0, bold=-1),
        _style_line("Sub", 38, (206, 216, 228), align=4, bold=0),
        _style_line("Brand", 34, (245, 247, 250), align=4, bold=-1),
        _style_line("Credit", 26, (172, 186, 202), align=6, bold=0),
    ]
    events = [_ev("Tag", 60 + pw // 2, 74, tag, layer=3)]

    y = 795
    for ln in hl_lines:
        events.append(_ev("Head", 94, y, ln, layer=3))
        y += hl_size + 14
    for ln in ac_lines:
        events.append(_ev("Accent", 94, y, ln, layer=3))
        y += hl_size + 14
    y += 16
    for ln in sub_lines:
        events.append(_ev("Sub", 94, y, ln, layer=3))
        y += 48

    events.append(_ev("Brand", tx, ty, "ฟุตบอลมีเรื่อง", layer=3))
    if spec.get("credit"):
        events.append(_ev("Credit", W - 72, ty, spec["credit"], layer=3))

    _run_libass(bg, styles, events, W, H, out_path, fonts_dir)


QUOTE_THEMES = {
    "navy": {
        "top": (16, 30, 62), "bot": (8, 15, 34), "glow": (34, 92, 178),
        "text": (255, 255, 255), "accent": (255, 214, 72), "pill_bg": (240, 184, 48, 255),
        "pill_fg": (22, 18, 14), "dark": True, "chalk": (255, 255, 255, 24),
    },
    "green": {
        "top": (15, 58, 38), "bot": (7, 28, 19), "glow": (42, 146, 88),
        "text": (255, 255, 255), "accent": (255, 220, 92), "pill_bg": (240, 184, 48, 255),
        "pill_fg": (22, 18, 14), "dark": True, "chalk": (255, 255, 255, 26),
    },
    "crimson": {
        "top": (78, 15, 28), "bot": (36, 7, 15), "glow": (185, 36, 56),
        "text": (255, 255, 255), "accent": (255, 218, 96), "pill_bg": (240, 184, 48, 255),
        "pill_fg": (22, 18, 14), "dark": True, "chalk": (255, 255, 255, 24),
    },
    "gold": {
        "top": (56, 38, 12), "bot": (24, 16, 6), "glow": (186, 128, 28),
        "text": (255, 250, 236), "accent": (255, 214, 72), "pill_bg": (208, 42, 42, 255),
        "pill_fg": (255, 255, 255), "dark": True, "chalk": (255, 235, 190, 24),
    },
    "paper": {
        "top": (242, 234, 214), "bot": (224, 212, 186), "glow": (252, 247, 234),
        "text": (34, 28, 24), "accent": (196, 40, 36), "pill_bg": (196, 40, 36, 255),
        "pill_fg": (255, 255, 255), "dark": False, "chalk": (34, 28, 24, 26),
    },
}


def _render_quote_bg(spec: dict, out_path: Path, base_dir: Path | None, fonts_dir: Path) -> None:
    W, H = 1080, 1080
    th = QUOTE_THEMES.get(spec.get("theme", "navy"), QUOTE_THEMES["navy"])
    bg = _gradient_bg(W, H, th["top"], th["bot"], glow_rgb=th["glow"], glow_center=(0.5, 0.42),
                      stripes=True, grain=4.0, seed=53)
    _draw_pitch_lines(bg, th["chalk"], width=4)

    # Subtle inner editorial card frame
    frame_fill = (8, 14, 26, 95) if th["dark"] else (255, 252, 244, 130)
    frame_line = (255, 255, 255, 36) if th["dark"] else (34, 28, 24, 38)
    bg.alpha_composite(_rounded_rect_layer((W, H), (62, 150, W - 62, H - 150), radius=34,
                                           fill=frame_fill, outline=frame_line, width=2))

    tag = spec.get("tag", "")
    if tag:
        pw = min(W - 140, max(280, int(_approx_width(tag, 36, fonts_dir)) + 84))
        _pill_box(bg, W // 2, 118, pw, 64, fill=th["pill_bg"])

    tx, ty = _paste_channel_footer(bg, W, H, dark_bg=th["dark"])

    raw_lines = spec.get("lines") or [spec.get("text", "")]
    wrapped: list[tuple[str, bool]] = []
    # Support plain strings or {"text": ..., "accent": true}
    plain_texts = []
    for item in raw_lines:
        if isinstance(item, dict):
            plain_texts.append((item.get("text", ""), bool(item.get("accent"))))
        else:
            plain_texts.append((str(item), False))

    probe_size = 64
    for txt, is_acc in plain_texts:
        for wl in _wrap_thai_lines(txt, probe_size, W - 180, fonts_dir, max_lines=3):
            wrapped.append((wl, is_acc))

    font_size = _fit_size([t for t, _ in wrapped], 70 if len(wrapped) <= 4 else 58, W - 180, fonts_dir, min_size=38)
    line_step = int(font_size * 1.42)
    total_h = len(wrapped) * line_step
    start_y = (H - 130) // 2 - total_h // 2 + line_step // 2 + 12

    subline = spec.get("subline", "")
    styles = [
        _style_line("Pill", 32, th["pill_fg"], align=5, bold=-1, fontname="Prompt"),
        _style_line("Main", font_size, th["text"], align=5,
                    outline_color=(0, 0, 0) if th["dark"] else (255, 255, 255), outline=1.5 if th["dark"] else 0,
                    bold=-1, fontname="Prompt"),
        _style_line("Accent", font_size, th["accent"], align=5,
                    outline_color=(0, 0, 0) if th["dark"] else (255, 255, 255), outline=1.5 if th["dark"] else 0,
                    bold=-1, fontname="Prompt"),
        _style_line("Subline", 34, (205, 216, 228) if th["dark"] else (90, 78, 68), align=5, bold=0, fontname="Prompt"),
        _style_line("Brand", 32, (245, 247, 250) if th["dark"] else (34, 28, 24), align=4, bold=-1, fontname="Prompt"),
        _style_line("SubBrand", 26, (180, 196, 212) if th["dark"] else (102, 88, 76), align=6, bold=0, fontname="Prompt"),
    ]
    events: list[str] = []
    if tag:
        events.append(_ev("Pill", W // 2, 118, tag, layer=3))

    for i, (ln, is_acc) in enumerate(wrapped):
        events.append(_ev("Accent" if is_acc else "Main", W // 2, start_y + i * line_step, ln, layer=3))

    if subline:
        events.append(_ev("Subline", W // 2, min(H - 195, start_y + len(wrapped) * line_step + 24), subline, layer=3))

    events.append(_ev("Brand", tx, ty, "ฟุตบอลมีเรื่อง", layer=3))
    events.append(_ev("SubBrand", W - 72, ty, spec.get("footer_tag", "ชวนคุยลูกหนัง"), layer=3))

    _run_libass(bg, styles, events, W, H, out_path, fonts_dir)


def _render_news_report(spec: dict, out_path: Path, base_dir: Path | None, fonts_dir: Path) -> None:
    """Reference Style 1: Full-bleed live photo + deep black bottom fade + bold Prompt headline (1080x1350)."""
    W, H = 1080, 1350
    bg = _gradient_bg(W, H, (20, 28, 42), (6, 7, 9), glow_rgb=EMERALD_RGB, glow_center=(0.5, 0.35),
                      stripes=False, grain=3.0, seed=61)
    photo_p = _resolve_asset(spec.get("photo"), base_dir)
    if photo_p:
        try:
            ph = _cover_crop(Image.open(photo_p).convert("RGBA"), W, 1020)
            bg.paste(ph, (0, 0))
        except Exception:
            _draw_pitch_lines(bg, (255, 255, 255, 18), width=4)
    else:
        _draw_pitch_lines(bg, (255, 255, 255, 22), width=4)

    _bottom_fade(bg, start_y=520, solid_y=940, rgb=(6, 7, 9), power=1.75)

    events: list[str] = []
    tag = spec.get("tag", "REPORT")
    tag_variant = spec.get("tag_variant", "gold")
    _paste_top_right_logo(bg, tag=tag, tag_variant=tag_variant, fonts_dir=fonts_dir, events=events)
    _add_editorial_footer(bg, events, show_divider=True)

    hl1 = spec.get("headline", "")
    hl2 = spec.get("headline_2", "")
    accent_line = spec.get("accent_line", "")
    if hl1 and not hl2 and not accent_line:
        lines = _wrap_thai_lines(hl1, 70, W - 110, fonts_dir, max_lines=3)
        line_specs = [(ln, False) for ln in lines]
    else:
        line_specs = []
        for ln in _wrap_thai_lines(hl1, 70, W - 110, fonts_dir, max_lines=2):
            line_specs.append((ln, False))
        if hl2:
            for ln in _wrap_thai_lines(hl2, 70, W - 110, fonts_dir, max_lines=2):
                line_specs.append((ln, False))
        if accent_line:
            for ln in _wrap_thai_lines(accent_line, 70, W - 110, fonts_dir, max_lines=2):
                line_specs.append((ln, True))

    hl_size = _fit_size([t for t, _ in line_specs], 70 if len(line_specs) <= 2 else 60, W - 110, fonts_dir, min_size=40)
    subtext = spec.get("subtext", "")
    tag_fg = (255, 255, 255) if tag_variant == "red" else (20, 18, 14)

    styles = [
        _style_line("TopTag", 25, tag_fg, align=5, bold=-1, fontname="Chakra Petch"),
        _style_line("Head", hl_size, (255, 255, 255), align=5, outline_color=(0, 0, 0), outline=2.0, bold=-1, fontname="Prompt"),
        _style_line("Accent", hl_size, GOLD_RGB, align=5, outline_color=(0, 0, 0), outline=2.0, bold=-1, fontname="Prompt"),
        _style_line("Sub", 32, (205, 215, 228), align=5, bold=0, fontname="Prompt"),
        _style_line("EdFooter", 25, (203, 213, 225), align=5, bold=0, fontname="Prompt"),
    ]

    step = int(hl_size * 1.28)
    center_y = 1042 if subtext else 1072
    y0 = center_y - ((len(line_specs) - 1) * step) // 2
    for i, (ln, is_acc) in enumerate(line_specs):
        events.append(_ev("Accent" if is_acc else "Head", W // 2, y0 + i * step, ln, layer=4))

    if subtext:
        events.append(_ev("Sub", W // 2, min(1205, y0 + len(line_specs) * step + 16), subtext, layer=4))

    _run_libass(bg, styles, events, W, H, out_path, fonts_dir)


def _safe_composite(canvas: Image.Image, spr: Image.Image, x: int, y: int) -> None:
    """Alpha-composite `spr` onto `canvas` at (x, y), safely clipping any out-of-bounds edges."""
    W, H = canvas.size
    sw, sh = spr.size
    x0, y0 = max(0, x), max(0, y)
    x1, y1 = min(W, x + sw), min(H, y + sh)
    if x0 >= x1 or y0 >= y1:
        return
    crop_box = (x0 - x, y0 - y, x1 - x, y1 - y)
    canvas.alpha_composite(spr.crop(crop_box), (x0, y0))


def _decontaminate_cutout(im: Image.Image) -> Image.Image:
    """Keep largest foreground component, decontaminate edge RGB spill, and feather 1px border."""
    from scipy import ndimage

    arr = np.asarray(im.convert("RGBA")).copy()
    alpha = arr[..., 3]

    # Remove disconnected stray specks
    mask = alpha > 18
    labeled, ncomp = ndimage.label(mask)
    if ncomp > 1:
        sizes = ndimage.sum(mask, labeled, range(1, ncomp + 1))
        keep_label = int(np.argmax(sizes)) + 1
        alpha = np.where(labeled == keep_label, alpha, 0).astype(np.uint8)

    # Decontaminate semi-transparent border pixels using nearest confident interior RGB
    confident = alpha >= 220
    border = (alpha > 0) & (~confident)
    if np.any(confident) and np.any(border):
        _, indices = ndimage.distance_transform_edt(~confident, return_indices=True)
        for c in range(3):
            nearest = arr[indices[0], indices[1], c]
            arr[..., c] = np.where(border, nearest, arr[..., c])

    # Tiny sub-pixel feather on alpha for smooth compositing
    a_img = Image.fromarray(alpha, "L").filter(ImageFilter.GaussianBlur(0.6))
    a_arr = np.asarray(a_img).copy()
    a_arr[a_arr < 16] = 0
    arr[..., 3] = a_arr
    return Image.fromarray(arr, "RGBA")


def cutout_image(src: Path, dst: Path, crop_pct: tuple[float, float, float, float] | None = None) -> Path:
    """Lazily remove background with alpha matting + color spill decontamination and cache PNG."""
    import rembg  # lazy import so cloud environments without rembg stay unaffected
    im = Image.open(src).convert("RGBA")
    if crop_pct:
        x0, y0, x1, y1 = crop_pct
        w, h = im.size
        im = im.crop((int(w * x0), int(h * y0), int(w * x1), int(h * y1)))
    try:
        res = rembg.remove(
            im,
            alpha_matting=True,
            alpha_matting_foreground_threshold=240,
            alpha_matting_background_threshold=15,
            alpha_matting_erode_size=10,
            post_process_mask=True,
        )
    except Exception:
        res = rembg.remove(im, post_process_mask=True)
    res = _decontaminate_cutout(res)
    bbox = res.getbbox()
    if bbox:
        res = res.crop(bbox)
    dst.parent.mkdir(parents=True, exist_ok=True)
    res.save(dst, "PNG")
    return dst


def _paste_cutout_player(canvas: Image.Image, cutout_path: Path, cx: int, y_bottom: int,
                         target_h: int, glow_rgb: tuple[int, int, int],
                         flip: bool = False, max_w: int = 560) -> None:
    """Paste player cutout with soft stadium backlight, subtle inner rim light, and bottom melt."""
    from scipy import ndimage

    im = Image.open(cutout_path).convert("RGBA")
    bbox = im.getbbox()
    if bbox:
        im = im.crop(bbox)
    if flip:
        im = im.transpose(Image.Transpose.FLIP_LEFT_RIGHT)
    scale = min(target_h / max(1, im.height), max_w / max(1, im.width))
    nw, nh = max(1, int(round(im.width * scale))), max(1, int(round(im.height * scale)))
    im = im.resize((nw, nh), Image.Resampling.LANCZOS)

    # Gentle contrast boost for stadium lighting cohesion
    rgb_enh = ImageEnhance.Contrast(im.convert("RGB")).enhance(1.06)
    arr = np.dstack([np.asarray(rgb_enh), np.asarray(im)[..., 3]]).astype(np.float32)

    # Subtle directional inner rim light along the outer 4px edge of the silhouette
    a_norm = arr[..., 3] / 255.0
    eroded = ndimage.binary_erosion(a_norm > 0.6, iterations=4).astype(np.float32)
    rim = np.clip(a_norm - eroded, 0.0, 1.0)
    rim = ndimage.gaussian_filter(rim, sigma=2.2) * (a_norm > 0.15) * 0.28
    for c in range(3):
        arr[..., c] = arr[..., c] * (1.0 - rim) + glow_rgb[c] * rim

    # Smooth bottom 20% melt so jersey fades seamlessly into lower mist & Match Bar
    melt_h = max(1, int(nh * 0.22))
    ramp = np.linspace(1.0, 0.05, melt_h, dtype=np.float32) ** 1.4
    arr[-melt_h:, :, 3] *= ramp[:, None]

    im_final = Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8), "RGBA")
    x = cx - nw // 2
    y = y_bottom - nh

    # Soft large-radius stadium floodlight glow behind player (no harsh sticker edge)
    pad = 96
    alpha_img = im_final.split()[3]
    bk_alpha = Image.new("L", (nw + pad * 2, nh + pad * 2), 0)
    bk_alpha.paste(alpha_img, (pad, pad))
    bk_alpha = bk_alpha.filter(ImageFilter.GaussianBlur(42))
    g_arr = np.zeros((nh + pad * 2, nw + pad * 2, 4), dtype=np.uint8)
    g_arr[..., 0], g_arr[..., 1], g_arr[..., 2] = glow_rgb
    g_arr[..., 3] = np.clip(np.asarray(bk_alpha, dtype=np.float32) * 0.52, 0, 118).astype(np.uint8)
    _safe_composite(canvas, Image.fromarray(g_arr, "RGBA"), x - pad, y - pad)

    _safe_composite(canvas, im_final, x, y)


def _paste_bg_watermark_crest(canvas: Image.Image, cx: int, cy: int, size: int,
                              code: str, base_dir: Path | None, alpha_scale: float = 0.16) -> None:
    logo_p = _find_club_logo(code, base_dir)
    if not logo_p:
        return
    try:
        im = Image.open(logo_p).convert("RGBA")
        im.thumbnail((size, size), Image.Resampling.LANCZOS)
        arr = np.asarray(im).copy()
        arr[..., 3] = (arr[..., 3].astype(np.float32) * alpha_scale).astype(np.uint8)
        _safe_composite(canvas, Image.fromarray(arr, "RGBA"), cx - im.width // 2, cy - im.height // 2)
    except Exception:
        pass


def _render_match_preview_pro(spec: dict, out_path: Path, base_dir: Path | None, fonts_dir: Path) -> None:
    """Reference Styles 2 & 3 + Photoshop cutout clash poster (1080x1350)."""
    W, H = 1080, 1350
    home_code = str(spec.get("home_code", "HOM")).upper()
    away_code = str(spec.get("away_code", "AWY")).upper()
    home_col = tuple(spec.get("home_color") or TEAM_COLORS.get(home_code, (30, 90, 180)))
    away_col = tuple(spec.get("away_color") or TEAM_COLORS.get(away_code, (200, 40, 46)))

    bg = _gradient_bg(W, H, (14, 18, 28), (7, 8, 10), glow_rgb=(36, 48, 72), glow_center=(0.5, 0.35),
                      stripes=False, grain=3.0, seed=71)

    hero_h = 980
    home_cutouts = spec.get("home_cutouts") or []
    away_cutouts = spec.get("away_cutouts") or []
    home_list = spec.get("home_photos") or []
    away_list = spec.get("away_photos") or []
    home_ph = _resolve_asset(spec.get("home_photo"), base_dir)
    away_ph = _resolve_asset(spec.get("away_photo"), base_dir)
    single_ph = _resolve_asset(spec.get("bg_photo") or spec.get("photo"), base_dir)

    if home_cutouts and away_cutouts:
        # 1) Unified blurred & darkened stadium backdrop
        if single_ph:
            try:
                st = _cover_crop(Image.open(single_ph).convert("RGBA"), W, hero_h)
                st = st.filter(ImageFilter.GaussianBlur(2.2))
                s_arr = np.asarray(st).astype(np.float32)
                s_arr[..., :3] *= 0.44
                bg.paste(Image.fromarray(np.clip(s_arr, 0, 255).astype(np.uint8), "RGBA"), (0, 0))
            except Exception:
                _draw_pitch_lines(bg, (255, 255, 255, 18), width=4)
        else:
            _draw_pitch_lines(bg, (255, 255, 255, 20), width=4)

        # 2) Intense dual team-color clash glow + center golden spark + diagonal spotlights
        for gx, gy, gcol, cap in (
            (0.22, 0.48, home_col, 175),
            (0.78, 0.48, away_col, 175),
            (0.50, 0.56, GOLD_RGB, 85),
        ):
            glow = _gradient_bg(W, hero_h, (0, 0, 0), (0, 0, 0), glow_rgb=gcol, glow_center=(gx, gy),
                                stripes=False, grain=0)
            g_arr = np.asarray(glow).astype(np.float32)
            alpha = np.clip(g_arr[..., :3].max(axis=-1) * 0.85, 0, cap).astype(np.uint8)
            bg.alpha_composite(Image.fromarray(np.dstack([g_arr[..., :3].astype(np.uint8), alpha]), "RGBA"), (0, 0))

        rays = Image.new("RGBA", (W, hero_h), (0, 0, 0, 0))
        rd = ImageDraw.Draw(rays)
        rd.polygon([(0, 0), (360, 0), (520, hero_h), (120, hero_h)], fill=home_col + (34,))
        rd.polygon([(W - 360, 0), (W, 0), (W - 120, hero_h), (W - 520, hero_h)], fill=away_col + (34,))
        rays = rays.filter(ImageFilter.GaussianBlur(24))
        bg.alpha_composite(rays, (0, 0))

        # 3) Subtle watermarked club crests behind shoulders
        is_1v1 = len(home_cutouts) == 1 and len(away_cutouts) == 1
        wc_x = 165 if is_1v1 else 185
        wc_y = 265 if is_1v1 else 310
        _paste_bg_watermark_crest(bg, wc_x, wc_y, 280, home_code, base_dir, alpha_scale=0.14)
        _paste_bg_watermark_crest(bg, W - wc_x, wc_y, 280, away_code, base_dir, alpha_scale=0.14)

        # 4) Top dark vignette behind eyebrow
        top_vig = np.zeros((210, W, 4), dtype=np.uint8)
        top_vig[..., 3] = (np.linspace(1.0, 0.0, 210)[:, None] ** 1.4 * 175).astype(np.uint8)
        bg.alpha_composite(Image.fromarray(top_vig, "RGBA"), (0, 0))

        # 5) Layered player cutouts (1v1 or 2v2)
        def _cut_slots(items, is_home: bool):
            if len(items) == 1:
                return [(items[0], 275 if is_home else W - 275, 985, 790, 560)]
            if is_home:
                return [
                    (items[0], 175, 955, 650, 450),
                    (items[1], 345, 978, 755, 510),
                ]
            return [
                (items[0], W - 175, 955, 650, 450),
                (items[1], W - 345, 978, 755, 510),
            ]

        for side_items, side_col, is_home in (
            (home_cutouts[:2], home_col, True),
            (away_cutouts[:2], away_col, False),
        ):
            for entry, cx, yb, th, mw in _cut_slots(side_items, is_home):
                if isinstance(entry, dict):
                    p_abs = _resolve_asset(entry.get("file"), base_dir)
                    flip = bool(entry.get("flip", False))
                    sc = float(entry.get("scale", 1.0))
                    dx = int(entry.get("dx", 0))
                    dy = int(entry.get("dy", 0))
                else:
                    p_abs = _resolve_asset(str(entry), base_dir)
                    flip, sc, dx, dy = False, 1.0, 0, 0
                if p_abs and p_abs.exists():
                    _paste_cutout_player(bg, p_abs, cx + dx, yb + dy, int(th * sc), side_col,
                                         flip=flip, max_w=int(mw * sc))

        _bottom_fade(bg, start_y=700, solid_y=948, rgb=(7, 8, 10), power=1.7)

    elif len(home_list) >= 2 and len(away_list) >= 2:
        try:
            tile_w, tile_h = W // 2 - 4, 472
            gap_y = 6
            h_foc = spec.get("home_focus") or [[0.5, 0.2, 1.0], [0.5, 0.2, 1.0]]
            a_foc = spec.get("away_focus") or [[0.5, 0.2, 1.0], [0.5, 0.2, 1.0]]
            for col_idx, (plist, flist, x_pos) in enumerate(
                [(home_list[:2], h_foc, 0), (away_list[:2], a_foc, W // 2 + 4)]
            ):
                for row_idx, p_rel in enumerate(plist):
                    p_abs = _resolve_asset(p_rel, base_dir)
                    if not p_abs:
                        continue
                    fx, fy, zm = (flist[row_idx] + [1.0, 0.2, 1.0])[:3]
                    tile = _cover_crop(Image.open(p_abs).convert("RGBA"), tile_w, tile_h,
                                       focus_x=float(fx), focus_y=float(fy), zoom=float(zm))
                    bg.paste(tile, (x_pos, row_idx * (tile_h + gap_y)))
            # Crisp dark center vertical seam + horizontal tile separator
            bg.alpha_composite(_rounded_rect_layer((W, H), (W // 2 - 4, 0, W // 2 + 4, hero_h),
                                                   radius=0, fill=(7, 8, 10, 255)))
            bg.alpha_composite(_rounded_rect_layer((W, H), (0, tile_h, W, tile_h + gap_y),
                                                   radius=0, fill=(7, 8, 10, 255)))
        except Exception:
            pass
    elif home_ph and away_ph:
        try:
            fx_h = float(spec.get("home_focus_x", 0.5))
            fx_a = float(spec.get("away_focus_x", 0.25))
            seam = 28
            lh = _cover_crop(Image.open(home_ph).convert("RGBA"), W // 2 + seam, hero_h, focus_x=fx_h, focus_y=0.2)
            rh = _cover_crop(Image.open(away_ph).convert("RGBA"), W // 2 + seam, hero_h, focus_x=fx_a, focus_y=0.2)
            bg.paste(lh, (0, 0))
            r_arr = np.asarray(rh).copy()
            blend = np.linspace(0.0, 1.0, seam * 2, dtype=np.float32)
            r_arr[:, :seam * 2, 3] = (blend[None, :] * 255).astype(np.uint8)
            bg.alpha_composite(Image.fromarray(r_arr, "RGBA"), (W // 2 - seam, 0))
            # Subtle vertical dark energy seam in the center so faces never ghost together
            mid_vig = np.zeros((hero_h, 90, 4), dtype=np.uint8)
            mx = np.abs(np.linspace(-1.0, 1.0, 90, dtype=np.float32))
            mid_vig[..., 3] = ((1.0 - mx) ** 1.8 * 145).astype(np.uint8)[None, :]
            bg.alpha_composite(Image.fromarray(mid_vig, "RGBA"), (W // 2 - 45, 0))
        except Exception:
            pass
    elif single_ph:
        try:
            ph = _cover_crop(Image.open(single_ph).convert("RGBA"), W, hero_h)
            bg.paste(ph, (0, 0))
        except Exception:
            _draw_pitch_lines(bg, (255, 255, 255, 18), width=4)
    else:
        _draw_pitch_lines(bg, (255, 255, 255, 20), width=4)

    if not (home_cutouts and away_cutouts):
        for gx, gcol in ((0.22, home_col), (0.78, away_col)):
            glow = _gradient_bg(W, hero_h, (0, 0, 0), (0, 0, 0), glow_rgb=gcol, glow_center=(gx, 0.40),
                                stripes=False, grain=0)
            g_arr = np.asarray(glow).astype(np.float32)
            alpha = np.clip(g_arr[..., :3].max(axis=-1) * 0.65, 0, 125).astype(np.uint8)
            bg.alpha_composite(Image.fromarray(np.dstack([g_arr[..., :3].astype(np.uint8), alpha]), "RGBA"), (0, 0))

        top_vig = np.zeros((220, W, 4), dtype=np.uint8)
        top_vig[..., 3] = (np.linspace(1.0, 0.0, 220)[:, None] ** 1.4 * 185).astype(np.uint8)
        bg.alpha_composite(Image.fromarray(top_vig, "RGBA"), (0, 0))
        _bottom_fade(bg, start_y=600, solid_y=940, rgb=(7, 8, 10), power=1.7)

    events: list[str] = []
    _paste_top_right_logo(bg, tag=spec.get("tag"), tag_variant="gold", fonts_dir=fonts_dir, events=events)
    _add_editorial_footer(bg, events, show_divider=True)

    # Match bar + larger 156x156 crests
    bar_x0, bar_y0, bar_x1, bar_y1 = 80, 946, W - 80, 1084
    bg.alpha_composite(_rounded_rect_layer(
        (W, H), (bar_x0, bar_y0, bar_x1, bar_y1), radius=22,
        fill=(18, 22, 30, 248), outline=(255, 255, 255, 48), width=2,
    ))
    bg.alpha_composite(_rounded_rect_layer((W, H), (bar_x0 + 125, bar_y0, W // 2 - 42, bar_y0 + 6),
                                           radius=3, fill=home_col + (250,)))
    bg.alpha_composite(_rounded_rect_layer((W, H), (W // 2 + 42, bar_y0, bar_x1 - 125, bar_y0 + 6),
                                           radius=3, fill=away_col + (250,)))

    league = spec.get("league", "พรีเมียร์ลีก")
    lpw = min(380, max(210, int(_approx_width(league, 30, fonts_dir, "Prompt")) + 56))
    _pill_box(bg, W // 2, bar_y0 - 4, lpw, 46, fill=GOLD_RGB + (255,))

    _paste_square_crest(bg, 46, 936, 156, home_code, home_col, base_dir, events, "Code")
    _paste_square_crest(bg, W - 46 - 156, 936, 156, away_code, away_col, base_dir, events, "Code")

    home_name = spec.get("home_name", home_code)
    away_name = spec.get("away_name", away_code)
    team_size = _fit_size([home_name, away_name], 46, 245, fonts_dir, min_size=28)

    eyebrow = spec.get("eyebrow", "MATCH DAY")
    date_txt = f"▶▶   {spec.get('date', '')}   ◀◀" if spec.get("date") else ""
    kickoff = spec.get("kickoff", "")
    kickoff_txt = kickoff if kickoff.startswith("เริ่ม") else f"เริ่มแข่งเวลา {kickoff}"

    styles = [
        _style_line("TopTag", 25, (20, 18, 14), align=5, bold=-1, fontname="Chakra Petch"),
        _style_line("Eyebrow", 36, GOLD_RGB, align=4, outline_color=(0, 0, 0), outline=2.0, bold=-1, fontname="Chakra Petch"),
        _style_line("SubEyebrow", 28, (235, 240, 248), align=4, outline_color=(0, 0, 0), outline=1.5, bold=0, fontname="Prompt"),
        _style_line("League", 27, (20, 18, 14), align=5, bold=-1, fontname="Prompt"),
        _style_line("Code", 46, (255, 255, 255), align=5, bold=-1, fontname="Chakra Petch"),
        _style_line("Team", team_size, (255, 255, 255), align=5, bold=-1, fontname="Prompt"),
        _style_line("VS", 76, GOLD_RGB, align=5, bold=-1, fontname="Chakra Petch"),
        _style_line("DateLine", 32, GOLD_RGB, align=5, bold=-1, fontname="Chakra Petch"),
        _style_line("Kickoff", 38, (255, 255, 255), align=5, bold=-1, fontname="Prompt"),
        _style_line("EdFooter", 25, (203, 213, 225), align=5, bold=0, fontname="Prompt"),
    ]

    if eyebrow:
        events.append(_ev("Eyebrow", 46, 66, eyebrow, layer=4))
    if spec.get("venue"):
        events.append(_ev("SubEyebrow", 46, 112, spec["venue"], layer=4))

    events.extend([
        _ev("League", W // 2, bar_y0 - 4, league, layer=5),
        _ev("Team", 344, 1018, home_name, layer=4),
        _ev("VS", W // 2, 1018, spec.get("vs_text", "VS"), layer=4),
        _ev("Team", W - 344, 1018, away_name, layer=4),
    ])
    if date_txt:
        events.append(_ev("DateLine", W // 2, 1138, date_txt, layer=4))
    if kickoff:
        events.append(_ev("Kickoff", W // 2, 1188, kickoff_txt, layer=4))

    _run_libass(bg, styles, events, W, H, out_path, fonts_dir)


def _render_matchday_schedule(spec: dict, out_path: Path, base_dir: Path | None, fonts_dir: Path) -> None:
    """Redesigned Reference Style 4: Clean high-contrast Match Day cards with HUGE crests & bold Prompt/Chakra typography (1080x1350)."""
    W, H = 1080, 1350
    bg = _gradient_bg(W, H, (14, 22, 34), (7, 9, 13), glow_rgb=EMERALD_RGB, glow_center=(0.5, 0.18),
                      stripes=True, grain=3.0, seed=83)
    _draw_pitch_lines(bg, (255, 255, 255, 14), width=3)
    _bottom_fade(bg, start_y=1120, solid_y=1255, rgb=(7, 9, 13), power=1.4)

    events: list[str] = []
    _paste_top_right_logo(bg, tag=None, fonts_dir=fonts_dir, events=events)
    _add_editorial_footer(bg, events, show_divider=True)

    matches = (spec.get("matches") or [])[:5]
    n = len(matches)

    styles = [
        _style_line("Kicker", 42, (240, 244, 250), align=5, bold=-1, fontname="Prompt"),
        _style_line("BigTitle", 112, GOLD_RGB, align=5, outline_color=(0, 0, 0), outline=3.5, shadow=3, bold=-1, fontname="Chakra Petch"),
        _style_line("SubTitle", 40, (255, 255, 255), align=5, bold=-1, fontname="Prompt"),
        _style_line("RowLeague", 23, (20, 18, 14), align=5, bold=-1, fontname="Prompt"),
        _style_line("RowTime", 54, (255, 255, 255), align=5, outline_color=(0, 0, 0), outline=1.5, bold=-1, fontname="Chakra Petch"),
        _style_line("RowDate", 22, (203, 213, 225), align=5, bold=-1, fontname="Prompt"),
        _style_line("EdFooter", 25, (203, 213, 225), align=5, bold=0, fontname="Prompt"),
    ]

    events.extend([
        _ev("Kicker", W // 2, 66, spec.get("kicker", "โปรแกรมฟุตบอล"), layer=4),
        _ev("BigTitle", W // 2, 144, spec.get("title", "MATCH DAY"), layer=4),
        _ev("SubTitle", W // 2, 224, spec.get("subtitle", ""), layer=4),
    ])

    row_h = 166
    gap = 18
    total_h = n * row_h + max(0, n - 1) * gap
    area_top, area_bot = 274, 1222
    y_start = area_top + max(0, (area_bot - area_top - total_h) // 2)

    for idx, m in enumerate(matches):
        ry = y_start + idx * (row_h + gap)
        hc = str(m.get("home_code", "HOM")).upper()
        ac = str(m.get("away_code", "AWY")).upper()
        hcol = tuple(m.get("home_color") or TEAM_COLORS.get(hc, (30, 90, 180)))
        acol = tuple(m.get("away_color") or TEAM_COLORS.get(ac, (200, 40, 46)))
        home_name = m.get("home_name", hc)
        away_name = m.get("away_name", ac)

        # Unified high-contrast dark card
        bg.alpha_composite(_rounded_rect_layer((W, H), (40, ry, W - 40, ry + row_h), radius=24,
                                               fill=(18, 23, 34, 244), outline=(255, 255, 255, 38), width=2))
        # Subtle colored wing tints left & right
        h_tint = tuple(int(c * 0.42) for c in hcol) + (115,)
        a_tint = tuple(int(c * 0.42) for c in acol) + (115,)
        bg.alpha_composite(_rounded_rect_layer((W, H), (44, ry + 4, 415, ry + row_h - 4), radius=20, fill=h_tint))
        bg.alpha_composite(_rounded_rect_layer((W, H), (W - 415, ry + 4, W - 44, ry + row_h - 4), radius=20, fill=a_tint))

        # Crisp 12px team color end-caps
        bg.alpha_composite(_rounded_rect_layer((W, H), (40, ry + 12, 54, ry + row_h - 12), radius=7, fill=hcol + (255,)))
        bg.alpha_composite(_rounded_rect_layer((W, H), (W - 54, ry + 12, W - 40, ry + row_h - 12), radius=7, fill=acol + (255,)))

        # Center time divider box
        bg.alpha_composite(_rounded_rect_layer((W, H), (430, ry + 10, W - 430, ry + row_h - 10), radius=18,
                                               fill=(11, 14, 22, 235), outline=GOLD_RGB + (140,), width=2))

        # Gold league pill at top of center stack
        league_txt = m.get("league", "พรีเมียร์ลีก")
        lpw = min(200, max(144, int(_approx_width(league_txt, 23, fonts_dir, "Prompt")) + 34))
        _pill_box(bg, W // 2, ry + 32, lpw, 32, fill=GOLD_RGB + (255,))

        # HUGE 102px club crests
        cy = ry + row_h // 2
        _paste_mini_crest(bg, 114, cy, 102, hc, hcol, base_dir)
        _paste_mini_crest(bg, W - 114, cy, 102, ac, acol, base_dir)

        t_size = _fit_size([home_name, away_name], 40, 240, fonts_dir, min_size=28)
        st_l = f"TeamL{idx}"
        st_r = f"TeamR{idx}"
        styles.append(_style_line(st_l, t_size, (255, 255, 255), align=4, outline_color=(0, 0, 0), outline=1.5, bold=-1, fontname="Prompt"))
        styles.append(_style_line(st_r, t_size, (255, 255, 255), align=6, outline_color=(0, 0, 0), outline=1.5, bold=-1, fontname="Prompt"))

        events.extend([
            _ev("RowLeague", W // 2, ry + 32, league_txt, layer=5),
            _ev("RowTime", W // 2, ry + 90, str(m.get("time", "00:00")), layer=5),
            _ev("RowDate", W // 2, ry + 136, str(m.get("date", "")), layer=5),
            _ev(st_l, 182, cy, home_name, layer=5),
            _ev(st_r, W - 182, cy, away_name, layer=5),
        ])

    _run_libass(bg, styles, events, W, H, out_path, fonts_dir)


def _render_live_goal(spec: dict, out_path: Path, base_dir: Path | None, fonts_dir: Path) -> None:
    """Reference Style 5: Live goal celebration card keeping scorer action unobstructed (1080x1350)."""
    W, H = 1080, 1350
    home_code = str(spec.get("home_code", "HOM")).upper()
    away_code = str(spec.get("away_code", "AWY")).upper()
    scoring_side = spec.get("scoring_side", "home")
    home_col = tuple(spec.get("home_color") or TEAM_COLORS.get(home_code, (30, 90, 180)))
    away_col = tuple(spec.get("away_color") or TEAM_COLORS.get(away_code, (200, 40, 46)))
    sc_col = home_col if scoring_side == "home" else away_col

    bg = _gradient_bg(W, H, (14, 24, 38), (6, 8, 12), glow_rgb=sc_col, glow_center=(0.5, 0.42),
                      stripes=False, grain=3.0, seed=97)
    photo_p = _resolve_asset(spec.get("photo"), base_dir)
    if photo_p:
        try:
            ph = _cover_crop(Image.open(photo_p).convert("RGBA"), W, H)
            bg.paste(ph, (0, 0))
        except Exception:
            _draw_pitch_lines(bg, (255, 255, 255, 20), width=4)
    else:
        _draw_pitch_lines(bg, (255, 255, 255, 24), width=4)

    events: list[str] = []
    minimal = bool(spec.get("minimal", False))
    tag = spec.get("tag", "GOAL!" if not minimal else "LIVE")
    _paste_top_right_logo(bg, tag=tag, tag_variant="red", fonts_dir=fonts_dir, events=events)

    if minimal:
        _bottom_fade(bg, start_y=1080, solid_y=1270, rgb=(6, 8, 12), power=1.5)
        _add_editorial_footer(bg, events, show_divider=True)
        styles = [
            _style_line("TopTag", 25, (255, 255, 255), align=5, bold=-1, fontname="Chakra Petch"),
            _style_line("EdFooter", 25, (203, 213, 225), align=5, bold=0, fontname="Prompt"),
        ]
        _run_libass(bg, styles, events, W, H, out_path, fonts_dir)
        return

    _bottom_fade(bg, start_y=760, solid_y=1040, rgb=(6, 8, 12), power=1.7)
    _add_editorial_footer(bg, events, show_divider=True)

    # Sleek compact live score strip
    bg.alpha_composite(_rounded_rect_layer((W, H), (56, 946, W - 56, 1068), radius=24,
                                           fill=(14, 18, 28, 244), outline=GOLD_RGB + (200,), width=2))
    _paste_mini_crest(bg, 122, 1007, 84, home_code, home_col, base_dir)
    _paste_mini_crest(bg, W - 122, 1007, 84, away_code, away_col, base_dir)

    minute = str(spec.get("minute", "")).strip()
    pill_txt = f"GOAL!  {minute}".strip()
    pw = min(380, max(200, int(_approx_width(pill_txt, 30, fonts_dir, "ChakraPetch")) + 64))
    _pill_box(bg, W // 2, 1114, pw, 46, fill=ALERT_RED_RGB + (255,))

    home_name = spec.get("home_name", home_code)
    away_name = spec.get("away_name", away_code)
    hs = spec.get("home_score", 0)
    aws = spec.get("away_score", 0)
    score_txt = f"{hs} - {aws}"
    headline = spec.get("headline", f"{spec.get('scorer', '')} · {home_name} {hs}-{aws} {away_name}")
    hl_lines = _wrap_thai_lines(headline, 48, W - 110, fonts_dir, max_lines=1)
    hl_size = _fit_size(hl_lines, 48, W - 110, fonts_dir, min_size=32)
    team_size = _fit_size([home_name, away_name], 36, 220, fonts_dir, min_size=26)

    styles = [
        _style_line("TopTag", 25, (255, 255, 255), align=5, bold=-1, fontname="Chakra Petch"),
        _style_line("Team", team_size, (255, 255, 255), align=5, bold=-1, fontname="Prompt"),
        _style_line("Score", 76, GOLD_RGB, align=5, outline_color=(0, 0, 0), outline=2.0, bold=-1, fontname="Chakra Petch"),
        _style_line("GoalPill", 28, (255, 255, 255), align=5, bold=-1, fontname="Chakra Petch"),
        _style_line("Head", hl_size, (255, 255, 255), align=5, outline_color=(0, 0, 0), outline=2.0, bold=-1, fontname="Prompt"),
        _style_line("EdFooter", 25, (203, 213, 225), align=5, bold=0, fontname="Prompt"),
    ]
    events.extend([
        _ev("Team", 300, 1007, home_name, layer=4),
        _ev("Score", W // 2, 1007, score_txt, layer=4),
        _ev("Team", W - 300, 1007, away_name, layer=4),
        _ev("GoalPill", W // 2, 1114, pill_txt, layer=4),
        _ev("Head", W // 2, 1184, hl_lines[0] if hl_lines else "", layer=4),
    ])

    _run_libass(bg, styles, events, W, H, out_path, fonts_dir)


RENDERERS = {
    "match_preview": _render_match_preview,
    "score": _render_score,
    "news": _render_news,
    "quote_bg": _render_quote_bg,
    "news_report": _render_news_report,
    "match_preview_pro": _render_match_preview_pro,
    "matchday_schedule": _render_matchday_schedule,
    "live_goal": _render_live_goal,
}

EDITORIAL_TEMPLATES = {"quote_bg", "news_report", "match_preview_pro", "matchday_schedule", "live_goal"}


def render_card(spec: dict, out_path: Path, base_dir: Path | None = None) -> Path:
    tmpl = spec.get("template")
    if tmpl not in RENDERERS:
        raise ValueError(f"Unknown card template '{tmpl}' (expected one of {', '.join(RENDERERS)})")
    fonts_dir = _find_editorial_fonts_dir() if tmpl in EDITORIAL_TEMPLATES else _find_fonts_dir()
    RENDERERS[tmpl](spec, Path(out_path), base_dir, fonts_dir)
    return Path(out_path)


# ---------- Graph API ----------

def _send(req: urllib.request.Request, token: str) -> dict:
    req.add_header("Authorization", f"OAuth {token}")
    try:
        with urllib.request.urlopen(req, timeout=180) as r:
            return json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", "replace")
        try:
            err = json.loads(body).get("error", {})
            msg = f"{err.get('message')} (code {err.get('code')}, subcode {err.get('error_subcode')})"
        except ValueError:
            msg = body[:300]
        raise RuntimeError(f"Graph API {e.code}: {msg}") from None


def graph_get(path: str, token: str, **params) -> dict:
    q = ("?" + urllib.parse.urlencode(params)) if params else ""
    return _send(urllib.request.Request(f"{GRAPH}/{path}{q}"), token)


def graph_post(path: str, token: str, **params) -> dict:
    data = urllib.parse.urlencode({k: v for k, v in params.items() if v is not None}).encode()
    return _send(urllib.request.Request(f"{GRAPH}/{path}", data=data, method="POST"), token)


def graph_post_file(path: str, field: str, file: Path, token: str, **params) -> dict:
    boundary = uuid.uuid4().hex
    parts: list[bytes] = []
    for k, v in params.items():
        if v is not None:
            parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode())
    ctype = mimetypes.guess_type(file.name)[0] or "application/octet-stream"
    parts.append(
        f'--{boundary}\r\nContent-Disposition: form-data; name="{field}"; filename="{file.name}"\r\n'
        f"Content-Type: {ctype}\r\n\r\n".encode() + file.read_bytes() + b"\r\n"
    )
    parts.append(f"--{boundary}--\r\n".encode())
    req = urllib.request.Request(f"{GRAPH}/{path}", data=b"".join(parts), method="POST")
    req.add_header("Content-Type", f"multipart/form-data; boundary={boundary}")
    return _send(req, token)


def _parse_when(at_str: str) -> datetime | None:
    if not at_str or at_str.strip().lower() == "now":
        return None
    return datetime.strptime(at_str.strip(), "%Y-%m-%d %H:%M").replace(tzinfo=TH)


def _validate_window(dt: datetime | None) -> None:
    if dt is None:
        return
    now = datetime.now(TH)
    if dt < now + timedelta(minutes=15):
        raise ValueError(f"{dt:%Y-%m-%d %H:%M} น้อยกว่า 15 นาทีจากตอนนี้ (Meta ต้อง > 10 นาที)")
    if dt > now + timedelta(days=30):
        raise ValueError(f"{dt:%Y-%m-%d %H:%M} เกิน 30 วันข้างหน้า")


def _post_image_path(post: dict, plan_dir: Path) -> Path | None:
    if post.get("file"):
        return _resolve_asset(post["file"], plan_dir) or (plan_dir / post["file"])
    if post.get("card"):
        return plan_dir / "output" / f"{post['id']}.png"
    return None


def publish_single_post(post: dict, base_dir: Path, go: bool = True) -> dict | None:
    """Validate and optionally publish/schedule one post dict to Facebook Page."""
    ptype = post.get("type", "photo")
    if ptype not in ("photo", "text", "link"):
        raise ValueError(f"Unsupported post type: {ptype}")

    dt = _parse_when(str(post.get("at", "now")))
    _validate_window(dt)
    caption = post.get("caption", "")

    img_path: Path | None = None
    if ptype == "photo":
        img_path = _post_image_path(post, base_dir)
        if not img_path or not img_path.exists():
            raise ValueError(f"Image not found for {post.get('id')}: {img_path}")
        if img_path.stat().st_size > 4_000_000:
            raise ValueError(f"{img_path.name} is over 4 MB ({img_path.stat().st_size} bytes)")

    if not go:
        return None

    page_id, token = _get_fb_creds()
    if ptype == "photo":
        assert img_path is not None
        if dt is None:
            return graph_post_file(f"{page_id}/photos", "source", img_path, token,
                                   caption=caption, published="true")
        return graph_post_file(f"{page_id}/photos", "source", img_path, token,
                               caption=caption, published="false",
                               scheduled_publish_time=str(int(dt.timestamp())))
    else:
        params = {"message": caption}
        if post.get("link"):
            params["link"] = post["link"]
        if dt is None:
            return graph_post(f"{page_id}/feed", token, published="true", **params)
        return graph_post(f"{page_id}/feed", token, published="false",
                          scheduled_publish_time=str(int(dt.timestamp())), **params)


# ---------- CLI commands ----------

def _load_plan(plan_path: Path) -> tuple[Path, dict]:
    p = plan_path.resolve()
    data = json.loads(p.read_text(encoding="utf-8"))
    return p, data


def _save_plan(plan_path: Path, data: dict) -> None:
    plan_path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def cmd_render(plan_path: Path) -> None:
    p, plan = _load_plan(plan_path)
    plan_dir = p.parent
    out_dir = plan_dir / "output"
    out_dir.mkdir(exist_ok=True)
    rendered = 0
    for item in plan.get("posts", []):
        if (item.get("type") == "text" or item.get("native_bg")) and not item.get("card"):
            print(f"  skip   {item['id']} (text/native_bg without card spec)")
            continue
        card = item.get("card")
        if not card:
            print(f"  skip   {item['id']} (no card spec)")
            continue
        out_file = plan_dir / item["file"] if item.get("file") else out_dir / f"{item['id']}.png"
        render_card(card, out_file, base_dir=plan_dir)
        item.setdefault("file", str(out_file.relative_to(plan_dir)).replace("\\", "/"))
        kb = out_file.stat().st_size // 1024
        print(f"  render {item['id']:22s} -> {out_file} ({kb} KB)")
        rendered += 1
    _save_plan(p, plan)
    print(f"Done: rendered {rendered} card(s).")


def cmd_preview(plan_path: Path) -> None:
    p, plan = _load_plan(plan_path)
    plan_dir = p.parent
    posts = plan.get("posts", [])
    print(f"=== Preview: {p} ({len(posts)} items) ===")
    print(f"{'ID':22s} | {'เวลา (UTC+7)':16s} | {'ชนิด':6s} | {'สถานะ':14s} | ไฟล์ / แคปชัน")
    print("-" * 100)
    errors = 0
    for item in posts:
        pid = item.get("id", "?")
        at_str = str(item.get("at", "now"))
        ptype = item.get("type", "photo")
        is_tpl = bool(item.get("draft_template"))
        if item.get("done"):
            st = "DONE"
        elif is_tpl:
            st = "TEMPLATE"
        else:
            try:
                dt = _parse_when(at_str)
                _validate_window(dt)
                if ptype == "photo":
                    img = _post_image_path(item, plan_dir)
                    if not img or not img.exists():
                        raise ValueError("missing PNG")
                    if img.stat().st_size > 4_000_000:
                        raise ValueError(">4MB")
                st = "READY"
            except Exception as e:
                st = f"ERR: {e}"
                errors += 1
        img_info = item.get("file") or ("(text)" if ptype == "text" else "-")
        cap1 = (item.get("caption") or "").splitlines()[0][:36] if item.get("caption") else ""
        print(f"{pid:22s} | {at_str:16s} | {ptype:6s} | {st:14s} | {img_info} | {cap1}")
    if errors:
        raise SystemExit(f"Found {errors} error(s) in preview.")


def cmd_post(plan_path: Path, post_id: str | None, post_all: bool, go: bool) -> None:
    p, plan = _load_plan(plan_path)
    plan_dir = p.parent
    if not post_id and not post_all:
        raise SystemExit("Specify --id <post_id> or --all")

    targets = []
    for item in plan.get("posts", []):
        if item.get("draft_template"):
            if post_id and item.get("id") == post_id:
                raise SystemExit(f"Refusing to publish draft_template '{post_id}'")
            continue
        if post_all or item.get("id") == post_id:
            targets.append(item)

    if not targets:
        raise SystemExit("No matching non-template posts found.")

    print("SCHEDULING/PUBLISHING (--go)" if go else "DRY RUN (add --go to send)")
    for item in targets:
        pid = item.get("id", "?")
        if item.get("done"):
            print(f"  skip   {pid} (already done)")
            continue
        res = publish_single_post(item, plan_dir, go=go)
        if not go:
            print(f"  ok     {pid} ({item.get('at')}, {item.get('type')})")
            continue
        item["done"] = {
            "id": (res or {}).get("id") or (res or {}).get("post_id"),
            "sent": datetime.now(TH).strftime("%Y-%m-%d %H:%M"),
        }
        _save_plan(p, plan)
        print(f"  sent   {pid} -> id={item['done']['id']}")


def cmd_list_scheduled() -> None:
    page_id, token = _get_fb_creds()
    res = graph_get(f"{page_id}/scheduled_posts", token,
                    fields="id,message,scheduled_publish_time,created_time", limit=50)
    data = res.get("data", [])
    print(f"Scheduled posts on Page {page_id}: {len(data)}")
    for post in data:
        ts = post.get("scheduled_publish_time")
        when_th = datetime.fromtimestamp(int(ts), tz=TH).strftime("%Y-%m-%d %H:%M") if ts else "?"
        msg = (post.get("message") or "").strip().splitlines()
        first = msg[0][:65] if msg else "(no caption)"
        print(f"  {when_th}  [{post.get('id')}]  {first}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Facebook Page social cards & publisher")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_ren = sub.add_parser("render")
    p_ren.add_argument("plan", type=Path)

    p_pre = sub.add_parser("preview")
    p_pre.add_argument("plan", type=Path)

    p_post = sub.add_parser("post")
    p_post.add_argument("plan", type=Path)
    p_post.add_argument("--id", dest="post_id")
    p_post.add_argument("--all", action="store_true", dest="post_all")
    p_post.add_argument("--go", action="store_true")

    sub.add_parser("list-scheduled")

    args = parser.parse_args()
    if args.cmd == "render":
        cmd_render(args.plan)
    elif args.cmd == "preview":
        cmd_preview(args.plan)
    elif args.cmd == "post":
        cmd_post(args.plan, args.post_id, args.post_all, args.go)
    elif args.cmd == "list-scheduled":
        cmd_list_scheduled()


if __name__ == "__main__":
    main()

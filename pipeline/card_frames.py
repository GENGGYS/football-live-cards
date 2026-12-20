"""Goal card from two frames of the match (user, 21 Dec 2026: like the "ฟุตบอลตัวจริง" page).

Top: a wide shot of the move, bottom: the scorer close up. Our own score bug and GOAL bug sit over the
broadcaster's; colours are boosted. All words go in the post caption, none on the picture.
Frames come from YouTube's free thumbnails of NBC Sports' goal clip (live_cards.clip_frames).
"""
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageFont

sys.path.insert(0, str(Path(__file__).resolve().parent))
import fb_social as fs  # noqa: E402

W, H, TOP_H, GAP = 1080, 1350, 660, 6
BUG_DARK, CLOCK_BG, GOAL_RED = (18, 20, 28), (60, 30, 110), (214, 48, 38)
SCOREBUG_CUT = 0.12  # NBC's score bug + sponsor strip run along the top 9-10 % of every frame


def green_share(im: Image.Image) -> float:
    """Share of pitch-green pixels: the widest shot of the three auto frames has the most grass."""
    hsv = im.resize((64, 36)).convert("HSV")
    n = 0
    for y in range(36):
        for x in range(64):
            h, s, v = hsv.getpixel((x, y))
            n += 50 < h < 110 and s > 70 and v > 60
    return n / (64 * 36)


def _grade(im: Image.Image) -> Image.Image:
    im = ImageEnhance.Color(im).enhance(1.25)
    im = ImageEnhance.Contrast(im).enhance(1.08)
    return im.filter(ImageFilter.UnsharpMask(2, 80, 2))


def _fit_wide(im: Image.Image, w: int, h: int) -> Image.Image:
    im = im.crop((0, int(im.height * SCOREBUG_CUT), im.width, im.height))
    sc = max(w / im.width, h / im.height)
    im = im.resize((int(im.width * sc), int(im.height * sc)), Image.Resampling.LANCZOS)
    x, y = (im.width - w) // 2, int((im.height - h) * 0.4)
    return im.crop((x, y, x + w, y + h))


def _fit_hero(im: Image.Image, w: int, h: int) -> Image.Image:
    """Upper two thirds of the curated thumbnail (the "Premier League" lockup sits bottom left), window on the
    busiest columns = the player (grass is smooth, a player has edges)."""
    y1 = int(im.height * 0.66)
    cw = min(im.width, int(y1 * w / h))
    ed = im.crop((0, 0, im.width, y1)).convert("L").filter(ImageFilter.FIND_EDGES).resize((128, 32))
    cols = [sum(ed.getpixel((x, y)) for y in range(32)) for x in range(128)]
    ww = max(1, int(cw / im.width * 128))
    best = max(range(0, 128 - ww + 1), key=lambda x: sum(cols[x:x + ww]))
    x0 = min(int(best / 128 * im.width), im.width - cw)
    return im.crop((x0, 0, x0 + cw, y1)).resize((w, h), Image.Resampling.LANCZOS)


def _score_bug(c: Image.Image, x: int, y: int, spec: dict, base_dir: Path):
    d = ImageDraw.Draw(c)
    fonts = fs._find_fonts_dir()
    big = ImageFont.truetype(str(fonts / "Kanit-ExtraBold.ttf"), 44)
    small = ImageFont.truetype(str(fonts / "Kanit-Bold.ttf"), 30)
    hc, ac = spec["home_code"], spec["away_code"]
    col = lambda k: tuple(fs.TEAM_COLORS.get(k, (90, 90, 90)))  # noqa: E731
    d.rounded_rectangle([x, y, x + 400, y + 62], 8, fill=BUG_DARK)
    d.rectangle([x, y, x + 100, y + 62], fill=col(hc))
    d.rectangle([x + 300, y, x + 400, y + 62], fill=col(ac))
    d.text((x + 50, y + 31), hc, font=big, fill="white", anchor="mm")
    d.text((x + 350, y + 31), ac, font=big, fill="white", anchor="mm")
    d.text((x + 200, y + 31), f"{spec['home_score']} - {spec['away_score']}", font=big, fill="white", anchor="mm")
    d.rounded_rectangle([x + 110, y + 62, x + 290, y + 104], 6, fill=CLOCK_BG)
    d.text((x + 200, y + 83), spec["minute"], font=small, fill="white", anchor="mm")


def _goal_bug(c: Image.Image, x: int, y: int, spec: dict, base_dir: Path):
    d = ImageDraw.Draw(c)
    fonts = fs._find_fonts_dir()
    big = ImageFont.truetype(str(fonts / "Kanit-ExtraBold.ttf"), 44)
    small = ImageFont.truetype(str(fonts / "Kanit-Bold.ttf"), 30)
    code = spec["scorer_code"]
    d.rounded_rectangle([x, y, x + 300, y + 62], 8, fill=GOAL_RED)
    d.text((x + 20, y + 31), "GOAL", font=big, fill="white", anchor="lm")
    fs._paste_mini_crest(c, x + 250, y + 31, 52, code, tuple(fs.TEAM_COLORS.get(code, (90, 90, 90))), base_dir)
    d.rounded_rectangle([x + 110, y + 62, x + 190, y + 104], 6, fill=CLOCK_BG)
    d.text((x + 150, y + 83), spec["minute"], font=small, fill="white", anchor="mm")


def render_goal_frames(spec: dict, out_path: Path, base_dir: Path) -> None:
    """spec: wide, hero (image paths), home_code, away_code, home_score, away_score, minute, scorer_code."""
    wide = Image.open(spec["wide"]).convert("RGB")
    hero = Image.open(spec["hero"]).convert("RGB")
    c = Image.new("RGB", (W, H), (10, 12, 16))
    c.paste(_grade(_fit_wide(wide, W, TOP_H)), (0, 0))
    c.paste(_grade(_fit_hero(hero, W, H - TOP_H - GAP)), (0, TOP_H + GAP))
    c = c.convert("RGBA")
    _score_bug(c, 28, 28, spec, base_dir)
    _goal_bug(c, 28, TOP_H + GAP + 28, spec, base_dir)
    logo = fs._find_channel_logo()
    if logo:
        lg = Image.open(logo).convert("RGBA")
        lg.thumbnail((86, 86), Image.Resampling.LANCZOS)
        c.alpha_composite(lg, (W - 110, 24))
    out_path.parent.mkdir(parents=True, exist_ok=True)
    c.convert("RGB").save(out_path, "PNG")

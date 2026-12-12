"""Extra live cards (plan S): starting XI, league table, red card. 1080x1350.

12 Dec 2026: rebuilt from Gemini design references the user asked for
(social_posts/live_mockups/gemini_refs/*.jpeg) - full-bleed real photo, huge ExtraBold Thai headline,
slanted bars, gold/red accents, navy table. Needs only fb_social.py.
"""
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter

sys.path.insert(0, str(Path(__file__).resolve().parent))
import fb_social as fs  # noqa: E402

W, H = 1080, 1350
DARK = (10, 12, 18)
GOLD = (222, 180, 92)
RED = (214, 24, 32)
NAVY = (14, 28, 54)
NAVY2 = (22, 40, 72)
WHITE = (255, 255, 255)
XB = "Kanit ExtraBold"


def _col(code: str) -> tuple:
    return tuple(fs.TEAM_COLORS.get(code, (60, 70, 90)))


def _st(name, size, color, align=5, outline=0, oc=(0, 0, 0), shadow=0, font="Kanit", italic=False, bold=-1):
    s = fs._style_line(name, size, color, align=align, outline_color=oc, outline=outline, shadow=shadow,
                       bold=bold, margin_lr=0, fontname=font)
    return s.replace(f",{bold},0,0,0,", f",{bold},{-1 if italic else 0},0,0,", 1)


def _ev(style, x, y, text, tags="", layer=3):
    return f"Dialogue: {layer},0:00:00.00,0:00:05.00,{style},,0,0,0,,{{\\pos({x},{y}){tags}}}{fs._ass_escape(text)}"


def _photo(spec: dict, base_dir: Path, w: int, h: int, fallback: str | None, fx=0.5, fy=0.3,
           crest_at=(0.62, 0.38)) -> Image.Image:
    p = spec.get("photo")
    if p and (base_dir / p).exists():
        return fs._cover_crop(Image.open(base_dir / p).convert("RGBA"), w, h,
                              focus_x=spec.get("focus_x", fx), focus_y=spec.get("focus_y", fy))
    col = _col(fallback) if fallback else (40, 50, 70)
    im = fs._gradient_bg(w, h, tuple(min(255, c + 25) for c in col), tuple(c // 4 for c in col),
                         glow_rgb=WHITE, glow_center=crest_at, stripes=True, grain=3.0, seed=7).convert("RGBA")
    logo = fs._find_club_logo(fallback, base_dir) if fallback else None
    if logo:
        cr = Image.open(logo).convert("RGBA")
        cr.thumbnail((int(min(w, h) * 0.5),) * 2, Image.Resampling.LANCZOS)
        im.alpha_composite(cr, (int(w * crest_at[0]) - cr.width // 2, int(h * crest_at[1]) - cr.height // 2))
    return im


def _grad(w, h, rgb, a0, a1, horizontal=False, power=1.0) -> Image.Image:
    g = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(g)
    n = w if horizontal else h
    for i in range(n):
        t = (i / max(1, n - 1)) ** power
        a = int(a0 + (a1 - a0) * t)
        if horizontal:
            d.line([(i, 0), (i, h)], fill=rgb + (a,))
        else:
            d.line([(0, i), (w, i)], fill=rgb + (a,))
    return g


def _badge(bg: Image.Image, x=40, y=34, size=124):
    logo = fs._find_channel_logo()
    if not logo:
        return
    ring = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    ImageDraw.Draw(ring).ellipse([0, 0, size - 1, size - 1], fill=GOLD + (255,))
    bg.alpha_composite(ring, (x, y))
    lg = Image.open(logo).convert("RGBA")
    lg.thumbnail((size - 10, size - 10), Image.Resampling.LANCZOS)
    bg.alpha_composite(lg, (x + (size - lg.width) // 2, y + (size - lg.height) // 2))


def _para(d: ImageDraw.ImageDraw, x0, y0, x1, y1, fill, slant=14):
    d.polygon([(x0 + slant, y0), (x1 + slant, y0), (x1 - slant, y1), (x0 - slant, y1)], fill=fill)


def _shadow_layer(size, draw_fn, blur=8, alpha=150) -> Image.Image:
    lay = Image.new("RGBA", size, (0, 0, 0, 0))
    draw_fn(ImageDraw.Draw(lay), (0, 0, 0, alpha))
    return lay.filter(ImageFilter.GaussianBlur(blur))


def _crest(bg, cx, cy, d, code, base_dir):
    fs._paste_mini_crest(bg, cx, cy, d, code, _col(code), base_dir)


def _credit(spec, events, y=1336, color_style="Credit"):
    if spec.get("credit"):
        events.append(_ev(color_style, W - 24, y, f"ภาพ: {spec['credit']}"))


def _depth(pos: str) -> int:
    p = pos.upper()
    if p.startswith("G"):
        return 0
    if p in ("RB", "LB", "RWB", "LWB", "D") or p.startswith("CD") or p.startswith("CB"):
        return 1
    if p.startswith("DM") or p in ("LM", "RM", "CM", "M") or p.startswith("CM"):
        return 2
    if p.startswith("AM") or p in ("LW", "RW"):
        return 3
    return 4


def _lateral(pos: str) -> int:
    p = pos.upper()
    if p.endswith("-L") or p in ("LB", "LWB", "LM", "LW"):
        return -1
    if p.endswith("-R") or p in ("RB", "RWB", "RM", "RW"):
        return 1
    return 0


# ---------- starting XI (ref: hero photo right, headline + numbered bars left) ----------

def render_lineup(spec: dict, out_path: Path, base_dir: Path) -> None:
    """spec: team_code, team_name, opp_code, opp_name, ko ('22:00'), league_line, formation,
    starters [{name, num, pos}], bench [names], photo, credit."""
    code, col = spec["team_code"], _col(spec["team_code"])
    deep = tuple(max(0, int(c * 0.35)) for c in col)
    bg = Image.new("RGBA", (W, H), DARK + (255,))
    # photo on the right 70% so the player stands beside the list (ref), club colour fills the left
    bg.alpha_composite(fs._gradient_bg(W, H, tuple(min(255, int(c * 0.7)) for c in col), DARK, glow_rgb=col,
                                       glow_center=(0.2, 0.3), stripes=True, grain=3.0, seed=5).convert("RGBA"))
    pw = int(W * 0.72)
    ph = _photo(spec, base_dir, pw, H, code, fx=0.5, fy=0.25, crest_at=(0.6, 0.5))
    ph.putalpha(Image.eval(_grad(pw, H, (0, 0, 0), 0, 255, horizontal=True, power=0.45).split()[3], lambda a: a))
    bg.alpha_composite(ph, (W - pw, 0))
    bg.alpha_composite(_grad(W, H, deep, 200, 0, horizontal=True, power=1.6))
    bg.alpha_composite(_grad(W, 380, DARK, 0, 235), (0, H - 380))
    d = ImageDraw.Draw(bg)
    # top strip + gold edge slash
    _para(d, 190, 44, 1040, 114, deep + (235,), slant=18)
    d.polygon([(0, 0), (34, 0), (0, 60)], fill=GOLD + (255,))
    d.polygon([(W - 40, H - 120), (W, H - 190), (W, H - 120)], fill=GOLD + (255,))
    _badge(bg)
    d.line([(200, 114), (1020, 114)], fill=GOLD + (255,), width=3)
    ev = [_ev("Top", 620, 79, f"MATCHDAY  •  {spec['team_name']} vs {spec['opp_name']}")]
    # headline: huge Thai word with gold rim + deep shadow, then STARTING XI (ref)
    ev += [_ev("HeadSh", 78, 312, "ตัวจริง"), _ev("Head", 68, 300, "ตัวจริง"),
           _ev("SubSh", 80, 420, "STARTING XI"), _ev("Sub", 76, 416, "STARTING XI")]
    # VS bar
    vy = 470
    opp_col = _col(spec["opp_code"])
    _para(d, 70, vy, 200, vy + 92, col + (255,), slant=16)
    _para(d, 200, vy, 330, vy + 92, opp_col + (255,), slant=16)
    _para(d, 330, vy, 610, vy + 92, (16, 18, 26, 240), slant=16)
    for xa, xb in ((70, 610),):
        d.line([(xa + 16, vy), (xb + 16, vy)], fill=GOLD + (255,), width=3)
        d.line([(xa - 16, vy + 92), (xb - 16, vy + 92)], fill=GOLD + (255,), width=3)
    _crest(bg, 130, vy + 46, 74, code, base_dir)
    _crest(bg, 270, vy + 46, 74, spec["opp_code"], base_dir)
    ev += [_ev("VS", 200, vy + 46, "VS"), _ev("KO", 360, vy + 32, f"คิกออฟ {spec['ko']} น."),
           _ev("Form", 360, vy + 70, f"FORMATION: {spec['formation']}")]
    # 11 bars
    st = sorted(spec["starters"], key=lambda p: (_depth(p["pos"]), -_lateral(p["pos"])))
    y0, rh = 588, 62
    for i, p in enumerate(st[:11]):
        y = y0 + i * rh
        _para(d, 82, y - 2, 158, y + 54, GOLD + (255,), slant=10)
        _para(d, 85, y + 1, 155, y + 51, col + (255,), slant=10)
        _para(d, 158, y, 530, y + 52, (12, 13, 18, 235), slant=10)
        _para(d, 158, y, 530, y + 20, (30, 32, 42, 255), slant=10)
        d.ellipse([494, y + 20, 506, y + 32], fill=GOLD + (255,))
        ev += [_ev("Num", 120, y + 26, str(p.get("num", ""))), _ev("PName", 180, y + 26, p["name"])]
    # bottom band: bench
    d.rectangle([0, 1282, W, H], fill=(8, 9, 12, 255))
    d.line([(0, 1282), (W, 1282)], fill=GOLD + (255,), width=3)
    fonts = fs._find_fonts_dir()
    cur = ""
    for b in spec.get("bench", []):
        nxt = f"{cur}, {b}" if cur else b
        if fs._approx_width("ตัวสำรอง: " + nxt, 24, fonts, "Kanit") > 1010:
            break
        cur = nxt
    if cur:
        ev.append(_ev("BenchK", 36, 1304, "ตัวสำรอง:"))
        ev.append(_ev("Bench", 160, 1304, cur))
    ev.append(_ev("Meta", 36, 1334, spec.get("league_line", "")))
    _credit(spec, ev, y=1336)
    styles = [
        _st("Top", 32, WHITE, bold=-1),
        _st("HeadSh", 220, (70, 0, 4), align=4, font=XB, outline=6, oc=(70, 0, 4)),
        _st("Head", 220, WHITE, align=4, font=XB, outline=5, oc=GOLD),
        _st("SubSh", 80, (40, 0, 0), align=4, font=XB, italic=True),
        _st("Sub", 80, WHITE, align=4, font=XB, italic=True, outline=1.5, oc=(200, 200, 205)),
        _st("VS", 34, WHITE, font=XB),
        _st("KO", 36, WHITE, align=4, font=XB),
        _st("Form", 24, (225, 225, 230), align=4, bold=-1),
        _st("Num", 36, WHITE, font=XB),
        _st("PName", 40, WHITE, align=4, font=XB),
        _st("BenchK", 24, GOLD, align=4, bold=-1),
        _st("Meta", 18, (170, 150, 110), align=4, bold=0),
        _st("Bench", 24, (230, 230, 235), align=4, bold=0),
        _st("Credit", 17, (150, 156, 166), align=6, bold=0),
    ]
    fs._run_libass(bg, styles, ev, W, H, out_path, fonts)


# ---------- red card (ref: photo, diagonal dark panel, big tilted red card, scoreboard bar) ----------

def render_redcard(spec: dict, out_path: Path, base_dir: Path) -> None:
    """spec: league, minute, player, team_name, hero_code, home/away code/name/score, photo, credit."""
    bg = Image.new("RGBA", (W, H), DARK + (255,))
    bg.alpha_composite(_photo(spec, base_dir, W, H, spec["hero_code"], fx=0.4, fy=0.3, crest_at=(0.32, 0.36)))
    bg.alpha_composite(_grad(W, 620, DARK, 0, 245, power=1.3), (0, H - 620))
    bg.alpha_composite(_grad(W, 200, (0, 0, 0), 150, 0), (0, 0))
    panel = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    ImageDraw.Draw(panel).polygon([(760, 0), (W, 0), (W, H), (420, H)], fill=(12, 8, 10, 175))
    ImageDraw.Draw(panel).line([(770, 0), (430, H)], fill=RED + (220,), width=5)
    bg.alpha_composite(panel)
    _badge(bg)
    d = ImageDraw.Draw(bg)
    d.rounded_rectangle([340, 44, 740, 96], 10, fill=(12, 12, 16, 230))
    ev = [_ev("LiveR", 530, 70, "LIVE ALERT"), _ev("LiveW", 538, 70, "/  รายงานสด")]
    # big red card tile
    cw, chh = 290, 380
    tile = Image.new("RGBA", (cw + 80, chh + 80), (0, 0, 0, 0))
    td = ImageDraw.Draw(tile)
    td.rounded_rectangle([40, 50, cw + 40, chh + 50], 26, fill=(0, 0, 0, 140))
    tile = tile.filter(ImageFilter.GaussianBlur(10))
    td = ImageDraw.Draw(tile)
    td.rounded_rectangle([30, 30, cw + 30, chh + 30], 26, fill=RED + (255,), outline=(255, 120, 120, 255), width=4)
    tile = tile.rotate(-8, resample=Image.Resampling.BICUBIC, expand=True)
    tx, ty = 640, 210
    bg.alpha_composite(tile, (tx, ty))
    ev += [_ev("Tile", tx + tile.width // 2, ty + tile.height // 2 - 30, "RED", "\\frz8"),
           _ev("Tile", tx + tile.width // 2 + 8, ty + tile.height // 2 + 40, "CARD", "\\frz8"),
           _ev("TileMin", tx + tile.width // 2 + 14, ty + tile.height // 2 + 112, spec.get("minute", ""), "\\frz8")]
    # "ใบแดง!" on a slanted red strip
    _para(d, 470, 690, 1080, 830, RED + (255,), slant=30)
    d.polygon([(470 + 30, 690), (1080, 690), (1080, 700), (470 + 28, 700)], fill=(255, 255, 255, 60))
    ev += [_ev("BigSh", 778, 766, "ใบแดง!", "\\frz4"), _ev("Big", 772, 760, "ใบแดง!", "\\frz4"),
           _ev("Min", 1000, 880, f"นาทีที่ {spec.get('minute', '').replace(chr(39), '')}", "\\frz4")]
    # player block
    info = "  •  ".join(x for x in (f"หมายเลข {spec['num']}" if spec.get("num") else "", spec.get("pos_th", ""),
                                     spec["team_name"]) if x)
    ev += [_ev("Name", 540, 985, spec["player"]), _ev("Line", 540, 1052, info),
           _ev("Line", 540, 1098, "โดนใบแดงไล่ออกจากสนาม")]
    # scoreboard bar
    y0 = 1160
    d.rounded_rectangle([50, y0, W - 50, y0 + 100], 14, fill=(18, 20, 28, 245), outline=(70, 74, 90, 255), width=2)
    for side, x0, x1 in (("home", 50, 150), ("away", W - 150, W - 50)):
        c = spec[f"{side}_code"]
        d.rounded_rectangle([x0, y0, x1, y0 + 100], 14, fill=_col(c) + (255,))
        _crest(bg, (x0 + x1) // 2, y0 + 50, 78, c, base_dir)
    for x, s in ((400, spec["home_score"]), (680, spec["away_score"])):
        _para(d, x - 46, y0 + 8, x + 46, y0 + 92, (245, 245, 245, 255), slant=12)
        ev.append(_ev("SB", x, y0 + 50, str(s)))
    d.rounded_rectangle([490, y0 - 22, 590, y0 + 14], 8, fill=RED + (255,))
    ev += [_ev("LiveT", 540, y0 - 4, "LIVE"), _ev("Mid", 540, y0 + 46, f"{spec['home_score']} - {spec['away_score']}"),
           _ev("MidMin", 540, y0 + 82, f"{spec.get('minute', '')}  ·  {spec.get('league', '')}"),
           _ev("TeamL", 335, y0 + 40, spec["home_name"]), _ev("TeamR", 745, y0 + 40, spec["away_name"]),
           _ev("EnL", 335, y0 + 76, spec.get("home_en", "").upper()), _ev("EnR", 745, y0 + 76, spec.get("away_en", "").upper())]
    d.rounded_rectangle([400, y0 + 100, 680, y0 + 146], 10, fill=(30, 32, 42, 255))
    ev.append(_ev("Ten", 540, y0 + 123, "เหลือผู้เล่น 10 คน"))
    _credit(spec, ev, y=1336)
    styles = [
        _st("LiveR", 30, (255, 60, 60), align=6, font=XB),
        _st("LiveW", 30, WHITE, align=4, bold=-1),
        _st("EnL", 18, (170, 175, 190), align=6, bold=0),
        _st("EnR", 18, (170, 175, 190), align=4, bold=0),
        _st("Tile", 92, WHITE, font=XB),
        _st("TileMin", 64, WHITE, font=XB),
        _st("BigSh", 150, (60, 0, 0), font=XB, italic=True),
        _st("Big", 150, WHITE, font=XB, italic=True),
        _st("Min", 56, WHITE, align=6, font=XB, italic=True, outline=2),
        _st("Name", 110, WHITE, font=XB, outline=3, shadow=3),
        _st("Line", 34, (235, 235, 240), bold=0, outline=2),
        _st("SB", 60, (20, 20, 26), font=XB),
        _st("LiveT", 24, WHITE, font=XB),
        _st("Mid", 40, WHITE, font=XB),
        _st("MidMin", 20, (190, 195, 205), bold=0),
        _st("TeamL", 30, WHITE, align=6, bold=-1),
        _st("TeamR", 30, WHITE, align=4, bold=-1),
        _st("Ten", 24, WHITE, bold=-1),
        _st("Credit", 17, (150, 156, 166), align=6, bold=0),
    ]
    fs._run_libass(bg, styles, ev, W, H, out_path, fs._find_fonts_dir())


# ---------- league table (ref: photo top, huge headline, navy table, glowing highlight rows) ----------

def render_table(spec: dict, out_path: Path, base_dir: Path) -> None:
    """spec: league, subtitle, rows [{rank, code, name, p, gd, pts, move}] (20), highlight [codes],
    zones {cl, rel}, photo, credit."""
    bg = Image.new("RGBA", (W, H), NAVY + (255,))
    bg.alpha_composite(_photo(spec, base_dir, W, 470, (spec.get("highlight") or [None])[0], fx=0.5, fy=0.35))
    bg.alpha_composite(_grad(W, 260, NAVY, 0, 255, power=1.2), (0, 210))
    bg.alpha_composite(_grad(W, 160, (0, 0, 0), 140, 0), (0, 0))
    _badge(bg)
    lay = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(lay)
    ev = [_ev("League", 540, 148, spec["league"]),
          _ev("HeadSh", 546, 246, "ตารางคะแนน"), _ev("Head", 540, 240, "ตารางคะแนน")]
    _para(d, 330, 312, 750, 362, (16, 32, 66, 240), slant=16)
    d.line([(340, 362), (740, 362)], fill=(80, 140, 230, 255), width=3)
    ev.append(_ev("Sub", 540, 337, spec["subtitle"]))
    # header
    hy = 386
    _para(d, 60, hy, 1020, hy + 62, (20, 38, 76, 255), slant=12)
    cols = {"rank": 136, "name": 260, "p": 664, "gd": 800, "pts": 936}
    ev += [_ev("Hd", 136, hy + 22, "อันดับ"), _ev("Hd", 360, hy + 22, "ทีม"), _ev("Hd", 664, hy + 22, "แข่ง"),
           _ev("Hd", 800, hy + 22, "ได้-เสีย"), _ev("Hd", 936, hy + 22, "แต้ม"),
           _ev("Hd2", 136, hy + 46, "POS"), _ev("Hd2", 360, hy + 46, "TEAM"), _ev("Hd2", 664, hy + 46, "P"),
           _ev("Hd2", 800, hy + 46, "GD"), _ev("Hd2", 936, hy + 46, "PTS")]
    rows = spec["rows"][:20]
    top, rh = 462, 43
    hl = set(spec.get("highlight", []))
    zones = spec.get("zones", {"cl": 4, "rel": 18})
    crests, glows = [], []
    for i, r in enumerate(rows):
        y0 = top + i * rh
        cy = y0 + rh // 2
        d.rectangle([76, y0 + 2, 1006, y0 + rh - 2], fill=(NAVY2 if i % 2 == 0 else (18, 34, 62)) + (235,))
        for x in (196, 596, 732, 868):
            d.line([(x, y0 + 4), (x, y0 + rh - 4)], fill=(60, 80, 120, 140), width=1)
        tick = (40, 200, 90) if r["rank"] <= zones["cl"] else (220, 40, 40) if r["rank"] >= zones["rel"] else None
        if tick:
            d.rectangle([76, y0 + 2, 86, y0 + rh - 2], fill=tick + (255,))
        if r["code"] in hl:
            mv = r.get("move", 0)
            gc = (230, 50, 40) if mv < 0 else GOLD
            glows.append((y0, gc))
        crests.append((222, cy, r["code"]))
        sfx = "H" if r["code"] in hl else ""
        ev += [_ev("Rk" + sfx, cols["rank"], cy, str(r["rank"])), _ev("Tm" + sfx, cols["name"], cy, r["name"]),
               _ev("Nm" + sfx, cols["p"], cy, str(r["p"])),
               _ev("Nm" + sfx, cols["gd"], cy, f"{r['gd']:+d}" if r["gd"] else "0"),
               _ev("Pt" + sfx, cols["pts"], cy, str(r["pts"]))]
        mv = r.get("move", 0)
        if mv:
            ev.append(_ev("Up" if mv > 0 else "Down", 560, cy, f"{'▲' if mv > 0 else '▼'} {mv:+d}"))
    for y0, gc in glows:  # coloured glow + border on the teams that played tonight
        g = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        ImageDraw.Draw(g).rectangle([70, y0 - 2, 1012, y0 + rh + 2], outline=gc + (255,), width=8)
        lay.alpha_composite(g.filter(ImageFilter.GaussianBlur(8)))
        d.rectangle([76, y0 + 2, 1006, y0 + rh - 2], fill=tuple(int(c * 0.35) for c in gc) + (255,))
        d.rectangle([76, y0 + 2, 1006, y0 + rh - 2], outline=gc + (255,), width=3)
    bg.alpha_composite(lay)
    for x, y, c in crests:
        _crest(bg, x, y, 36, c, base_dir)
    ev.append(_ev("Note", 76, 1336, "เขียว = โซนแชมเปียนส์ลีก  ·  แดง = โซนตกชั้น", layer=3))
    _credit(spec, ev, y=1336)
    styles = [
        _st("League", 44, WHITE, font=XB, outline=2.5, shadow=2),
        _st("HeadSh", 130, (0, 0, 0), font=XB),
        _st("Head", 130, (248, 248, 250), font=XB, outline=4, oc=(150, 160, 175)),
        _st("Sub", 28, WHITE, bold=-1),
        _st("Hd", 24, WHITE, bold=-1),
        _st("Hd2", 16, (150, 170, 200), bold=0),
        _st("Rk", 27, WHITE, bold=-1), _st("Tm", 28, WHITE, align=4, bold=-1),
        _st("Nm", 27, (225, 230, 240), bold=0), _st("Pt", 29, WHITE, font=XB),
        _st("RkH", 28, WHITE, font=XB), _st("TmH", 29, WHITE, align=4, font=XB),
        _st("NmH", 28, WHITE, bold=-1), _st("PtH", 31, WHITE, font=XB),
        _st("Up", 24, (60, 220, 110), font=XB, outline=1.5),
        _st("Down", 24, (255, 80, 70), font=XB, outline=1.5),
        _st("Note", 17, (150, 165, 190), align=4, bold=0),
        _st("Credit", 17, (150, 165, 190), align=6, bold=0),
    ]
    fs._run_libass(bg, styles, ev, W, H, out_path, fs._find_fonts_dir())

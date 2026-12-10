"""Extra live cards (plan S, 10 Dec 2026): starting XI, league table, red card. 1080x1350, same look as card_fulltime.

Needs only fb_social.py + card_fulltime.py, so the cloud watcher can use it.
"""
import sys
from pathlib import Path

from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parent))
import fb_social as fs  # noqa: E402
from card_fulltime import render_fulltime, INK, CREAM, DARK  # noqa: E402

W, H = 1080, 1350
MUTED = (150, 156, 166)


def _brand(bg: Image.Image, events: list):
    logo = fs._find_channel_logo()
    if logo:
        lg = Image.open(logo).convert("RGBA")
        lg.thumbnail((92, 92), Image.Resampling.LANCZOS)
        bg.alpha_composite(lg, (40, 36))
    events.append(fs._ev("Brand", 148, 82, "ฟุตบอลมีเรื่อง", 3))


def _base(col: tuple, spec: dict | None = None, base_dir: Path | None = None, dark: int = 150) -> Image.Image:
    """Real match photo full-bleed (darkened so text reads), else team-colour gradient."""
    ph = (spec or {}).get("photo")
    if ph and base_dir and (base_dir / ph).exists():
        im = fs._cover_crop(Image.open(base_dir / ph).convert("RGBA"), W, H, focus_x=spec.get("focus_x", 0.5), focus_y=0.3)
        shade = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        sd = ImageDraw.Draw(shade)
        for y in range(H):  # darker at top (title) and bottom, a little lighter in the middle
            t = abs(y / H - 0.5) * 2
            sd.line([(0, y), (W, y)], fill=DARK + (int(dark + (235 - dark) * t ** 1.6),))
        im.alpha_composite(shade)
        return im
    bg = fs._gradient_bg(W, H, tuple(min(255, c // 2 + 20) for c in col), DARK, glow_rgb=col,
                         glow_center=(0.5, 0.25), stripes=False, grain=3.0, seed=11).convert("RGBA")
    return bg


# ---------- starting XI ----------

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
    if p.endswith("-L") or p in ("LB", "LWB", "LM", "LW") or p.startswith("L"):
        return -1
    if p.endswith("-R") or p in ("RB", "RWB", "RM", "RW") or p.startswith("R"):
        return 1
    return 0


def lineup_rows(starters: list[dict], formation: str) -> list[list[dict]]:
    """starters: [{name, num, pos}] -> rows from goalkeeper up, each row left->right."""
    gk = [p for p in starters if _depth(p["pos"]) == 0][:1]
    out = sorted([p for p in starters if p not in gk], key=lambda p: (_depth(p["pos"]), _lateral(p["pos"])))
    try:
        counts = [int(x) for x in formation.split("-")]
    except ValueError:
        counts = []
    if sum(counts) != len(out):
        counts = [4, 3, 3] if len(out) == 10 else [len(out)]
    rows, i = [gk], 0
    for c in counts:
        rows.append(sorted(out[i:i + c], key=lambda p: _lateral(p["pos"])))
        i += c
    return rows


def render_lineup(spec: dict, out_path: Path, base_dir: Path) -> None:
    """spec: league, team_code, team_name, opp_name, venue_line (e.g. 'พบ ลีดส์ · เสาร์ 12 ธ.ค. 22:00'),
    formation, starters [{name(th), num, pos}], bench [name(th)], coach (optional)."""
    code = spec["team_code"]
    col = tuple(fs.TEAM_COLORS.get(code, (60, 70, 90)))
    bg = _base(col, spec, base_dir, dark=120)
    d, events = ImageDraw.Draw(bg), []
    _brand(bg, events)
    fs._paste_mini_crest(bg, W - 100, 82, 110, code, col, base_dir)

    events += [fs._ev("Kicker", 540, 190, spec["league"], 3),
               fs._ev("Title", 540, 262, f"11 ตัวจริง {spec['team_name']}", 3),
               fs._ev("Sub", 540, 330, f"{spec['venue_line']}  ·  แผน {spec['formation']}", 3)]

    # pitch (attacking upwards)
    px0, py0, px1, py1 = 70, 380, 1010, 1180
    pitch = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    pd = ImageDraw.Draw(pitch)
    pd.rounded_rectangle([px0, py0, px1, py1], 18, fill=(255, 255, 255, 14), outline=(255, 255, 255, 70), width=3)
    pd.line([(px0, py0 + 2), (px1, py0 + 2)], fill=(255, 255, 255, 70), width=3)
    pd.arc([540 - 120, py0 - 120, 540 + 120, py0 + 120], 0, 180, fill=(255, 255, 255, 70), width=3)
    pd.rectangle([540 - 230, py1 - 170, 540 + 230, py1], outline=(255, 255, 255, 70), width=3)
    pd.rectangle([540 - 100, py1 - 62, 540 + 100, py1], outline=(255, 255, 255, 70), width=3)
    bg.alpha_composite(pitch)

    rows = lineup_rows(spec["starters"], spec["formation"])
    n = len(rows)
    for r, row in enumerate(rows):
        y = py1 - 75 - r * (py1 - py0 - 150) / max(1, n - 1)
        for k, p in enumerate(row):
            x = px0 + (px1 - px0) * (k + 1) / (len(row) + 1)
            rad = 38
            d.ellipse([x - rad, y - rad - 14, x + rad, y + rad - 14], fill=CREAM + (255,), outline=col + (255,), width=6)
            events.append(fs._ev("Num", int(x), int(y - 14), str(p.get("num", "")), 4))
            events.append(fs._ev("Name", int(x), int(y + 46), p["name"], 4))

    # bench
    d.rectangle([0, 1205, W, H], fill=(10, 12, 16, 255))
    d.rectangle([0, 1205, W, 1211], fill=col + (255,))
    bench, lines, cur = spec.get("bench", []), [], ""
    fonts = fs._find_fonts_dir()
    for b in bench:
        nxt = f"{cur} · {b}" if cur else b
        if fs._approx_width(nxt, 28, fonts, "Kanit") > 860 and cur:
            lines.append(cur)
            cur = b
        else:
            cur = nxt
    if cur:
        lines.append(cur)
    events.append(fs._ev("BenchH", 60, 1250, "สำรอง", 3))
    for i, ln in enumerate(lines[:2]):
        events.append(fs._ev("Bench", 180, 1250 + i * 40, ln, 3))
    if spec.get("credit"):
        events.append(fs._ev("Credit", W - 36, 1326, f"ภาพ: {spec['credit']}", 3))
    styles = [
        fs._style_line("Brand", 40, (255, 255, 255), align=4, outline=2, bold=-1),
        fs._style_line("Kicker", 30, (220, 224, 232), align=5, bold=0),
        fs._style_line("Title", 66, (255, 255, 255), align=5, bold=-1, outline=2),
        fs._style_line("Sub", 32, (235, 228, 210), align=5, bold=0),
        fs._style_line("Num", 38, INK, align=5, bold=-1, margin_lr=0),
        fs._style_line("Name", 29, (255, 255, 255), align=5, bold=-1, outline=2.5, margin_lr=0),
        fs._style_line("BenchH", 30, tuple(min(255, c + 90) for c in col), align=4, bold=-1, margin_lr=0),
        fs._style_line("Bench", 28, (215, 220, 228), align=4, bold=0, margin_lr=0),
        fs._style_line("Credit", 22, MUTED, align=6, bold=0, margin_lr=0),
    ]
    fs._run_libass(bg, styles, events, W, H, out_path, fonts)


# ---------- league table ----------

def render_table(spec: dict, out_path: Path, base_dir: Path) -> None:
    """spec: league, subtitle, rows [{rank, code, name, p, gd, pts, move(+n/-n/0)}] (up to 20),
    highlight [codes], zones {cl: 4, rel: 18} (rank thresholds for colour ticks)."""
    bg = _base((40, 60, 110), spec, base_dir, dark=175)
    lay = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d, events = ImageDraw.Draw(lay), []
    _brand(bg, events)
    events += [fs._ev("Title", 540, 190, f"ตาราง{spec['league']}", 3),
               fs._ev("Sub", 540, 250, spec["subtitle"], 3)]
    rows = spec["rows"][:20]
    top, rh = 330, 49
    hl = set(spec.get("highlight", []))
    zones = spec.get("zones", {"cl": 4, "rel": 18})
    events += [fs._ev("Hd", 650, top - 24, "แข่ง", 3), fs._ev("Hd", 790, top - 24, "ได้เสีย", 3),
               fs._ev("Hd", 950, top - 24, "แต้ม", 3)]
    crests = []
    for i, r in enumerate(rows):
        y0 = top + i * rh
        cy = y0 + rh // 2
        col = tuple(fs.TEAM_COLORS.get(r["code"], (120, 120, 120)))
        if r["code"] in hl:
            d.rectangle([40, y0 + 2, W - 40, y0 + rh - 2], fill=col + (230,))
        elif i % 2 == 0:
            d.rectangle([40, y0 + 2, W - 40, y0 + rh - 2], fill=(255, 255, 255, 18))
        tick = (40, 170, 110) if r["rank"] <= zones["cl"] else (214, 48, 38) if r["rank"] >= zones["rel"] else None
        if tick:
            d.rectangle([40, y0 + 2, 48, y0 + rh - 2], fill=tick + (255,))
        crest_at = (170, cy, r["code"], col)
        crests.append(crest_at)
        st = "RowH" if r["code"] in hl else "Row"
        mv = r.get("move", 0)
        events += [fs._ev(st + "C", 95, cy, str(r["rank"]), 3), fs._ev(st, 210, cy, r["name"], 3),
                   fs._ev(st + "C", 650, cy, str(r["p"]), 3),
                   fs._ev(st + "C", 790, cy, f"{r['gd']:+d}" if r["gd"] else "0", 3),
                   fs._ev("PtsH" if r["code"] in hl else "Pts", 950, cy, str(r["pts"]), 3)]
        if mv:
            events.append(fs._ev("Up" if mv > 0 else "Down", 560, cy, f"{'▲' if mv > 0 else '▼'}{abs(mv)}", 3))
    bg.alpha_composite(lay)
    for x, y, c, col in crests:
        fs._paste_mini_crest(bg, x, y, 40, c, col, base_dir)
    note = "เขียว = โซนแชมเปียนส์ลีก · แดง = โซนตกชั้น" + (f"  ·  ภาพ: {spec['credit']}" if spec.get("credit") else "")
    events.append(fs._ev("Credit", W - 40, 1326, note, 3))
    styles = [
        fs._style_line("Brand", 40, (255, 255, 255), align=4, outline=2, bold=-1),
        fs._style_line("Title", 62, (255, 255, 255), align=5, bold=-1, outline=2),
        fs._style_line("Sub", 32, (235, 228, 210), align=5, bold=0),
        fs._style_line("Hd", 24, MUTED, align=5, bold=0, margin_lr=0),
        fs._style_line("Row", 30, (225, 229, 236), align=4, bold=0, margin_lr=0),
        fs._style_line("RowC", 30, (225, 229, 236), align=5, bold=0, margin_lr=0),
        fs._style_line("RowH", 31, (255, 255, 255), align=4, bold=-1, margin_lr=0, outline=1.5),
        fs._style_line("RowHC", 31, (255, 255, 255), align=5, bold=-1, margin_lr=0, outline=1.5),
        fs._style_line("Pts", 32, (255, 255, 255), align=5, bold=-1, margin_lr=0),
        fs._style_line("PtsH", 34, (255, 255, 255), align=5, bold=-1, margin_lr=0, outline=1.5),
        fs._style_line("Up", 24, (90, 220, 140), align=5, bold=-1, margin_lr=0, outline=1.5),
        fs._style_line("Down", 24, (255, 110, 100), align=5, bold=-1, margin_lr=0, outline=1.5),
        fs._style_line("Credit", 22, MUTED, align=6, bold=0, margin_lr=0),
    ]
    fs._run_libass(bg, styles, events, W, H, out_path, fs._find_fonts_dir())


# ---------- red card ----------

def render_redcard(spec: dict, out_path: Path, base_dir: Path) -> None:
    """spec as render_fulltime (hero_code = team that got the card) + player line in *_scorers,
    then a tilted red card is drawn over the hero area."""
    spec = dict(spec, status=spec.get("status", "ใบแดง  RED CARD"), status_color=(170, 20, 24))
    render_fulltime(spec, out_path, base_dir)
    im = Image.open(out_path).convert("RGBA")
    cw, ch = 110, 150
    card = Image.new("RGBA", (cw + 40, ch + 40), (0, 0, 0, 0))
    cd = ImageDraw.Draw(card)
    cd.rounded_rectangle([24, 28, cw + 24, ch + 28], 22, fill=(0, 0, 0, 110))  # shadow
    cd.rounded_rectangle([16, 16, cw + 16, ch + 16], 22, fill=(214, 28, 30, 255), outline=(255, 255, 255, 230), width=6)
    card = card.rotate(-12, resample=Image.Resampling.BICUBIC, expand=True)
    im.alpha_composite(card, (800, 655))
    im.convert("RGB").save(out_path)

"""Full-time / half-time / goal card (1080x1350), photo on top + score blocks (user, 10 Dec 2026: Khobsanam-like).

Needs only fb_social.py (fonts, libass, crests), so the cloud live watcher can use it without the video pipeline.
"""
import sys
from pathlib import Path

from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parent))
import fb_social as fs  # noqa: E402

INK, CREAM, RED, DARK = (24, 20, 18), (246, 238, 220), (214, 48, 38), (10, 12, 16)


def render_fulltime(spec: dict, out_path: Path, base_dir: Path) -> None:
    """spec: league, home/away_code/name/score/scorers, photo (relative to base_dir), credit, focus_x,
    status (strip text, default "จบเกม  FULL TIME"), status_color (rgb, default red)."""
    W, H, PH = 1080, 1350, 900
    fonts = fs._find_fonts_dir()
    bg = Image.new("RGBA", (W, H), DARK + (255,))
    if spec.get("photo") and (base_dir / spec["photo"]).exists():
        ph = Image.open(base_dir / spec["photo"]).convert("RGBA")
        bg.paste(fs._cover_crop(ph, W, PH, focus_x=spec.get("focus_x", 0.5), focus_y=0.2), (0, 0))
    elif spec.get("hero_code"):  # no trustworthy photo: big crest on the club colour
        col = tuple(fs.TEAM_COLORS.get(spec["hero_code"], (60, 70, 90)))
        bg.alpha_composite(fs._gradient_bg(W, PH, tuple(min(255, c + 30) for c in col), tuple(c // 3 for c in col),
                                           glow_rgb=(255, 255, 255), glow_center=(0.5, 0.42), stripes=True,
                                           grain=3.0, seed=7).convert("RGBA"), (0, 0))
        fs._draw_pitch_lines(bg, (255, 255, 255, 20), width=4)
        logo = fs._find_club_logo(spec["hero_code"], base_dir)
        if logo:
            cr = Image.open(logo).convert("RGBA")
            cr.thumbnail((470, 470), Image.Resampling.LANCZOS)
            bg.alpha_composite(cr, ((W - cr.width) // 2, 400 - cr.height // 2))
    else:
        fs._draw_pitch_lines(bg, (255, 255, 255, 22), width=4)
    fs._bottom_fade(bg, start_y=560, solid_y=860, rgb=DARK, power=1.4)
    top = Image.new("RGBA", (W, 200), (0, 0, 0, 0))  # soft top shade so the brand reads on bright photos
    td = ImageDraw.Draw(top)
    for y in range(200):
        td.line([(0, y), (W, y)], fill=(0, 0, 0, int(110 * (1 - y / 200) ** 1.5)))
    bg.alpha_composite(top)

    events, d = [], ImageDraw.Draw(bg)
    # channel badge top-left
    logo = fs._find_channel_logo()
    if logo:
        lg = Image.open(logo).convert("RGBA")
        lg.thumbnail((92, 92), Image.Resampling.LANCZOS)
        bg.alpha_composite(lg, (40, 36))
    events.append(fs._ev("Brand", 148, 82, "ฟุตบอลมีเรื่อง", 3))

    # league + FULL TIME strip
    d.rectangle([300, 690, 780, 748], fill=INK + (255,))
    d.rectangle([300, 748, 780, 830], fill=tuple(spec.get("status_color", RED)) + (255,))
    events += [fs._ev("League", 540, 719, spec["league"], 3), fs._ev("FT", 540, 788, spec.get("status", "จบเกม  FULL TIME"), 3)]

    # score blocks + crests + team names
    for side, x0 in (("home", 110), ("away", 570)):
        code, name, score = spec[f"{side}_code"], spec[f"{side}_name"], spec[f"{side}_score"]
        d.rectangle([x0, 850, x0 + 400, 1110], fill=CREAM + (255,))
        d.polygon([(x0 + 400 - 46, 850), (x0 + 400, 850), (x0 + 400, 896)], fill=DARK + (255,))  # clipped corner
        d.rectangle([x0, 1110, x0 + 400, 1192], fill=(38, 40, 46, 255))
        col = tuple(fs.TEAM_COLORS.get(code, (120, 120, 120)))
        d.rectangle([x0, 1110, x0 + 400, 1118], fill=col + (255,))
        fs._paste_mini_crest(bg, x0 + 58 if side == "home" else x0 + 342, 908, 84, code, col, base_dir)
        events += [fs._ev("Score", x0 + 200, 985, str(score), 3), fs._ev("Team", x0 + 200, 1155, name, 3)]
    d.ellipse([528, 935, 552, 959], fill=CREAM + (255,))
    d.ellipse([528, 1000, 552, 1024], fill=CREAM + (255,))

    # scorers (max 2 lines a side) + credit + question
    for side, x, st in (("home", 110, "ScL"), ("away", 970, "ScR")):
        lines, cur = [], ""
        for s in spec.get(f"{side}_scorers", []):
            nxt = f"{cur} · {s}" if cur else s
            if fs._approx_width(nxt, 30, fonts, "Kanit") > 400 and cur:
                lines.append(cur)
                cur = s
            else:
                cur = nxt
        if cur:
            lines.append(cur)
        for i, ln in enumerate(lines[:2]):
            events.append(fs._ev(st, x, 1222 + i * 40, ln, 3))
    if spec.get("credit"):
        events.append(fs._ev("Credit", W - 36, 1326, f"ภาพ: {spec['credit']}", 3))
    styles = [
        fs._style_line("Brand", 40, (255, 255, 255), align=4, outline=2, bold=-1),
        fs._style_line("League", 32, (255, 255, 255), align=5, bold=-1),
        fs._style_line("FT", 46, (255, 255, 255), align=5, bold=-1),
        fs._style_line("Score", 230, INK, align=5, bold=-1),
        fs._style_line("Team", 46, (255, 255, 255), align=5, bold=-1),
        fs._style_line("ScL", 30, (215, 220, 228), align=4, bold=0, margin_lr=0),
        fs._style_line("ScR", 30, (215, 220, 228), align=6, bold=0, margin_lr=0),
        fs._style_line("Credit", 20, (150, 156, 166), align=6, bold=0, margin_lr=0),
    ]
    fs._run_libass(bg, styles, events, W, H, out_path, fonts)

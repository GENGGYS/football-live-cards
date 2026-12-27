"""Live match cards for FB/IG (user, 10 Dec 2026): goal, half-time and full-time cards for the 5 big teams.

Runs in GitHub Actions (cloud_live/, see docs/live_cards_setup.md) or locally:
  python pipeline/live_cards.py check                       is a big-team match on now? (prints active=true/false)
  python pipeline/live_cards.py watch [--dry-run]           poll every 60 s until no big-team match is live
  python pipeline/live_cards.py replay <slug> <YYYYMMDD> <id> draw every card of a finished match (test, never posts)

Rules (DECISIONS 10 Dec 2026): posts by itself, no approval (user pre-approved the format) · a score is posted only
when ESPN and football-data.org show the same score (no FOOTBALL_DATA_KEY -> nothing is posted) · photos must be of the match itself: goal/red
frames from NBC Sports clip thumbnails (overlay blurred), FT = ESPN report photo, else the crest; ESPN photos are
(mostly Getty), the user accepted the copyright risk, the photographer is credited on the card and in the caption ·
competitions PL + UCL (the ones football-data.org's free plan covers).
Env: FB_PAGE_ID, FB_PAGE_TOKEN, FOOTBALL_DATA_KEY, IG_USER_ID (IG reuses the FB photo's CDN URL; card images and
photos are never committed, only social_posts/live/state.json).
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import time
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import fb_social as fs  # noqa: E402
from card_fulltime import render_fulltime
from card_frames import render_goal_frames, green_share  # noqa: E402
from card_extra import render_lineup, render_table, render_redcard, _depth as _depth_of  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
TH = timezone(timedelta(hours=7))
OUT = ROOT / "social_posts" / "live"
STATE = OUT / "state.json"
LOGOS = ROOT / "social_posts" / "assets" / "logos"
PLAYERS_TH = json.loads((ROOT / "library" / "players_th.json").read_text(encoding="utf-8"))
UA = {"User-Agent": "Mozilla/5.0"}

LEAGUES = {"eng.1": ("พรีเมียร์ลีก", "PL"), "uefa.champions": ("ยูฟ่า แชมเปียนส์ลีก", "CL")}
BIG = {"LIV", "MUN", "ARS", "CHE", "MCI"}
ESPN_TO_OURS = {"MAN": "MUN", "MNC": "MCI"}
FD_BIG = {"Liverpool FC": "LIV", "Manchester United FC": "MUN", "Arsenal FC": "ARS", "Chelsea FC": "CHE",
          "Manchester City FC": "MCI"}
TEAM_TH = {
    "CHE": "เชลซี", "LIV": "ลิเวอร์พูล", "MUN": "แมนยู", "ARS": "อาร์เซนอล", "MCI": "แมนซิตี้", "TOT": "สเปอร์ส",
    "COV": "โคเวนทรี", "BRE": "เบรนต์ฟอร์ด", "NEW": "นิวคาสเซิล", "AVL": "แอสตัน วิลลา", "BHA": "ไบรท์ตัน",
    "WHU": "เวสต์แฮม", "EVE": "เอฟเวอร์ตัน", "FUL": "ฟูแลม", "CRY": "คริสตัล พาเลซ", "LEE": "ลีดส์",
    "SUN": "ซันเดอร์แลนด์", "NFO": "ฟอเรสต์", "BOU": "บอร์นมัธ", "IPS": "อิปสวิช", "HUL": "ฮัลล์ ซิตี้",
    "WOL": "วูล์ฟส์", "BAR": "บาร์เซโลนา", "RMA": "เรอัล มาดริด", "BAY": "บาเยิร์น", "PSG": "เปแอสเช",
    "INT": "อินเตอร์", "JUV": "ยูเวนตุส", "ACM": "เอซี มิลาน", "ATM": "แอต. มาดริด", "BVB": "ดอร์ทมุนด์",
    "POR": "ปอร์โต", "BEN": "เบนฟิกา", "SPO": "สปอร์ติ้ง", "NAP": "นาโปลี", "AJX": "อาแจ็กซ์", "PSV": "พีเอสวี",
    "LEV": "เลเวอร์คูเซน", "ATA": "อตาลันตา", "CEL": "เซลติก", "GAL": "กาลาตาซาราย",
}
TAGS = "#ฟุตบอลมีเรื่อง #ฟุตบอล #ผลบอล"
TEAM_TAG = {"LIV": "#ลิเวอร์พูล", "MUN": "#แมนยู", "ARS": "#อาร์เซนอล", "CHE": "#เชลซี", "MCI": "#แมนซิตี้"}
GREEN = (22, 140, 70)
LINEUP_BEFORE = timedelta(minutes=80)  # clubs name the XI 75 min before kick-off
FT_PHOTO_WAIT = timedelta(minutes=40)  # wait for the match-report photo before falling back to a news photo
# GitHub's */15 cron fired only 1-2 times a day (13-15 Dec 2026: ARS-BOU and most of CRY-MUN were missed), so a run
# stays alive while a big-team match kicks off within KEEP_AHEAD and starts the next run itself before its time limit.
KEEP_AHEAD = timedelta(hours=36)
# Photos must come from the match itself (user, 21 Dec 2026: news photos from other games were rejected). ESPN has no
# in-match photos, but NBC Sports puts every Premier League goal on YouTube ~20-30 min after it (ARS-MUN 20 Dec: 21-29
# min) and the thumbnail is a frame of the scorer from that match. The user accepted the broadcast-frame risk as long as
# the overlay logo is removed. A goal card waits up to GOAL_PHOTO_WAIT for that clip, then goes out with the crest.
NBC_FEED = "https://www.youtube.com/feeds/videos.xml?channel_id=UCqZQlzSHbVJrwrn5XvzrzcA"
CLIP_LEAGUES = {"eng.1"}
GOAL_PHOTO_WAIT = timedelta(minutes=35)
OVERLAY_BOX = (0.02, 0.66, 0.43, 0.98)  # NBC's "Premier League" lockup, bottom left of every goal thumbnail
_FEED: dict = {"at": 0.0, "items": []}
_LAST_CLIP: dict = {}
LAST_ALL: list = []


def log(msg: str):
    print(f"[{datetime.now(TH):%H:%M:%S}] {msg}", flush=True)


try:  # Windows Python's CA list can be stale (football-data.org failed on the home PC, 10 Dec 2026)
    import certifi
    import ssl
    SSL_CTX = ssl.create_default_context(cafile=certifi.where())
except ImportError:
    SSL_CTX = None


def get(url: str, headers: dict | None = None) -> dict:
    req = urllib.request.Request(url, headers={**UA, **(headers or {})})
    return json.loads(urllib.request.urlopen(req, timeout=25, context=SSL_CTX).read())


# ---------- sources ----------

ESPN_ID_BIG = {"364": "LIV", "360": "MUN", "359": "ARS", "363": "CHE", "382": "MCI"}


def code_of(team: dict) -> str:
    """By ESPN team id first: ESPN gives Bayern the abbreviation MUN (found 11 Dec 2026), which must never read as Man United."""
    tid = str(team.get("id", ""))
    if tid in ESPN_ID_BIG:
        return ESPN_ID_BIG[tid]
    a = team.get("abbreviation", "UNK").upper()
    a = ESPN_TO_OURS.get(a, a)
    return {"MUN": "BAY"}.get(a, a) if a in BIG else a


def espn_matches(days: tuple = (-1, 0, 1, 2)) -> list[dict]:
    """Big-team PL/UCL matches around today (ESPN dates are UTC)."""
    out, seen = [], set()
    now = datetime.now(timezone.utc)
    for slug, (league, fd_code) in LEAGUES.items():
        for dd in days:
            d = (now + timedelta(days=dd)).strftime("%Y%m%d")
            try:
                board = get(f"https://site.api.espn.com/apis/site/v2/sports/soccer/{slug}/scoreboard?dates={d}")
            except Exception as e:  # noqa: BLE001
                log(f"ESPN {slug} {d} failed: {e}")
                continue
            for ev in board.get("events", []):
                if ev["id"] in seen:
                    continue
                m = parse_espn(ev, slug)
                if m and ({m["home"], m["away"]} & BIG):
                    seen.add(ev["id"])
                    out.append(m)
    return out


def _min_key(v: str) -> float:
    n = [int(x) for x in re.findall(r"\d+", v or "")] or [999]
    return n[0] + (n[1] / 100 if len(n) > 1 else 0)


def parse_espn(ev: dict, slug: str) -> dict | None:
    comp = ev["competitions"][0]
    teams = {c["homeAway"]: c for c in comp["competitors"]}
    if "home" not in teams or "away" not in teams:
        return None
    st = comp["status"]
    h, a = teams["home"], teams["away"]
    goals = []
    for det in comp.get("details", []):
        if not det.get("scoringPlay") or det.get("shootout"):
            continue
        who = ((det.get("athletesInvolved") or [{}])[0]).get("displayName", "")
        side = "home" if (det.get("team") or {}).get("id") == h["team"]["id"] else "away"
        goals.append({"side": side, "who": who, "min": (det.get("clock") or {}).get("displayValue", ""),
                      "pen": bool(det.get("penaltyKick")), "og": bool(det.get("ownGoal"))})
    goals.sort(key=lambda g: _min_key(g["min"]))
    reds = []
    for det in comp.get("details", []):
        if det.get("redCard"):
            who = ((det.get("athletesInvolved") or [{}])[0]).get("displayName", "")
            side = "home" if (det.get("team") or {}).get("id") == h["team"]["id"] else "away"
            reds.append({"side": side, "who": who, "min": (det.get("clock") or {}).get("displayValue", "")})
    return {"id": ev["id"], "slug": slug, "reds": reds, "kickoff": datetime.fromisoformat(ev["date"].replace("Z", "+00:00")),
            "state": st["type"]["state"], "status": st["type"]["name"], "clock": st.get("displayClock", ""),
            "home": code_of(h["team"]), "away": code_of(a["team"]),
            "home_id": h["team"]["id"], "away_id": a["team"]["id"],
            "home_logo": h["team"].get("logo", ""), "away_logo": a["team"].get("logo", ""),
            "home_en": h["team"].get("shortDisplayName", ""), "away_en": a["team"].get("shortDisplayName", ""),
            "hs": int(h.get("score") or 0), "as": int(a.get("score") or 0), "goals": goals}


def fd_scores() -> list[dict]:
    key = os.getenv("FOOTBALL_DATA_KEY", "").strip()
    if not key:
        return []
    now = datetime.now(timezone.utc)
    url = (f"https://api.football-data.org/v4/matches?competitions=PL,CL"
           f"&dateFrom={(now - timedelta(days=1)):%Y-%m-%d}&dateTo={(now + timedelta(days=1)):%Y-%m-%d}")
    try:
        data = get(url, {"X-Auth-Token": key})
    except Exception as e:  # noqa: BLE001
        log(f"football-data failed: {e}")
        return []
    out = []
    for m in data.get("matches", []):
        ft = (m.get("score") or {}).get("fullTime") or {}
        out.append({"home": FD_BIG.get(m["homeTeam"].get("name", ""), m["homeTeam"].get("tla", "")),
                    "away": FD_BIG.get(m["awayTeam"].get("name", ""), m["awayTeam"].get("tla", "")),
                    "kickoff": datetime.fromisoformat(m["utcDate"].replace("Z", "+00:00")),
                    "status": m.get("status", ""), "hs": ft.get("home"), "as": ft.get("away")})
    return out


def fd_table() -> list[dict]:
    key = os.getenv("FOOTBALL_DATA_KEY", "").strip()
    if not key:
        return []
    try:
        data = get("https://api.football-data.org/v4/competitions/PL/standings", {"X-Auth-Token": key})
    except Exception as e:  # noqa: BLE001
        log(f"football-data table failed: {e}")
        return []
    tot = next((t for t in data.get("standings", []) if t.get("type") == "TOTAL"), None)
    return [{"rank": r["position"], "p": r["playedGames"], "pts": r["points"], "gd": r["goalDifference"]}
            for r in (tot or {}).get("table", [])]


def espn_table() -> list[dict]:
    t = get("https://site.api.espn.com/apis/v2/sports/soccer/eng.1/standings")
    rows = []
    for e in t["children"][0]["standings"]["entries"]:
        v = {x["name"]: x for x in e["stats"]}
        c = code_of(e["team"])
        p = LOGOS / f"{c}.png"
        if not p.exists():
            href = (e["team"].get("logos") or [{}])[0].get("href")
            if href:
                _save(href, p)
        rows.append({"rank": int(v["rank"]["value"]), "code": c,
                     "name": TEAM_TH.get(c, e["team"].get("shortDisplayName", c)),
                     "p": int(v["gamesPlayed"]["value"]), "gd": int(v["pointDifferential"]["value"]),
                     "pts": int(v["points"]["value"])})
    return sorted(rows, key=lambda r: r["rank"])


def fd_match(m: dict, fd: list) -> dict | None:
    """Same match in football-data: one of the big teams on the same side, kick-off within 90 min."""
    for f in fd:
        same_side = (m["home"] in BIG and f["home"] == m["home"]) or (m["away"] in BIG and f["away"] == m["away"])
        if same_side and abs((f["kickoff"] - m["kickoff"]).total_seconds()) < 5400:
            return f
    return None


# ---------- assets ----------

def th_team(m: dict, side: str) -> str:
    return TEAM_TH.get(m[side], m[f"{side}_en"])


def th_player(name: str) -> str:
    return PLAYERS_TH.get(name) or (name.split()[-1] if name else "")


def goal_label(g: dict) -> str:
    extra = " (จุดโทษ)" if g["pen"] else " (ทำเข้าประตูตัวเอง)" if g["og"] else ""
    return f"{th_player(g['who'])}{extra} {g['min']}".strip()


def ensure_logo(m: dict, side: str):
    p = LOGOS / f"{m[side]}.png"
    if p.exists() or not m[f"{side}_logo"]:
        return
    try:
        LOGOS.mkdir(parents=True, exist_ok=True)
        p.write_bytes(urllib.request.urlopen(urllib.request.Request(m[f"{side}_logo"], headers=UA), timeout=25).read())
    except Exception as e:  # noqa: BLE001
        log(f"logo {m[side]} failed: {e}")


def _credit(im: dict) -> str:
    who = re.search(r"Photo by ([^)\n]+)", im.get("caption") or "")
    c = who.group(1) if who else (im.get("credit") or "")
    c = re.sub(r"^[\s(]*Photo by\s*", "", c, flags=re.I).strip(" ()")
    return c[:60] or "ESPN"


def _save(url: str, dest: Path) -> bool:
    try:
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=25).read())
        return True
    except Exception:  # noqa: BLE001
        return False


def report_photo(m: dict, dest: Path) -> str | None:
    """Match-report photo (after full time). Returns credit or None."""
    try:
        s = get(f"https://site.api.espn.com/apis/site/v2/sports/soccer/{m['slug']}/summary?event={m['id']}")
    except Exception:  # noqa: BLE001
        return None
    for im in sorted((s.get("article") or {}).get("images", []), key=lambda i: -(i.get("width") or 0)):
        if (im.get("width") or 0) >= 1000 and _save(im["url"], dest):
            return _credit(im)
    return None


def news_photo(m: dict, side: str, player: str, dest: Path) -> str | None:
    """Recent (4 days) wide news photo of the team, preferring one that names the player."""
    tid = m[f"{side}_id"]
    try:
        arts = get(f"https://site.api.espn.com/apis/site/v2/sports/soccer/{m['slug']}/news?team={tid}&limit=30")
    except Exception:  # noqa: BLE001
        return None
    cutoff = datetime.now(timezone.utc) - timedelta(days=4)
    last = (player.split()[-1].lower() if player else "")
    best = []
    for a in arts.get("articles", []):
        try:
            if datetime.fromisoformat(a.get("published", "").replace("Z", "+00:00")) < cutoff:
                continue
        except ValueError:
            continue
        for im in a.get("images", []):
            if (im.get("width") or 0) < 1000:
                continue
            cap = (im.get("caption") or "").lower()  # the caption describes this photo; headlines often don't
            team = (m[f"{side}_en"] or "").lower()
            if last and last in cap[:60]:  # Getty captions open with the subject ("X of Club reacts..."); a name later on is just a mention
                best.append((0, im))
            elif not last and team and team in cap:
                best.append((1, im))
            break
    for _, im in sorted(best, key=lambda x: x[0]):
        if _save(im["url"], dest):
            return _credit(im)
    return None


def _fold(t: str) -> str:
    import unicodedata
    return "".join(c for c in unicodedata.normalize("NFKD", t or "") if not unicodedata.combining(c)).lower()


def nbc_items() -> list[dict]:
    """NBC Sports' latest uploads (YouTube RSS, no key), cached for a minute."""
    if time.time() - _FEED["at"] < 60:
        return _FEED["items"]
    import html
    try:
        req = urllib.request.Request(NBC_FEED, headers=UA)
        xml = urllib.request.urlopen(req, timeout=25).read().decode("utf-8", "replace")
    except Exception as e:  # noqa: BLE001
        log(f"NBC feed failed: {e}")
        return _FEED["items"]
    items = []
    for e in re.findall(r"<entry>(.*?)</entry>", xml, re.S):
        vid = re.search(r"<yt:videoId>(.*?)</yt:videoId>", e)
        pub = re.search(r"<published>(.*?)</published>", e)
        tit = re.search(r"<title>(.*?)</title>", e, re.S)
        if vid and pub and tit:
            items.append({"id": vid.group(1), "title": html.unescape(tit.group(1)),
                          "published": datetime.fromisoformat(pub.group(1))})
    _FEED.update(at=time.time(), items=items)
    return items


def _clean_frame(src: Path, dest: Path):
    """Blur away the overlay lockup; the card's bottom fade hides what is left of the smear."""
    from PIL import Image, ImageFilter
    im = Image.open(src).convert("RGB")
    w, h = im.size
    box = tuple(int(v * (w if i % 2 == 0 else h)) for i, v in enumerate(OVERLAY_BOX))
    from PIL import ImageDraw
    smear = im.filter(ImageFilter.GaussianBlur(40))
    mask = Image.new("L", im.size, 0)
    pad = int(w * 0.03)
    ImageDraw.Draw(mask).rectangle((box[0] - pad, box[1] - pad, box[2] + pad, box[3] + pad), fill=255)
    im = Image.composite(smear, im, mask.filter(ImageFilter.GaussianBlur(pad)))  # feathered, no hard edge
    dest.parent.mkdir(parents=True, exist_ok=True)
    im.save(dest, quality=92)


def clip_photo(m: dict, who: str, dest: Path, used: list | None = None) -> str | None:
    """Frame of `who` from this match: the thumbnail of NBC's clip, uploaded after kick-off, whose title names him."""
    if m["slug"] not in CLIP_LEAGUES or not who:
        return None
    last = _fold(who.split()[-1])
    teams = {_fold(w) for w in f"{m['home_en']} {m['away_en']}".split() if len(w) > 3}
    for it in sorted(nbc_items(), key=lambda x: x["published"]):  # oldest first: 2 goals by one player
        t = _fold(it["title"])
        if it["published"] < m["kickoff"] or "highlights" in t or (used and it["id"] in used):
            continue
        if not re.search(rf"\b{re.escape(last)}\b", t) or (teams and not any(w in t for w in teams)):
            continue
        raw = dest.with_suffix(".raw.jpg")
        for q in ("maxresdefault", "hqdefault"):
            if _save(f"https://i.ytimg.com/vi/{it['id']}/{q}.jpg", raw):
                _clean_frame(raw, dest)  # cleaned copy: red card / HT / FT fallback
                _LAST_CLIP.update(id=it["id"], raw=raw)  # untouched copy: the goal card crops the lockup away itself
                if used is not None:
                    used.append(it["id"])
                return "NBC Sports"
    return None


def clip_frames(vid: str, dest_dir: Path) -> Path | None:
    """Widest of YouTube's three auto frames of the clip (25/50/75 %), i.e. the shot that shows the pitch."""
    best, score = None, -1.0
    for n in (1, 2, 3):
        f = dest_dir / f"_frame{n}.jpg"
        if _save(f"https://i.ytimg.com/vi/{vid}/maxres{n}.jpg", f):
            from PIL import Image
            g = green_share(Image.open(f).convert("RGB"))
            if g > score:
                best, score = f, g
    return best


def latest_match_photo(m: dict, out_dir: Path, dest: Path) -> str | None:
    """Reuse the newest goal frame already saved for this match (HT / FT fallback)."""
    import shutil
    shots = sorted((out_dir / "photos").glob(f"{m['id']}_goal_*.jpg"), key=lambda q: q.stat().st_mtime)
    shots = [q for q in shots if not q.name.endswith(".raw.jpg")]
    if not shots:
        return None
    shutil.copyfile(shots[-1], dest)
    return "NBC Sports"


# ---------- cards ----------

def card(m: dict, kind: str, hs: int, as_: int, out_dir: Path, photo_ok: bool = True) -> tuple[Path, str]:
    """kind: goal / ht / ft. Returns (png, caption)."""
    for side in ("home", "away"):
        ensure_logo(m, side)
    goals = [g for g in m["goals"]][: hs + as_]
    tag = f"{m['id']}_{kind}_{hs}{as_}"
    photo = out_dir / "photos" / f"{tag}.jpg"
    credit = None
    last = goals[-1] if goals else None
    if photo_ok:  # only photos of this match; otherwise the crest (never a news photo from another game)
        if kind == "goal" and last:
            credit = clip_photo(m, last["who"], photo, m.get("_used_clips"))
        elif kind == "ft":
            credit = report_photo(m, photo) or latest_match_photo(m, out_dir, photo)
        else:
            credit = latest_match_photo(m, out_dir, photo)
    league = LEAGUES[m["slug"]][0]
    date = m["kickoff"].astimezone(TH)
    status = {"goal": (f"ประตู!  GOAL  {last['min'] if last else ''}".strip(), GREEN),
              "ht": ("พักครึ่ง  HALF TIME", (40, 90, 170)),
              "ft": ("จบเกม  FULL TIME", fs.ALERT_RED_RGB if hasattr(fs, "ALERT_RED_RGB") else (214, 48, 38))}[kind]
    spec = {"league": f"{league} · {date.day} {TH_MON[date.month - 1]} {date.year}",
            "photo": f"photos/{tag}.jpg" if credit else "", "credit": credit or "", "focus_x": 0.5,
            "status": status[0], "status_color": status[1],
            "hero_code": m[last["side"]] if (kind == "goal" and last) else (m["home"] if hs >= as_ else m["away"]),
            "home_code": m["home"], "away_code": m["away"], "home_name": th_team(m, "home"),
            "away_name": th_team(m, "away"), "home_score": hs, "away_score": as_,
            "home_scorers": [goal_label(g) for g in goals if g["side"] == "home"],
            "away_scorers": [goal_label(g) for g in goals if g["side"] == "away"]}
    png = out_dir / f"{tag}.png"
    wide = None
    if kind == "goal" and last and credit and _LAST_CLIP.get("raw") and Path(_LAST_CLIP["raw"]).exists():
        wide = clip_frames(_LAST_CLIP["id"], out_dir / "photos")
    if wide:  # two frames of the goal + our own score bug (user, 21 Dec 2026)
        render_goal_frames({"wide": wide, "hero": _LAST_CLIP["raw"], "home_code": m["home"], "away_code": m["away"],
                            "home_score": hs, "away_score": as_, "minute": last["min"],
                            "scorer_code": m[last["side"]]}, png, out_dir)
    else:
        render_fulltime(spec, png, out_dir)
    if _LAST_CLIP.get("raw"):
        Path(_LAST_CLIP["raw"]).unlink(missing_ok=True)
        _LAST_CLIP.clear()
    hn, an = spec["home_name"], spec["away_name"]
    score = f"{hn} {hs}-{as_} {an}"
    if kind == "goal" and last:
        scorer_team = hn if last["side"] == "home" else an
        head = [f"ประตู! {goal_label(last)} ({scorer_team})", score]
        ask = "เกมนี้จบยังไง ทายสกอร์ในคอมเมนต์!"
    elif kind == "ht":
        head = [f"พักครึ่ง {score}"]
        ask = "ครึ่งหลังใครจะพลิก? คอมเมนต์ทายกันเลย"
    else:
        head = [f"จบเกม {score}"]
        ask = "คุณให้คะแนนเกมนี้เท่าไร? คอมเมนต์บอกกันหน่อย"
    tags = " ".join([TAGS] + [TEAM_TAG[t] for t in (m["home"], m["away"]) if t in TEAM_TAG])
    lines = head + [spec["league"], "", ask, ""] + ([f"ภาพ: {credit}"] if credit else []) + [tags]
    return png, "\n".join(lines)


def _date_th(d: datetime) -> str:
    d = d.astimezone(TH)
    return f"{['จันทร์', 'อังคาร', 'พุธ', 'พฤหัสฯ', 'ศุกร์', 'เสาร์', 'อาทิตย์'][d.weekday()]} {d.day} {TH_MON[d.month - 1]} {d.year}"


def card_lineup(m: dict, side: str, roster: dict, out_dir: Path, photo_ok: bool = True) -> tuple[Path, str]:
    other = "away" if side == "home" else "home"
    tag = f"{m['id']}_xi_{m[side]}"
    photo = out_dir / "photos" / f"{tag}.jpg"
    credit = None  # before kick-off there is no photo of this match yet: crest design
    st = [{"name": th_player(p["athlete"]["displayName"]), "num": p.get("jersey", ""),
           "pos": (p.get("position") or {}).get("abbreviation", "")} for p in roster["roster"] if p.get("starter")]
    bench = [th_player(p["athlete"]["displayName"]) for p in roster["roster"] if not p.get("starter")]
    ko = m["kickoff"].astimezone(TH)
    ensure_logo(m, other)
    spec = {"league_line": f"{LEAGUES[m['slug']][0]} · {_date_th(ko)}", "team_code": m[side], "team_name": th_team(m, side),
            "opp_code": m[other], "opp_name": th_team(m, other), "ko": f"{ko:%H:%M}",
            "venue_line": f"พบ {th_team(m, other)} {ko:%H:%M}", "formation": roster.get("formation") or "4-3-3",
            "starters": st, "bench": bench, "photo": f"photos/{tag}.jpg" if credit else "", "credit": credit or ""}
    png = out_dir / f"{tag}.png"
    render_lineup(spec, png, out_dir)
    fwd = [p["name"] for p in st if p["pos"].upper().startswith(("F", "CF", "ST"))][:2]
    lead = f"{' · '.join(fwd)} นำทัพ · " if fwd else ""
    tags = " ".join([TAGS] + [TEAM_TAG[t] for t in (m["home"], m["away"]) if t in TEAM_TAG])
    lines = [f"11 ตัวจริง {spec['team_name']} {spec['venue_line']}", f"{lead}แผน {spec['formation']}",
             "", "ชอบไลน์อัพนี้ไหม? คอมเมนต์บอกกัน", ""] + ([f"ภาพ: {credit}"] if credit else []) + [tags]
    return png, "\n".join(lines)


def card_red(m: dict, red: dict, hs: int, as_: int, out_dir: Path, photo_ok: bool = True) -> tuple[Path, str]:
    for sd in ("home", "away"):
        ensure_logo(m, sd)
    tag = f"{m['id']}_red_{red['who'].split()[-1] if red['who'] else 'x'}_{re.sub(r'[^0-9]', '', red['min'])}"
    photo = out_dir / "photos" / f"{tag}.jpg"
    credit = None
    if photo_ok:
        # only a photo whose caption is about that player (never a random team photo: readers would think the
        # person shown was sent off - a team photo picked the Sunderland manager in the 12 Dec test), else the crest
        credit = clip_photo(m, red["who"], photo, m.get("_used_clips")) if red["who"] else None
    who = th_player(red["who"]) or "ผู้เล่น"
    num, pos_th = "", ""
    try:  # shirt number + position from the match roster (ref card shows "หมายเลข 8 • กองกลาง")
        summ = get(f"https://site.api.espn.com/apis/site/v2/sports/soccer/{m['slug']}/summary?event={m['id']}")
        for r in summ.get("rosters", []):
            for pl in r.get("roster", []):
                if pl["athlete"].get("displayName") == red["who"]:
                    num = pl.get("jersey", "")
                    dep = _depth_of((pl.get("position") or {}).get("abbreviation", ""))
                    pos_th = ["ผู้รักษาประตู", "กองหลัง", "กองกลาง", "กองกลาง", "กองหน้า"][dep]
    except Exception:  # noqa: BLE001
        pass
    spec = {"league": LEAGUES[m["slug"]][0], "minute": red["min"], "player": who, "team_name": th_team(m, red["side"]),
            "num": num, "pos_th": pos_th, "home_en": m["home_en"], "away_en": m["away_en"],
            "photo": f"photos/{tag}.jpg" if credit else "", "credit": credit or "", "hero_code": m[red["side"]],
            "home_code": m["home"], "away_code": m["away"], "home_name": th_team(m, "home"),
            "away_name": th_team(m, "away"), "home_score": hs, "away_score": as_}
    png = out_dir / f"{tag}.png"
    render_redcard(spec, png, out_dir)
    team = th_team(m, red["side"])
    tags = " ".join([TAGS] + [TEAM_TAG[t] for t in (m["home"], m["away"]) if t in TEAM_TAG])
    lines = [f"ใบแดง! {who} โดนไล่ออก {red['min']} ({team})",
             f"{spec['home_name']} {hs}-{as_} {spec['away_name']}", "",
             f"{team} เหลือ 10 คน จะรอดไหม? คอมเมนต์เลย", ""] + ([f"ภาพ: {credit}"] if credit else []) + [tags]
    return png, "\n".join(lines)


def card_table(rows: list, played: list, prev: dict, photo_m: dict | None, out_dir: Path,
               photo_ok: bool = True) -> tuple[Path, str]:
    day = datetime.now(TH).strftime("%Y%m%d")
    tag = f"table_{day}"
    photo = out_dir / "photos" / f"{tag}.jpg"
    credit = report_photo(photo_m, photo) if (photo_ok and photo_m) else None
    hl = [c for m in played for c in (m["home"], m["away"]) if c in BIG]
    for r in rows:
        r["move"] = (prev[r["code"]] - r["rank"]) if r["code"] in prev else 0
    res = [f"{TEAM_TH.get(m['home'], m['home'])} {m['hs']}-{m['as']} {TEAM_TH.get(m['away'], m['away'])}" for m in played]
    spec = {"league": "พรีเมียร์ลีก", "subtitle": f"หลังจบเกม {res[-1]}" if len(res) == 1 else f"อัปเดต {_date_th(datetime.now(TH))}",
            "rows": rows, "highlight": hl, "photo": f"photos/{tag}.jpg" if credit else "", "credit": credit or ""}
    png = out_dir / f"{tag}.png"
    render_table(spec, png, out_dir)
    top = rows[0]
    notes = []
    for c in dict.fromkeys(hl):
        r = next((x for x in rows if x["code"] == c), None)
        if r and r["rank"] != 1:
            mv = f" (ขึ้น {r['move']})" if r["move"] > 0 else f" (ลง {-r['move']})" if r["move"] < 0 else ""
            notes.append(f"{r['name']} อันดับ {r['rank']} · {r['pts']} แต้ม{mv}")
    tags = " ".join([TAGS, "#ตารางคะแนน", "#พรีเมียร์ลีก"] + [TEAM_TAG[t] for t in dict.fromkeys(hl) if t in TEAM_TAG])
    lines = ["ตารางพรีเมียร์ลีก ล่าสุด", *res, "", f"จ่าฝูง: {top['name']} {top['pts']} แต้ม", *notes, "",
             "ปีนี้ใครจะได้แชมป์? คอมเมนต์ทายเลย", ""] + ([f"ภาพ: {credit}"] if credit else []) + [tags]
    return png, "\n".join(lines)


TH_MON = ["ม.ค.", "ก.พ.", "มี.ค.", "เม.ย.", "พ.ค.", "มิ.ย.", "ก.ค.", "ส.ค.", "ก.ย.", "ต.ค.", "พ.ย.", "ธ.ค."]


# ---------- posting ----------

def post_fb(png: Path, caption: str) -> tuple[str, str]:
    """Returns (post id, public CDN URL of the uploaded image) - IG reuses that URL, so no image goes to the repo."""
    page, token = fs._get_fb_creds()
    r = fs.graph_post_file(f"{page}/photos", "source", png, token, caption=caption, published="true")
    url = ""
    try:
        imgs = fs.graph_get(r["id"], token, fields="images").get("images", [])
        url = max(imgs, key=lambda i: i.get("width", 0))["source"] if imgs else ""
    except Exception as e:  # noqa: BLE001
        log(f"FB image URL failed: {e}")
    return r.get("post_id") or r.get("id", ""), url


def git_sync(paths: list, msg: str):
    """Cloud only (GIT_PUSH=1): commit + push state.json so a crash never causes a double post."""
    if os.getenv("GIT_PUSH") != "1":
        return
    subprocess.run(["git", "add", *[str(Path(x).relative_to(ROOT).as_posix()) for x in paths]], cwd=ROOT, check=True)
    if subprocess.run(["git", "diff", "--cached", "--quiet"], cwd=ROOT).returncode == 0:
        return
    subprocess.run(["git", "commit", "-q", "-m", msg], cwd=ROOT, check=True)
    subprocess.run(["git", "pull", "-q", "--rebase"], cwd=ROOT, check=False)
    subprocess.run(["git", "push", "-q"], cwd=ROOT, check=True)


def post_ig(image_url: str, caption: str) -> str:
    ig = os.getenv("IG_USER_ID", "").strip()
    if not ig or not image_url:
        return ""
    _, token = fs._get_fb_creds()
    cid = fs.graph_post(f"{ig}/media", token, image_url=image_url, caption=caption)["id"]
    for _ in range(20):
        if fs.graph_get(cid, token, fields="status_code").get("status_code") == "FINISHED":
            break
        time.sleep(6)
    return fs.graph_post(f"{ig}/media_publish", token, creation_id=cid).get("id", "")


# ---------- state + watch ----------

def load_state() -> dict:
    return json.loads(STATE.read_text(encoding="utf-8")) if STATE.exists() else {}


def save_state(st: dict):
    STATE.parent.mkdir(parents=True, exist_ok=True)
    STATE.write_text(json.dumps(st, ensure_ascii=False, indent=1), encoding="utf-8")


def is_active(m: dict, st: dict) -> bool:
    now = datetime.now(timezone.utc)
    if m["state"] == "in":
        return True
    if m["state"] == "pre":
        return m["kickoff"] - now < LINEUP_BEFORE
    s = st.get(m["id"], {})
    return "ft" not in s.get("done", []) and now - m["kickoff"] < timedelta(hours=4)


def send(sid: str, name: str, key: str, png: Path, cap: str, st: dict, dry: bool):
    """Post one card to FB (IG only if LIVE_POST_IG=1), recording `key` in st[sid]['done'] before IG so FB is never posted twice."""
    s = st.setdefault(sid, {"name": name, "done": [], "posts": []})
    if dry:
        log(f"DRY {key} {name} -> {png.name}")
        s["done"].append(key)
        save_state(st)
        return
    fb, img_url = post_fb(png, cap)
    s["done"].append(key)
    save_state(st)
    git_sync([STATE], f"state {name} {key}")
    ig = ""
    if os.getenv("LIVE_POST_IG") == "1":  # user, 21 Dec 2026: live cards go to FB only (IG off unless this is set)
        try:
            ig = post_ig(img_url, cap)
        except Exception as e:  # noqa: BLE001
            log(f"IG failed: {e}")
    s["posts"].append({"kind": key, "fb": fb, "ig": ig, "at": datetime.now(TH).strftime("%Y-%m-%d %H:%M")})
    save_state(st)
    git_sync([STATE], f"state {name} {key}")
    log(f"posted {key} {name} fb={fb} ig={ig or '-'}")


def publish(m: dict, kind: str, hs: int, as_: int, st: dict, dry: bool, photo_ok: bool = True):
    png, cap = card(m, kind, hs, as_, OUT, photo_ok)
    send(m["id"], f"{m['home']}-{m['away']}", kind if kind != "goal" else f"goal:{hs}-{as_}", png, cap, st, dry)


def do_lineups(m: dict, s: dict, st: dict, dry: bool):
    """Starting XI of each big team, as soon as ESPN lists 11 starters (single source: football-data's free plan has no line-ups)."""
    sides = [sd for sd in ("home", "away") if m[sd] in BIG and f"xi:{m[sd]}" not in s["done"]]
    if not sides or m["state"] == "post":
        return
    try:
        summ = get(f"https://site.api.espn.com/apis/site/v2/sports/soccer/{m['slug']}/summary?event={m['id']}")
    except Exception as e:  # noqa: BLE001
        log(f"lineup fetch failed: {e}")
        return
    by_id = {r["team"]["id"]: r for r in summ.get("rosters", [])}
    for sd in sides:
        r = by_id.get(m[f"{sd}_id"])
        if r and sum(1 for p in r.get("roster", []) if p.get("starter")) == 11:
            ensure_logo(m, sd)
            png, cap = card_lineup(m, sd, r, OUT)
            send(m["id"], f"{m['home']}-{m['away']}", f"xi:{m[sd]}", png, cap, st, dry)


def do_reds(m: dict, s: dict, st: dict, dry: bool):
    """Red cards in a big-team match. ESPN only (football-data's free plan has no bookings), so a card must
    show in two polls in a row before it is posted."""
    seen = s.setdefault("red_seen", [])
    for red in m["reds"]:
        key = f"red:{red['who']}:{red['min']}"
        if key in s["done"]:
            continue
        if key not in seen:
            seen.append(key)
            save_state(st)
            continue
        png, cap = card_red(m, red, m["hs"], m["as"], OUT)
        send(m["id"], f"{m['home']}-{m['away']}", key, png, cap, st, dry)


def table_key(played: list) -> str:
    """One table per 'football night': a 00:30 kick-off belongs to the evening before."""
    return "table:" + (max(m["kickoff"] for m in played).astimezone(TH) - timedelta(hours=6)).strftime("%Y%m%d")


def table_due(all_m: list, st: dict) -> list:
    """Big-team PL matches of the last 12 h, if every one of them has its full-time card posted, else []."""
    now = datetime.now(timezone.utc)
    pl = [m for m in all_m if m["slug"] == "eng.1" and timedelta(0) < now - m["kickoff"] < timedelta(hours=12)]
    if not pl or any("ft" not in st.get(m["id"], {}).get("done", []) for m in pl):
        return []
    if any(m["slug"] == "eng.1" and m["state"] != "post" and m["kickoff"] - now < timedelta(hours=6) for m in all_m):
        return []  # another big-team PL match later tonight: one table per night, after the last one
    key = table_key(pl)
    return [] if key in st.get("_table", {}).get("done", []) else sorted(pl, key=lambda m: m["kickoff"])


def do_table(played: list, st: dict, dry: bool):
    """League table after the night's last big-team PL match: ESPN and football-data must agree on every
    position's points and games, and each team that played must show one game more than the last table."""
    rows, fd = espn_table(), fd_table()
    if not fd or [(r["pts"], r["p"]) for r in rows] != [(r["pts"], r["p"]) for r in fd]:
        log("table: ESPN and football-data differ (or FD missing), waiting")
        return
    t = st.setdefault("_table", {"name": "table", "done": [], "posts": [], "last": {}})
    prev = t.get("last", {})
    for m in played:
        for c in (m["home"], m["away"]):
            r = next((x for x in rows if x["code"] == c), None)
            if r and c in prev and r["p"] <= prev[c]["p"]:
                log(f"table: {c} games not updated yet, waiting")
                return
    png, cap = card_table(rows, played, {c: v["rank"] for c, v in prev.items()}, played[-1], OUT)
    key = table_key(played)
    t["last"] = {r["code"]: {"rank": r["rank"], "p": r["p"]} for r in rows}
    send("_table", "table", key, png, cap, st, dry)


def pending_check(m: dict, p: dict, waited: timedelta) -> str:
    """Is a queued goal card still true? "ok" / "wait" / "drop". Call only when both sources agree on m's score.

    A goal can be ruled out while its card waits for a photo (CHE-AVL 21 Dec 2026: a "1-2" card went out in a match
    that ended 0-2), so the queued score is rebuilt from the current goal list right before posting."""
    total = m["hs"] + m["as"]
    if p["i"] > total:
        return "drop"  # fewer goals now than when the card was queued
    if len(m["goals"]) < total:  # ESPN's goal list is behind its own score: cannot tell yet
        return "drop" if waited > GOAL_PHOTO_WAIT else "wait"
    h = sum(g["side"] == "home" for g in m["goals"][: p["i"]])
    return "ok" if (h, p["i"] - h) == (p["h"], p["a"]) else "drop"


def step(st: dict, dry: bool) -> bool:
    """One poll. Returns True while any big-team match (or the table after it) still needs watching."""
    global LAST_ALL
    all_m = espn_matches()
    LAST_ALL = all_m
    ms = [m for m in all_m if is_active(m, st)]
    fd = fd_scores() if ms else []
    for m in ms:
        s = st.setdefault(m["id"], {"name": f"{m['home']}-{m['away']}", "done": [], "posts": []})
        if m["state"] == "pre":
            do_lineups(m, s, st, dry)
            continue
        do_lineups(m, s, st, dry)  # line-up can still be missing right at kick-off
        f = fd_match(m, fd)
        agree = bool(f) and f["hs"] == m["hs"] and f["as"] == m["as"]
        log(f"{m['home']}-{m['away']} ESPN {m['hs']}-{m['as']} {m['status']} {m['clock']} | "
            f"FD {(str(f['hs']) + '-' + str(f['as']) + ' ' + f['status']) if f else 'none'}")
        if not agree:
            continue
        if m["state"] == "in":
            do_reds(m, s, st, dry)
        key = f"goal:{m['hs']}-{m['as']}"
        posted_goals = [d for d in s["done"] if d.startswith("goal:")]
        last_total = max([sum(map(int, d[5:].split("-"))) for d in posted_goals] or [0])
        total = m["hs"] + m["as"]
        m["_used_clips"] = s.setdefault("clips", [])
        pend = s.setdefault("pending", [])
        if m["state"] in ("in", "post") and total > last_total and len(m["goals"]) >= total:  # ESPN has the scorer
            # two goals between polls (MCI-CHE 2-2 -> 3-3, 13 Dec): one card per goal, in minute order;
            # the final score is the 2-source check, the steps in between come from ESPN's goal list
            h = a = 0
            for i, g in enumerate(m["goals"][:total], 1):
                h, a = (h + 1, a) if g["side"] == "home" else (h, a + 1)
                k = f"goal:{h}-{a}"
                if i > last_total and k not in s["done"] and not any(p["key"] == k for p in pend):
                    pend.append({"key": k, "h": h, "a": a, "i": i, "seen": datetime.now(timezone.utc).isoformat()})
            save_state(st)
        while pend:  # oldest first; each waits for its own match frame, then goes out with the crest
            p = pend[0]
            waited = datetime.now(timezone.utc) - datetime.fromisoformat(p["seen"])
            check = pending_check(m, p, waited)
            if check == "drop":
                log(f"{p['key']} dropped: the score is now {m['hs']}-{m['as']} (goal ruled out?)")
                pend.pop(0)
                save_state(st)
                continue
            if check == "wait":
                log(f"{p['key']} waiting for ESPN's goal list")
                break
            g = m["goals"][p["i"] - 1]
            probe = OUT / "photos" / "_probe_clip.jpg"
            ready = m["slug"] not in CLIP_LEAGUES or waited > GOAL_PHOTO_WAIT or \
                bool(clip_photo(m, g["who"], probe, list(s["clips"])))
            probe.unlink(missing_ok=True)
            if not ready:
                log(f"{p['key']} waiting for the match frame ({int(waited.total_seconds() // 60)} min)")
                break
            pend.pop(0)
            gm = {**m, "goals": m["goals"][: p["i"]]}
            publish(gm, "goal", p["h"], p["a"], st, dry)
        # half time: ESPN's status + the 2-source score (football-data's free feed lagged and never showed PAUSED
        # while ESPN was at half time, so no HT card was ever posted, 12-13 Dec)
        if pend:
            save_state(st)
            continue  # HT / FT only after every goal card is out, so the feed stays in order
        if m["status"] == "STATUS_HALFTIME" and f["status"] in ("PAUSED", "IN_PLAY", "LIVE") and "ht" not in s["done"]:
            publish(m, "ht", m["hs"], m["as"], st, dry)
        if m["state"] == "post" and f["status"] == "FINISHED" and "ft" not in s["done"]:
            seen = s.setdefault("ft_seen", datetime.now(timezone.utc).isoformat())
            waited = datetime.now(timezone.utc) - datetime.fromisoformat(seen)
            test = OUT / "photos" / "_probe.jpg"
            if report_photo(m, test) or waited > FT_PHOTO_WAIT:
                test.unlink(missing_ok=True)
                publish(m, "ft", m["hs"], m["as"], st, dry)
            else:
                save_state(st)
    played = table_due(all_m, st)
    if played:
        do_table(played, st, dry)
        return True
    return bool(ms)


def cmd_watch(dry: bool, max_min: int, every: int):
    if not os.getenv("FOOTBALL_DATA_KEY") and not dry:
        sys.exit("FOOTBALL_DATA_KEY missing: the 2-source rule cannot be met, nothing will be posted")
    global STATE
    if dry:
        STATE = OUT / "state_dry.json"  # a dry run never marks the real state
    st, t_end = load_state(), time.time() + max_min * 60
    while time.time() < t_end:
        wait = every
        try:
            if not step(st, dry):
                nk = next_kickoff(LAST_ALL)
                if not nk:
                    log(f"no big-team match within {KEEP_AHEAD}, stopping")
                    return
                # idle: sleep until the line-up window, checking at least every 10 min
                wait = int(min(600, max(every, (nk - LINEUP_BEFORE - datetime.now(timezone.utc)).total_seconds())))
                log(f"idle, next kick-off {nk.astimezone(TH):%d/%m %H:%M}, sleeping {wait}s")
        except Exception as e:  # noqa: BLE001
            log(f"poll error: {e}")
        time.sleep(max(1, min(wait, t_end - time.time())))
    log("time limit reached")
    if not dry and (next_kickoff(LAST_ALL) or any(m["state"] == "in" for m in LAST_ALL)):
        chain()


def next_kickoff(all_m: list) -> datetime | None:
    """Earliest big-team kick-off still to come within KEEP_AHEAD."""
    now = datetime.now(timezone.utc)
    ks = [m["kickoff"] for m in all_m if m["state"] == "pre" and m["kickoff"] - now < KEEP_AHEAD]
    return min(ks) if ks else None


def chain():
    """Start the next run of this workflow (workflow_dispatch is allowed with the job's own GITHUB_TOKEN)."""
    repo, tok = os.getenv("GITHUB_REPOSITORY"), os.getenv("GH_TOKEN")
    if not (repo and tok):
        return
    req = urllib.request.Request(f"https://api.github.com/repos/{repo}/actions/workflows/live.yml/dispatches",
                                 data=json.dumps({"ref": "main"}).encode(), method="POST",
                                 headers={"Authorization": f"Bearer {tok}", "Accept": "application/vnd.github+json"})
    try:
        urllib.request.urlopen(req, timeout=30)
        log("next run dispatched")
    except Exception as e:  # noqa: BLE001
        log(f"dispatch failed: {e}")


def cmd_check():
    st = load_state()
    all_m = espn_matches()
    active = any(is_active(m, st) for m in all_m) or bool(table_due(all_m, st)) or bool(next_kickoff(all_m))
    print(f"active={'true' if active else 'false'}")
    if os.getenv("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"], "a") as fh:
            fh.write(f"active={'true' if active else 'false'}\n")


def cmd_replay(slug: str, day: str, event: str):
    """Draw goal/HT-less/FT cards of a finished match from ESPN data (no posting, no 2-source check)."""
    board = get(f"https://site.api.espn.com/apis/site/v2/sports/soccer/{slug}/scoreboard?dates={day}")
    ev = next(e for e in board["events"] if e["id"] == event)
    m = parse_espn(ev, slug)
    m["_used_clips"] = []
    out = OUT / f"replay_{event}"
    h = a = 0
    for i, g in enumerate(m["goals"]):
        h, a = (h + 1, a) if g["side"] == "home" else (h, a + 1)
        print(card({**m, "goals": m["goals"][: i + 1]}, "goal", h, a, out)[0])
    print(card(m, "ft", m["hs"], m["as"], out)[0])


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("check")
    w = sub.add_parser("watch")
    w.add_argument("--dry-run", action="store_true")
    w.add_argument("--max-min", type=int, default=340)
    w.add_argument("--every", type=int, default=60)
    r = sub.add_parser("replay")
    r.add_argument("slug")
    r.add_argument("day", help="YYYYMMDD (UTC)")
    r.add_argument("event")
    a = ap.parse_args()
    if a.cmd == "check":
        cmd_check()
    elif a.cmd == "watch":
        cmd_watch(a.dry_run, a.max_min, a.every)
    else:
        cmd_replay(a.slug, a.day, a.event)

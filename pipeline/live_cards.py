"""Live match cards for FB/IG (user, 10 Dec 2026): goal, half-time and full-time cards for the 5 big teams.

Runs in GitHub Actions (cloud_live/, see docs/live_cards_setup.md) or locally:
  python pipeline/live_cards.py check                       is a big-team match on now? (prints active=true/false)
  python pipeline/live_cards.py watch [--dry-run]           poll every 60 s until no big-team match is live
  python pipeline/live_cards.py replay <slug> <YYYYMMDD> <id> draw every card of a finished match (test, never posts)

Rules (DECISIONS 10 Dec 2026): posts by itself, no approval (user pre-approved the format) · a score is posted only
when ESPN and football-data.org show the same score (no FOOTBALL_DATA_KEY -> nothing is posted) · photos are ESPN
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
from card_fulltime import render_fulltime  # noqa: E402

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
FT_PHOTO_WAIT = timedelta(minutes=40)  # wait for the match-report photo before falling back to a news photo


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

def code_of(team: dict) -> str:
    a = team.get("abbreviation", "UNK").upper()
    return ESPN_TO_OURS.get(a, a)


def espn_matches(days: tuple = (-1, 0, 1)) -> list[dict]:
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
    return {"id": ev["id"], "slug": slug, "kickoff": datetime.fromisoformat(ev["date"].replace("Z", "+00:00")),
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
    who = re.search(r"Photo by (.+)", im.get("caption") or "")
    c = who.group(1) if who else (im.get("credit") or "")
    return re.sub(r"^\s*Photo by\s*", "", c, flags=re.I).strip()[:80] or "ESPN"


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
            if last and last in cap:
                best.append((0, im))
            elif not last and team and team in cap:
                best.append((1, im))
            break
    for _, im in sorted(best, key=lambda x: x[0]):
        if _save(im["url"], dest):
            return _credit(im)
    return None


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
    if photo_ok:
        if kind == "ft":
            credit = report_photo(m, photo)
        if not credit:
            side = last["side"] if (kind == "goal" and last) else ("home" if hs >= as_ else "away")
            if m[side] not in BIG and {m["home"], m["away"]} & BIG:  # prefer the big team's photo
                side = "home" if m["home"] in BIG else "away"
            credit = news_photo(m, side, last["who"] if kind == "goal" and last else "", photo)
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
    render_fulltime(spec, png, out_dir)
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
        return m["kickoff"] - now < timedelta(minutes=20)
    s = st.get(m["id"], {})
    return "ft" not in s.get("done", []) and now - m["kickoff"] < timedelta(hours=4)


def publish(m: dict, kind: str, hs: int, as_: int, st: dict, dry: bool, photo_ok: bool = True):
    png, cap = card(m, kind, hs, as_, OUT, photo_ok)
    s = st.setdefault(m["id"], {"name": f"{m['home']}-{m['away']}", "done": [], "posts": []})
    if dry:
        log(f"DRY {kind} {m['home']} {hs}-{as_} {m['away']} -> {png.name}")
    else:
        fb, img_url = post_fb(png, cap)
        s["done"].append(kind if kind != "goal" else f"goal:{hs}-{as_}")  # mark before IG: never double-post FB
        save_state(st)
        git_sync([STATE], f"state {m['home']}-{m['away']} {kind}")
        ig = ""
        try:
            ig = post_ig(img_url, cap)
        except Exception as e:  # noqa: BLE001
            log(f"IG failed: {e}")
        s["posts"].append({"kind": kind, "score": f"{hs}-{as_}", "fb": fb, "ig": ig,
                           "at": datetime.now(TH).strftime("%Y-%m-%d %H:%M")})
        save_state(st)
        git_sync([STATE], f"state {m['home']}-{m['away']} {kind}")
        log(f"posted {kind} {m['home']} {hs}-{as_} {m['away']} fb={fb} ig={ig or '-'}")
        return
    s["done"].append(kind if kind != "goal" else f"goal:{hs}-{as_}")
    save_state(st)


def step(st: dict, dry: bool) -> bool:
    """One poll. Returns True while any big-team match still needs watching."""
    ms = [m for m in espn_matches() if is_active(m, st)]
    if not ms:
        return False
    fd = fd_scores()
    for m in ms:
        s = st.setdefault(m["id"], {"name": f"{m['home']}-{m['away']}", "done": [], "posts": []})
        f = fd_match(m, fd)
        agree = bool(f) and f["hs"] == m["hs"] and f["as"] == m["as"]
        log(f"{m['home']}-{m['away']} ESPN {m['hs']}-{m['as']} {m['status']} {m['clock']} | "
            f"FD {(str(f['hs']) + '-' + str(f['as']) + ' ' + f['status']) if f else 'none'}")
        if not agree:
            continue
        key = f"goal:{m['hs']}-{m['as']}"
        posted_goals = [d for d in s["done"] if d.startswith("goal:")]
        last_total = max([sum(map(int, d[5:].split("-"))) for d in posted_goals] or [0])
        if m["state"] == "in" and m["hs"] + m["as"] > last_total and key not in s["done"]:
            if len(m["goals"]) >= m["hs"] + m["as"]:  # wait until ESPN has the scorer
                publish(m, "goal", m["hs"], m["as"], st, dry)
        if m["status"] == "STATUS_HALFTIME" and f["status"] == "PAUSED" and "ht" not in s["done"]:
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
    return True


def cmd_watch(dry: bool, max_min: int, every: int):
    if not os.getenv("FOOTBALL_DATA_KEY") and not dry:
        sys.exit("FOOTBALL_DATA_KEY missing: the 2-source rule cannot be met, nothing will be posted")
    global STATE
    if dry:
        STATE = OUT / "state_dry.json"  # a dry run never marks the real state
    st, t_end = load_state(), time.time() + max_min * 60
    while time.time() < t_end:
        try:
            if not step(st, dry):
                log("no big-team match live, stopping")
                return
        except Exception as e:  # noqa: BLE001
            log(f"poll error: {e}")
        time.sleep(every)
    log("time limit reached")


def cmd_check():
    st = load_state()
    active = any(is_active(m, st) for m in espn_matches())
    print(f"active={'true' if active else 'false'}")
    if os.getenv("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"], "a") as fh:
            fh.write(f"active={'true' if active else 'false'}\n")


def cmd_replay(slug: str, day: str, event: str):
    """Draw goal/HT-less/FT cards of a finished match from ESPN data (no posting, no 2-source check)."""
    board = get(f"https://site.api.espn.com/apis/site/v2/sports/soccer/{slug}/scoreboard?dates={day}")
    ev = next(e for e in board["events"] if e["id"] == event)
    m = parse_espn(ev, slug)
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

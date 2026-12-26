#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
بيجيب بيانات فانتازي بريميرليج من الـAPI الرسمي ويكتبها في data/latest.json
Python 3 بس، من غير أي مكتبة خارجية (urllib + json).

طريقة التشغيل:
    python3 scripts/update.py
    python3 scripts/update.py --entry-id 1234567
    python3 scripts/update.py --out /tmp/test.json
"""

import argparse
import datetime
import json
import sys
import urllib.error
import urllib.request
from pathlib import Path

API = "https://fantasy.premierleague.com/api"
HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; FPL-Team-App/1.0)"}
ROOT = Path(__file__).resolve().parent.parent

# عامل صعوبة الماتش (1 سهل جداً .. 5 صعب جداً)
DIFF_FACTOR = {1: 1.06, 2: 1.03, 3: 1.00, 4: 0.96, 5: 0.92}
AR_DAYS = ["الاثنين", "الثلاثاء", "الأربعاء", "الخميس", "الجمعة", "السبت", "الأحد"]
AR_MONTHS = ["يناير", "فبراير", "مارس", "أبريل", "مايو", "يونيو",
             "يوليو", "أغسطس", "سبتمبر", "أكتوبر", "نوفمبر", "ديسمبر"]
POS_AR = {1: "حارس", 2: "دفاع", 3: "وسط", 4: "هجوم"}
STATUS_AR = {"i": "مصاب", "s": "موقوف", "d": "مشكوك فيه", "u": "مش متاح", "n": "مش متاح"}
OUT_OF_PLAY = ("i", "s", "u", "n")


# ---------- أدوات صغيرة ----------

def num(value, default=None):
    try:
        if value is None or value == "":
            return default
        return float(value)
    except (TypeError, ValueError):
        return default


def get_json(url, timeout=30):
    req = urllib.request.Request(url, headers=HEADERS)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def try_json(url, timeout=30):
    """بيرجع (data, error) وبيكمل لو الصفحة مش موجودة."""
    try:
        return get_json(url, timeout=timeout), None
    except urllib.error.HTTPError as exc:
        return None, "HTTP %s" % exc.code
    except Exception as exc:  # noqa: BLE001 - أي مشكلة شبكة مش المفروض توقف السكربت
        return None, str(exc)[:150]


def cairo_tz():
    try:
        from zoneinfo import ZoneInfo
        return ZoneInfo("Africa/Cairo")
    except Exception:  # noqa: BLE001 - لو مفيش tzdata نرجع لـ UTC+2
        return datetime.timezone(datetime.timedelta(hours=2))


CAIRO = cairo_tz()


def parse_utc(text):
    if not text:
        return None
    try:
        clean = text.replace("Z", "+00:00")
        return datetime.datetime.fromisoformat(clean)
    except ValueError:
        return None


def fmt_cairo(dt):
    """السبت 26 ديسمبر الساعة 13:00"""
    if dt is None:
        return ""
    local = dt.astimezone(CAIRO)
    return "%s %d %s الساعة %02d:%02d" % (
        AR_DAYS[local.weekday()], local.day, AR_MONTHS[local.month - 1],
        local.hour, local.minute,
    )


def iso_utc(dt):
    return dt.astimezone(datetime.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


# ---------- قراءة الإعدادات ----------

def load_config(path):
    try:
        with open(path, "r", encoding="utf-8") as fh:
            raw = json.load(fh)
    except FileNotFoundError:
        return 0
    except (ValueError, OSError) as exc:
        print("تحذير: config.json فيه مشكلة (%s) - هنشتغل من غير رقم فريق" % exc, file=sys.stderr)
        return 0
    try:
        return int(raw.get("entry_id", 0) or 0)
    except (TypeError, ValueError):
        return 0


# ---------- الحسابات ----------

def minutes_ratio(player, current_gw):
    """قد إيه بيلعب من أول الموسم (0 لـ 1)."""
    played = num(player.get("minutes", player.get("minutes_season")), 0.0) or 0.0
    expected = max(current_gw, 1) * 90.0
    return max(0.0, min(1.0, played / expected)) if expected else 0.0


def projection(player, next_fixture, mins_last6, recent_avg=None):
    """توقع تقريبي للنقط في الجيم ويك الجاي (مش ضمانة).

    خليط من الفورم ومعدل النقط لكل ماتش (ومعدل آخر 6 جيم ويكس لو متاح)،
    متعدل بصعوبة الماتش وبالملعب، وبعدين عامل الدقايق والحالة.
    """
    form = num(player.get("form"), 0.0) or 0.0
    per_game = num(player.get("points_per_game"), 0.0) or 0.0
    if recent_avg is not None:
        base = 0.50 * form + 0.25 * per_game + 0.25 * recent_avg
    else:
        base = 0.65 * form + 0.35 * per_game
    ep = num(player.get("ep_next"), 0.0) or 0.0
    if ep > 0:
        base = 0.75 * base + 0.25 * ep
    factor = DIFF_FACTOR.get(next_fixture["difficulty"] if next_fixture else 3, 1.0)
    if next_fixture and next_fixture.get("home"):
        factor *= 1.03
    value = base * factor

    if mins_last6 < 180:
        value *= 0.55
    elif mins_last6 < 300:
        value *= 0.82

    status = player.get("status", "a")
    chance = num(player.get("chance_of_playing_next_round"), None)
    if status in OUT_OF_PLAY:
        value = 0.0
    elif chance is not None and chance < 100:
        value *= chance / 100.0

    return round(max(value, 0.0), 2)


def squad_flag(player, mins_last6, minutes_played_ratio):
    status = player.get("status", "a")
    if status in STATUS_AR:
        return STATUS_AR[status]
    chance = num(player.get("chance_of_playing_next_round"), None)
    if chance is not None and chance < 100:
        return "مشكوك فيه (%d%%)" % int(chance)
    if minutes_played_ratio < 0.45 or mins_last6 < 270:
        return "ممكن يبدأ بدكة"
    return ""


def pick_lineup(players):
    """بيختار أحسن 11 بتشكيل قانوني، وكابتن ووصيف."""
    goalkeepers = [p for p in players if p["pos_id"] == 1]
    defenders = [p for p in players if p["pos_id"] == 2]
    midfielders = [p for p in players if p["pos_id"] == 3]
    forwards = [p for p in players if p["pos_id"] == 4]

    for group in (goalkeepers, defenders, midfielders, forwards):
        group.sort(key=lambda p: (-p["proj"], p["price"]))

    best = None
    for d_count in (3, 4, 5):
        for m_count in (2, 3, 4, 5):
            for f_count in (1, 2, 3):
                if d_count + m_count + f_count != 10:
                    continue
                if len(goalkeepers) < 1 or len(defenders) < d_count:
                    continue
                if len(midfielders) < m_count or len(forwards) < f_count:
                    continue
                chosen = ([goalkeepers[0]] + defenders[:d_count]
                          + midfielders[:m_count] + forwards[:f_count])
                total = sum(p["proj"] for p in chosen)
                if best is None or total > best[0] + 1e-9:
                    best = (total, chosen, "%d-%d-%d" % (d_count, m_count, f_count))

    if best is None:  # تشكيلة ناقصة - بنعرض اللي موجود
        chosen = [p for p in players if p["proj"] > 0][:11]
        return {"formation": "", "starters": [p["id"] for p in chosen],
                "captain": chosen[0]["id"] if chosen else None,
                "vice": chosen[1]["id"] if len(chosen) > 1 else None}

    starters = best[1]
    ranked = sorted(starters, key=lambda p: -p["proj"])
    bench_pool = [p for p in players if p["id"] not in {s["id"] for s in starters}]
    bench_gk = sorted([p for p in bench_pool if p["pos_id"] == 1], key=lambda p: -p["proj"])
    bench_out = sorted([p for p in bench_pool if p["pos_id"] != 1], key=lambda p: -p["proj"])
    bench = bench_gk[:1] + bench_out

    return {
        "formation": best[2],
        "starters": [p["id"] for p in starters],
        "captain": ranked[0]["id"] if ranked else None,
        "vice": ranked[1]["id"] if len(ranked) > 1 else None,
        "bench": [p["id"] for p in bench],
        "projected_points": round(best[0], 1),
    }


def transfer_ideas(squad, pool, fixtures_by_team, club_counts, bank, limit=3):
    """أرخص/أحسن بدائل في نفس المركز، بحد أقصى 3 لاعبين من نفس النادي."""
    squad_ids = {p["id"] for p in squad}
    weakest = sorted(squad, key=lambda p: (p["proj"], -p["price"]))[:limit]
    ideas = []

    for out_player in weakest:
        budget = round(out_player["price"] + bank + 1e-9, 1)
        candidates = []
        for player in pool:
            if player["id"] in squad_ids or player["pos_id"] != out_player["pos_id"]:
                continue
            if player["price"] > budget:
                continue
            clubs = dict(club_counts)
            if player["team_id"] == out_player["team_id"]:
                clubs[player["team_id"]] = clubs.get(player["team_id"], 0) - 1
            if clubs.get(player["team_id"], 0) >= 3:
                continue
            next_fixture = player["next_fixtures"][0] if player["next_fixtures"] else None
            ratio = minutes_ratio(player, player["_current_gw"])
            if ratio < 0.4:
                continue
            score = (0.60 * (num(player.get("form"), 0.0) or 0.0)
                     + 0.40 * (num(player.get("points_per_game"), 0.0) or 0.0))
            score *= DIFF_FACTOR.get(next_fixture["difficulty"] if next_fixture else 3, 1.0)
            if next_fixture and next_fixture.get("home"):
                score *= 1.03
            if ratio < 0.65:
                score *= 0.8
            candidates.append({
                "id": player["id"],
                "name": player["name"],
                "club": player["club"],
                "pos_id": player["pos_id"],
                "price": player["price"],
                "total_points": player["total_points"],
                "form": player["form"],
                "points_per_game": player["points_per_game"],
                "minutes_season": player.get("minutes_season", 0),
                "next_fixtures": player["next_fixtures"][:2],
                "extra_cost": round(player["price"] - out_player["price"], 1),
                "score": round(score, 2),
            })
        candidates.sort(key=lambda c: -c["score"])
        if not candidates:
            continue
        ideas.append({
            "out_id": out_player["id"],
            "out_name": out_player["name"],
            "out_club": out_player["club"],
            "out_pos_id": out_player["pos_id"],
            "out_price": out_player["price"],
            "out_proj": out_player["proj"],
            "out_flag": out_player["flag"],
            "candidates": candidates[:3],
        })
    return ideas


# ---------- البرنامج الرئيسي ----------

def build(entry_id, out_path):
    now = datetime.datetime.now(datetime.timezone.utc)
    print("بنجيب بيانات الليج...")
    bootstrap = get_json("%s/bootstrap-static/" % API)

    teams = {t["id"]: t for t in bootstrap["teams"]}
    elements = {e["id"]: e for e in bootstrap["elements"]}
    events = bootstrap["events"]

    current_event = next((e for e in events if e.get("is_current")), None)
    next_event = next((e for e in events if e.get("is_next")), None)
    if current_event is None:
        played = [e for e in events if e.get("finished")]
        current_event = played[-1] if played else events[0]
    target_event = next_event or current_event
    current_gw = current_event["id"]

    warnings = []

    # مباريات الجيم ويك الجاي + اللي بعده (3 جيم ويكس)
    gameweeks = [target_event["id"] + offset for offset in range(3)]
    gameweeks = [gw for gw in gameweeks if any(e["id"] == gw for e in events)]
    fixtures_by_team = {tid: [] for tid in teams}
    for gw in gameweeks:
        fixtures, error = try_json("%s/fixtures/?event=%d" % (API, gw))
        if error:
            warnings.append("مباريات جيم ويك %d مش جاية (%s)" % (gw, error))
            continue
        for fixture in fixtures or []:
            home_id, away_id = fixture["team_h"], fixture["team_a"]
            kickoff = parse_utc(fixture.get("kickoff_time"))
            if home_id in fixtures_by_team:
                fixtures_by_team[home_id].append({
                    "gw": gw, "opponent": teams[away_id]["short_name"],
                    "home": True, "difficulty": fixture.get("team_h_difficulty", 3),
                    "kickoff": iso_utc(kickoff) if kickoff else None,
                })
            if away_id in fixtures_by_team:
                fixtures_by_team[away_id].append({
                    "gw": gw, "opponent": teams[home_id]["short_name"],
                    "home": False, "difficulty": fixture.get("team_a_difficulty", 3),
                    "kickoff": iso_utc(kickoff) if kickoff else None,
                })

    def base_player(element):
        team = teams.get(element["team"], {})
        next_fixtures = fixtures_by_team.get(element["team"], [])
        return {
            "id": element["id"],
            "name": element.get("web_name") or element.get("second_name", ""),
            "full_name": "%s %s" % (element.get("first_name", ""), element.get("second_name", "")),
            "pos_id": element["element_type"],
            "pos": POS_AR.get(element["element_type"], ""),
            "team_id": element["team"],
            "club": team.get("short_name", ""),
            "club_name": team.get("name", ""),
            "price": round(num(element.get("now_cost"), 0) / 10.0, 1),
            "total_points": element.get("total_points", 0),
            "form": num(element.get("form"), 0.0) or 0.0,
            "points_per_game": num(element.get("points_per_game"), 0.0) or 0.0,
            "selected_by": num(element.get("selected_by_percent"), 0.0) or 0.0,
            "status": element.get("status", "a"),
            "news": (element.get("news") or "").strip(),
            "chance_of_playing": num(element.get("chance_of_playing_next_round"), None),
            "next_fixtures": next_fixtures[:3],
            "ep_next": num(element.get("ep_next"), None),
            "minutes_season": element.get("minutes", 0),
            "_current_gw": current_gw,
        }

    deadline = parse_utc(target_event.get("deadline_time"))

    data = {
        "generated_at": iso_utc(now),
        "generated_at_cairo": fmt_cairo(now),
        "season": bootstrap.get("game_settings", {}).get("season_name", ""),
        "gameweek": {
            "current": current_gw,
            "target": target_event["id"],
            "target_name": target_event.get("name", ""),
            "deadline": iso_utc(deadline) if deadline else None,
            "deadline_cairo": fmt_cairo(deadline),
            "deadline_passed": bool(deadline and now >= deadline),
            "finished": bool(target_event.get("finished")),
        },
        "entry": None,
        "squad": [],
        "lineup": None,
        "transfers": [],
        "warnings": warnings,
    }

    if not entry_id or entry_id <= 0:
        warnings.append("مفيش رقم فريق في config.json - البيانات دي لليج بس.")
        data["entry_error"] = "no_entry_id"
        return data

    entry, entry_error = try_json("%s/entry/%d/" % (API, entry_id))
    if entry_error:
        warnings.append("رقم الفريق %d مش راجع من الموقع (%s) - البيانات دي لليج بس."
                        % (entry_id, entry_error))
        data["entry_error"] = entry_error
        return data

    picks = None
    picks_event = None
    for gw in (target_event["id"], current_gw, current_gw - 1):
        candidate, error = try_json("%s/entry/%d/event/%d/picks/" % (API, entry_id, gw))
        if candidate and candidate.get("picks"):
            picks, picks_event = candidate, gw
            break
    if picks is None:
        warnings.append("مش لاقي تشكيلة فريقك على الموقع - يمكن الموسم لسه ما بدأش.")
        data["entry_error"] = "no_picks"
        data["entry"] = {
            "id": entry_id,
            "team_name": entry.get("name", ""),
            "manager": ("%s %s" % (entry.get("player_first_name", ""),
                                   entry.get("player_last_name", ""))).strip(),
        }
        return data

    history = picks.get("entry_history", {}) or {}
    bank = num(history.get("bank"), num(entry.get("last_deadline_bank"), 0)) / 10.0
    squad_value = num(history.get("value"), num(entry.get("last_deadline_value"), 0)) / 10.0

    data["entry"] = {
        "id": entry_id,
        "team_name": entry.get("name", ""),
        "manager": ("%s %s" % (entry.get("player_first_name", ""),
                               entry.get("player_last_name", ""))).strip(),
        "bank": round(bank, 1),
        "squad_value": round(squad_value, 1),
        "total_points": history.get("total_points"),
        "event_points": history.get("points"),
        "picks_gameweek": picks_event,
        "active_chip": picks.get("active_chip"),
    }

    # تشكيلة الفريق + آخر 6 جيم ويكس لكل لاعب
    squad = []
    for pick in picks["picks"]:
        element = elements.get(pick["element"])
        if not element:
            continue
        player = base_player(element)
        summary, error = try_json("%s/element-summary/%d/" % (API, element["id"]))
        recent = []
        if error:
            warnings.append("تفاصيل اللاعب %s مش جاية" % player["name"])
        else:
            rows = [h for h in summary.get("history", []) if (h.get("round") or 0) <= current_gw]
            rows.sort(key=lambda h: (h.get("round") or 0))
            recent = rows[-6:]
        mins_last6 = sum(int(num(r.get("minutes"), 0) or 0) for r in recent)
        player["minutes_last6"] = [int(num(r.get("minutes"), 0) or 0) for r in recent]
        player["mins_last6_total"] = mins_last6
        player["points_last6"] = sum(int(num(r.get("total_points"), 0) or 0) for r in recent)
        player["pick_position"] = pick.get("position")
        player["is_captain"] = bool(pick.get("is_captain"))
        player["is_vice"] = bool(pick.get("is_vice_captain"))
        recent_avg = (player["points_last6"] / float(len(recent))) if recent else None
        player["proj"] = projection(element, player["next_fixtures"][0] if player["next_fixtures"] else None,
                                    mins_last6, recent_avg)
        player["flag"] = squad_flag(element, mins_last6, minutes_ratio(element, current_gw))
        squad.append(player)

    squad.sort(key=lambda p: (p["pos_id"], -(p["proj"] or 0)))

    club_counts = {}
    for player in squad:
        club_counts[player["team_id"]] = club_counts.get(player["team_id"], 0) + 1

    pool = [base_player(e) for e in bootstrap["elements"] if not e.get("removed")]

    lineup = pick_lineup(squad)
    by_id = {p["id"]: p for p in squad}
    if lineup.get("captain") in by_id:
        lineup["captain_name"] = by_id[lineup["captain"]]["name"]
    if lineup.get("vice") in by_id:
        lineup["vice_name"] = by_id[lineup["vice"]]["name"]
    current_captain = next((p for p in squad if p["is_captain"]), None)
    lineup["current_captain_name"] = current_captain["name"] if current_captain else ""

    data["squad"] = squad
    data["lineup"] = lineup
    data["transfers"] = transfer_ideas(squad, pool, fixtures_by_team, club_counts, bank)

    out_path.parent.mkdir(parents=True, exist_ok=True)
    return data


def main():
    parser = argparse.ArgumentParser(description="تحديث بيانات فانتازي")
    parser.add_argument("--entry-id", type=int, default=None, help="رقم الفريق (بيغلب اللي في config.json)")
    parser.add_argument("--config", default=str(ROOT / "config.json"))
    parser.add_argument("--out", default=str(ROOT / "data" / "latest.json"))
    args = parser.parse_args()

    entry_id = args.entry_id if args.entry_id is not None else load_config(args.config)

    try:
        data = build(entry_id, Path(args.out))
    except Exception as exc:  # noqa: BLE001
        print("فشل التحديث: %s" % exc, file=sys.stderr)
        return 1

    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with open(out_path, "w", encoding="utf-8") as fh:
        json.dump(data, fh, ensure_ascii=False, indent=1)

    print("اتكتب %s | جيم ويك %s | %d لاعب | %d اقتراح تبديل"
          % (out_path, data["gameweek"]["target"], len(data["squad"]), len(data["transfers"])))
    for warning in data["warnings"]:
        print("تحذير: %s" % warning)
    return 0


if __name__ == "__main__":
    sys.exit(main())

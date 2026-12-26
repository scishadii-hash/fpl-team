"""يكتب data/league.json: النتايج (FPL، ولو فشل openfootball)، الهدافين، وتاريخ المواجهات."""
import json, urllib.request
from pathlib import Path

FPL = "https://fantasy.premierleague.com/api/"
OF = "https://raw.githubusercontent.com/openfootball/football.json/master/%s/en.1.json"
NAMES = dict(zip("Arsenal,Aston Villa,Bournemouth,Brentford,Brighton,Burnley,Chelsea,Coventry,Crystal Palace,Everton,Fulham,Hull,Ipswich,Leeds,Leicester,Liverpool,Manchester City,Manchester United,Newcastle,Norwich,Nottingham,Southampton,Sunderland,Tottenham,Watford,West Ham,Wolverhampton,Luton,Sheffield United".split(","),
    "ARS,AVL,BOU,BRE,BHA,BUR,CHE,COV,CRY,EVE,FUL,HUL,IPS,LEE,LEI,LIV,MCI,MUN,NEW,NOR,NFO,SOU,SUN,TOT,WAT,WHU,WOL,LUT,SHU".split(",")))

def get(url):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.load(r)

def season(name):
    code = lambda t: next((c for n, c in NAMES.items() if n in t), t)
    ft = lambda m: m["score"] if isinstance(m.get("score"), list) else (m.get("score") or {}).get("ft")
    return [{"d": m["date"], "h": code(m["team1"]), "a": code(m["team2"]), "s": ft(m)}
            for m in get(OF % name)["matches"] if ft(m)]

out = {"scorers": [], "assists": []}
try:
    boot = get(FPL + "bootstrap-static/")
    code = {t["id"]: t["short_name"] for t in boot["teams"]}
    out["results"] = [{"d": (f["kickoff_time"] or "")[:10], "gw": f["event"], "h": code[f["team_h"]], "a": code[f["team_a"]],
                       "s": [f["team_h_score"], f["team_a_score"]]} for f in get(FPL + "fixtures/") if f["team_h_score"] is not None]
    for key, field in (("scorers", "goals_scored"), ("assists", "assists")):
        best = sorted(boot["elements"], key=lambda p: -p[field])[:10]
        out[key] = [{"name": p["web_name"], "club": code[p["team"]], "n": p[field]} for p in best]
    out["source"] = "FPL"
    out["players"] = [{"id": p["id"], "name": p["web_name"], "club": code[p["team"]], "pos_id": p["element_type"],
                       "pos": ["حارس", "دفاع", "وسط", "هجوم"][p["element_type"] - 1], "price": p["now_cost"] / 10,
                       "total_points": p["total_points"], "form": float(p["form"])}
                      for p in boot["elements"] if 1 <= p["element_type"] <= 4]
except Exception as exc:
    print("FPL غير متاح:", exc)
    out["results"], out["source"] = season("2026-27"), "openfootball"
out["history"] = []
for y in ("2021-22", "2022-23", "2023-24", "2024-25", "2025-26"):
    try:
        out["history"] += season(y)
    except Exception as exc:
        print(y, exc)
(Path(__file__).resolve().parent.parent / "data" / "league.json").write_text(json.dumps(out, separators=(",", ":")), encoding="utf-8")
print(out["source"], len(out["results"]), len(out["history"]))

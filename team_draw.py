"""
Team-Auslosung (Teamed-Club): Admin-Endpunkte.

  POST /admin/team-draw/preview  {championship_id, seed?, runs?, team_size_pref?}  -> berechnet nur, schreibt NICHTS
  POST /admin/team-draw/save     {championship_id, seed, teams:[{name,color,members:[..]}]}
                                  -> schreibt teams/team_members (wie /teams/save) + Protokoll in team_draw_runs

Rechenlogik: team_lottery.py (liegt daneben). Ablauf, Regeln und Hintergruende:
claude/team_lottery_concept.md. ELO-Basis ist Overall (elo_state.state_json.ratings.overall).
Wer noch kein Rating hat (z. B. neuer Fahrer ohne Event in einem anderen Club), bekommt das
Standard-Rating (1500 / sigma 350) und wird in der Vorschau als "unrated" markiert.

Teamanzahl und -groessen ergeben sich aus der Teilnehmerzahl und der vom Admin gewaehlten
Wunsch-Teamgroesse (championships.team_size_pref, Standard 3): normal Wunschgroesse +-1,
+-2 nur im aeussersten Notfall. Keine feste Obergrenze fuer die Teamanzahl.
"""
from __future__ import annotations

import json
import random
import re
import time
from urllib.parse import quote

from flask import jsonify, request

import team_lottery as TL
from team_signup import analyze_wishes, clamp_team_size

_ID_RE = re.compile(r"^[A-Za-z0-9_\-]{1,64}$")
MAX_PLAYERS = 100          # Rechenzeit-Schutz (Simulation + Balancing), keine fachliche Grenze
DEFAULT_MU, DEFAULT_SIGMA = 1500.0, 350.0

# Platzhalter-Teamnamen "Team [Farbe]" (Anzeigename, Hex fuer teams.color).
# Reicht die Liste nicht (mehr Teams als Farben), bekommen weitere Runden eine Nummer: "Team Pink 2".
COLORS = [
    ("Pink", "#FF4FA3"), ("Light Blue", "#5BC8F5"), ("Gold", "#E8B923"), ("Red", "#D93636"),
    ("Dark Blue", "#1F3FA8"), ("Silver", "#C0C4C8"), ("Green", "#2FB14E"), ("Orange", "#F28C28"),
    ("Purple", "#8E44C8"), ("White", "#F4F4F4"), ("Turquoise", "#1CB8A8"), ("Yellow", "#F5E336"),
    ("Black", "#2A2A2A"), ("Brown", "#8B5A2B"), ("Mint", "#8FE3B5"), ("Magenta", "#C2185B"),
    ("Dark Green", "#1B5E32"), ("Burgundy", "#7A1F3D"), ("Beige", "#D8C3A0"), ("Grey", "#808488"),
    ("Coral", "#FF6F61"), ("Indigo", "#3F3FA0"), ("Bronze", "#B0713A"), ("Lime", "#B5E61D"),
    ("Lilac", "#BFA2DB"),
]


def team_label(k):
    """k-tes Team (0-basiert) -> (Name, Farbe). Nach einer vollen Farb-Runde: 'Pink 2', 'Pink 3', ..."""
    name, color = COLORS[k % len(COLORS)]
    rnd = k // len(COLORS)
    return (f"Team {name}" if rnd == 0 else f"Team {name} {rnd + 1}"), color


_ELO_CACHE = {"t": 0.0, "data": None}
ELO_CACHE_SECONDS = 120   # elo_state ist ~1,5 MB: bei Best-of-N-Laeufen nicht bei jedem Teil-Aufruf neu laden (Egress)
EP_SEED = 1               # Seed der Punkte-Simulation: fest, damit ein Seed immer dieselben Teams ergibt
MAX_RUNS_PER_CALL = 6     # Laeufe pro HTTP-Aufruf (Timeout-Schutz); das Frontend ruft mehrfach auf


def _load_overall(sb_get):
    now = time.time()
    if _ELO_CACHE["data"] is not None and now - _ELO_CACHE["t"] < ELO_CACHE_SECONDS:
        return _ELO_CACHE["data"]
    rows = sb_get("elo_state", "select=state_json&limit=1")
    if not rows:
        return {}
    sj = rows[0]["state_json"]
    if isinstance(sj, str):
        sj = json.loads(sj)
    data = (sj.get("ratings") or {}).get("overall") or {}
    _ELO_CACHE.update(t=now, data=data)
    return data


def _team_size_pref(sb_get, cid, override=None):
    """Wunsch-Teamgroesse: Override aus der Anfrage, sonst championships.team_size_pref, sonst 3."""
    if override not in (None, ""):
        return clamp_team_size(override)
    try:
        rows = sb_get("championships", f"id=eq.{quote(str(cid), safe='')}&select=team_size_pref&limit=1")
        return clamp_team_size(rows[0].get("team_size_pref")) if rows else TL.DEFAULT_PREF
    except Exception:   # Spalte fehlt (team_size.sql noch nicht gelaufen)
        return TL.DEFAULT_PREF


def _rank_key(res):
    """Besser = kleiner. Erst Toleranz (<= 10 %), dann moeglichst wenige aufgeloeste Gruppen,
    dann moeglichst viele erfuellte Wuensche, dann kleinste Abweichung."""
    return (res["max_dev"] > 0.10, len(res["dissolved"]), -res["soft_ok"], res["max_dev"])


def _held_names(sb_get, cid):
    """Anmeldungen mit >= 2 Flags, die noch nicht freigegeben sind (team_signup_holds): fehlen in der Auslosung."""
    try:
        return {r["driver_name"] for r in sb_get("team_signup_holds",
                f"championship_id=eq.{quote(str(cid), safe='')}&admitted=eq.false&select=driver_name")}
    except Exception:
        return set()


def compute_plan(sb_get, cid, seed, runs=1, pref=None):
    """Berechnung fuer eine Championship: `runs` Laeufe mit den Seeds seed, seed+1, ... und der beste
    wird zurueckgegeben (s. _rank_key). Rueckgabe (dict, None) oder (None, (fehlertext, status))."""
    q = lambda v: quote(str(v), safe="")
    pref = _team_size_pref(sb_get, cid, pref)
    min_n = TL.min_players(pref)
    held = _held_names(sb_get, cid)
    signups = [r["driver_name"] for r in sb_get("team_signups", f"championship_id=eq.{q(cid)}&select=driver_name&order=signed_up_at.asc")
               if r["driver_name"] not in held]
    n = len(signups)
    if n < min_n:
        return None, (f"Bei Wunsch-Teamgroesse {pref} braucht es mindestens {min_n} Anmeldungen (aktuell {n})", 400)
    if n > MAX_PLAYERS:
        return None, (f"Hoechstens {MAX_PLAYERS} Anmeldungen moeglich (aktuell {n})", 400)
    wishes = {w["driver_name"]: w["partner_name"]
              for w in sb_get("team_wishes", f"championship_id=eq.{q(cid)}&select=driver_name,partner_name")}
    overall = _load_overall(sb_get)

    rating, unrated = {}, []
    for nm in signups:
        r = overall.get(nm)
        if r and r.get("mu") is not None:
            rating[nm] = (float(r["mu"]), float(r.get("sigma", DEFAULT_SIGMA)))
        else:
            rating[nm] = (DEFAULT_MU, DEFAULT_SIGMA)
            unrated.append(nm)

    # Placement: Fahrer ohne ELO werden anhand ihrer Zeiten auf den 3 Placement-Stages eingeordnet
    # (placement_resolve.placement_ratings). Wer keine Zeit hat, bleibt bei 1500 / sigma 350 ("unrated").
    placed, placement_error = {}, None
    if unrated:
        try:
            import placement_resolve as PR
        except ImportError:
            placement_error = "placement_resolve.py nicht gefunden"
        else:
            try:
                found = PR.placement_ratings(unrated, overall)
                for nm, r in found.items():
                    if r.get("mu") is not None:
                        rating[nm] = (float(r["mu"]), float(r["sigma"]))
                        placed[nm] = sum(1 for st in r["stages"] if st.get("mu") is not None)
            except Exception as e:
                placement_error = f"Placement-Abfrage fehlgeschlagen: {e}"
    unrated = [nm for nm in unrated if nm not in placed]

    ep = TL.expected_points(rating, sims=4000, seed=EP_SEED)
    runs = max(1, min(int(runs), MAX_RUNS_PER_CALL))
    cand = []
    for i in range(runs):
        s = seed + i
        try:
            plan = TL.plan_teams(ep, signups, wishes, seed=s, iters=12000, restarts=2, pref=pref)
        except ValueError as e:
            return None, (str(e), 400)
        info = plan["info"]
        cand.append({"seed": s, "plan": plan, "max_dev": info["max_dev"], "soft_ok": info["soft_ok"],
                     "soft_total": info["soft_total"], "dissolved": plan["dissolved"]})
    best = min(cand, key=_rank_key)
    seed, plan, info = best["seed"], best["plan"], best["plan"]["info"]
    teams = plan["teams"]
    sums = [sum(ep[m] for m in t) for t in teams]
    mean = sum(sums) / len(sums)
    order = list(range(len(teams)))
    random.Random(seed).shuffle(order)          # Farb-Zuordnung zufaellig, aber mit dem Seed reproduzierbar
    out_teams = []
    for k, i in enumerate(order):
        name, color = team_label(k)
        members = sorted(teams[i], key=lambda m: -ep[m])
        out_teams.append({
            "name": name, "color": color,
            "members": [{"name": m, "ep": round(ep[m], 2), "mu": round(rating[m][0], 1),
                         "sigma": round(rating[m][1], 1), "unrated": m in unrated,
                         "placement_stages": placed.get(m)} for m in members],
            "sum": round(sums[i], 2), "dev": round((sums[i] - mean) / mean, 4),
        })
    out_teams.sort(key=lambda t: -t["sum"])
    return {
        "seed": seed, "players": n, "unrated": unrated, "placed": placed, "placement_error": placement_error,
        "team_size_pref": pref,
        "teams": out_teams,
        "sizes": sorted(len(t["members"]) for t in out_teams),
        "emergency_teams": info["emergency_teams"],   # Teams mit Wunschgroesse +-2
        "mean_sum": round(mean, 2),
        "max_dev": round(info["max_dev"], 4),
        "within_tolerance": info["max_dev"] <= 0.10,
        "soft_total": info["soft_total"], "soft_ok": info["soft_ok"],
        "firm_groups": [list(g) for g in plan["analysis"]["firm_groups"]],
        "kept_groups": [list(g) for g in plan["kept_groups"]],
        "dissolved": [list(g) for g in plan["dissolved"]],
        "void_wishes": plan["analysis"]["void_wishes"],
        "runs": runs,
        "runs_summary": [{"seed": c["seed"], "max_dev": round(c["max_dev"], 4), "soft_ok": c["soft_ok"],
                          "dissolved": len(c["dissolved"])} for c in cand],
    }, None


def register_routes(app, h):
    sb_get, sb_post, sb_delete = h["sb_get"], h["sb_post"], h["sb_delete"]
    auth, err_detail = h["auth"], h["err_detail"]

    def _cid(body):
        cid = body.get("championship_id")
        if not isinstance(cid, str) or not _ID_RE.match(cid):
            return None
        return cid

    @app.route("/admin/team-draw/preview", methods=["POST"])
    @auth
    def admin_team_draw_preview():
        try:
            body = request.json or {}
            cid = _cid(body)
            if not cid:
                return jsonify({"error": "invalid championship_id"}), 400
            seed = body.get("seed")
            seed = int(seed) if isinstance(seed, (int, float, str)) and str(seed).lstrip("-").isdigit() \
                else random.SystemRandom().randrange(1, 10**9)
            res, err = compute_plan(sb_get, cid, seed, runs=body.get("runs") or 1, pref=body.get("team_size_pref"))
            if err:
                return jsonify({"error": err[0]}), err[1]
            return jsonify(res)
        except Exception as e:
            return jsonify({"error": err_detail(e)}), 500

    @app.route("/admin/team-draw/save", methods=["POST"])
    @auth
    def admin_team_draw_save():
        """Speichert genau die in der Vorschau gezeigten Teams (kein Neuberechnen, damit sich
        zwischenzeitliche ELO-Updates nicht auf das Ergebnis auswirken). Prueft, dass die Teams
        exakt die aktuell Angemeldeten enthalten."""
        try:
            body = request.json or {}
            cid = _cid(body)
            if not cid:
                return jsonify({"error": "invalid championship_id"}), 400
            teams = body.get("teams") or []
            q = lambda v: quote(str(v), safe="")
            signed = {r["driver_name"] for r in sb_get("team_signups", f"championship_id=eq.{q(cid)}&select=driver_name")} - _held_names(sb_get, cid)
            seen = []
            for t in teams:
                seen += [m if isinstance(m, str) else m.get("name") for m in t.get("members", [])]
            if len(seen) != len(set(seen)) or set(seen) != signed:
                return jsonify({"error": "Anmeldungen haben sich seit der Vorschau geaendert — bitte neu auslosen",
                                "code": "stale"}), 409
            sb_delete("teams", f"championship_id=eq.{q(cid)}")
            created = []
            for t in teams:
                row = sb_post("teams", {"championship_id": cid, "name": str(t.get("name", "")).strip(),
                                        "color": t.get("color", "")})
                tid = row[0]["id"] if isinstance(row, list) else row["id"]
                members = [m if isinstance(m, str) else m.get("name") for m in t.get("members", [])]
                if members:
                    sb_post("team_members", [{"team_id": tid, "driver_name": m} for m in members])
                created.append({"id": tid, "name": t.get("name"), "members": members})
            try:  # Protokoll (Seed + komplettes Ergebnis); Fehler hier darf das Speichern nicht kippen
                sb_post("team_draw_runs", {"championship_id": cid, "seed": int(body.get("seed") or 0),
                                           "result_json": body.get("preview") or {"teams": teams}})
            except Exception as e:
                print(f"[team_draw] Protokoll nicht gespeichert: {e}")
            return jsonify({"ok": True, "teams": created})
        except Exception as e:
            return jsonify({"error": err_detail(e)}), 500

    # Placement-Event: Stage-Aufloesung (placement_resolve.py, liegt daneben). Hier mit eingehaengt,
    # damit admin_api.py unveraendert bleibt. Fehlt die Datei, laeuft der Rest trotzdem.
    try:
        import placement_resolve
    except ImportError:
        print("[team_draw] placement_resolve.py nicht gefunden - /admin/placement/resolve nicht aktiv")
    else:
        placement_resolve.register_routes(app, h)

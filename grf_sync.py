"""
GRF Sync Script v3
════════════════════════════════════════════════════════════════════════════════
Correct data model:

  Championship
    └── Events
          └── Stages  (each with own leaderboardID)
                └── Stage Results  (individual stage times per driver)
          └── Event Results  (calculated: sum of all stage times per driver)

Key fixes vs v2:
  - Every stage is loaded individually via its own leaderboardID
  - Times stored in milliseconds (integer, no float rounding issues)
  - Event result = sum of all stage times (not last stage only)
  - DNF (Stand 15.11.2026): Zeit auf der LETZTEN Stage = exakte Maximalzeit der Strecke (nach Laenge)
    oder dort gar kein Eintrag; fehlende Zeit auf einer MITTLEREN Stage = Maximalzeit der Strecke addiert
  - status==0 is NOT used to skip events (unreliable in RaceNet for past champs)
  - Completed events skipped only if stage_results already exist in Supabase

Points:
  base_points  = POINTS_TABLE[event_position]   (DNF = 2)
  cr_points    = base_points × CR               (from car_ratings, default 1.0)
  bonus_points = 0 at sync time                 (added via Admin)
  total_points = cr_points

Loyalty bonus checked by website at championship level — not here.

Usage:
  python grf_sync.py                    — smart sync (current championship only)
  python grf_sync.py --full             — load ALL championships (current + historical)
                                           per club; still smart-skips stage data for
                                           events that already have stage_results
                                           (event/championship dates are always backfilled)
  python grf_sync.py --full --force-stages
                                         — same as --full, but ALSO re-fetches stage
                                           data for events that already have it
                                           (slow — use only if stage data is suspect)
  python grf_sync.py --standings-only   — NUR championship_standings für JEDE
                                           Championship jedes Clubs nachladen (RaceNets
                                           fertigen Punktestand über den
                                           /championship/points/-Endpoint). Kein Event-/
                                           Stage-/Result-Sync, deutlich leichtgewichtiger
                                           als --full. Gedacht für den Fall, dass
                                           historische Championships nie ihre Standings
                                           bekommen haben (z.B. weil
                                           sync_championship_standings() erst nachträglich
                                           eingebaut wurde, s. Session 10).
  python grf_sync.py --remerge          — Multiclass: ALLE verknüpften Events neu zusammenführen
                                           (sonst nur laufende / noch nie gemergte)
  python grf_sync.py --test             — test connections, no writes
════════════════════════════════════════════════════════════════════════════════
"""

import sys
import os
import time
import requests
from datetime import datetime, timezone
from urllib.parse import quote
from concurrent.futures import ThreadPoolExecutor, as_completed
import time_mode as TM
from scoring_modes import (SCORING_MODES, STANDARD as STANDARD_MODE, valid_mode,
                           stage_points as _mode_stage_points, hyp_stage_points as _mode_hyp_stage_points)

# ─────────────────────────────────────────────────────────────────────────────
#  CONFIG
# ─────────────────────────────────────────────────────────────────────────────

SUPABASE_URL = os.environ.get("SUPABASE_URL", "https://ixuhhzdijvtlfdjtrnyi.supabase.co")
SUPABASE_KEY = os.environ.get("SUPABASE_SERVICE_KEY", "")   # service_role key — bypasses RLS, correct for a trusted server-side script. Was hardcoded to the public anon key before — fixed this session.

GRF_CLUBS = ["23799", "23834"]

POINTS_TABLE = [
    50, 44, 40, 38, 36, 34, 32, 30, 28, 26,
    25, 24, 23, 22, 21, 20, 19, 18, 17, 16,
    15, 14, 13, 12, 11, 10,  9,  8,  7,  6
]
DNF_POINTS = 2

# DNF = exakt die Maximalzeit der Strecke (nach Streckenlaenge, s. stage_max_ms)
# (alte "runde Minute ab 4:00"-Regel entfernt, s. is_dnf_ms / stage_max_ms)


# ─────────────────────────────────────────────────────────────────────────────
#  LOGGING
# ─────────────────────────────────────────────────────────────────────────────

def log(msg: str):
    print(f"[{datetime.now().strftime('%H:%M:%S')}] {msg}")


# ─────────────────────────────────────────────────────────────────────────────
#  TIME HELPERS
# ─────────────────────────────────────────────────────────────────────────────

def time_str_to_ms(t: str) -> int | None:
    """
    Convert RaceNet time string to milliseconds.
    Handles: "1:23:45.678"  "12:34.567"  "45.678"  "+0:47.210"
    Returns None if unparseable.
    """
    if not t:
        return None
    try:
        t = t.strip().lstrip("+")
        # Split milliseconds
        if "." in t:
            main, ms_str = t.rsplit(".", 1)
            ms = int(ms_str.ljust(3, "0")[:3])
        else:
            main, ms = t, 0

        parts = main.split(":")
        if len(parts) == 3:
            h, m, s = int(parts[0]), int(parts[1]), int(parts[2])
        elif len(parts) == 2:
            h, m, s = 0, int(parts[0]), int(parts[1])
        else:
            h, m, s = 0, 0, int(parts[0])

        return h * 3_600_000 + m * 60_000 + s * 1_000 + ms
    except Exception:
        return None


def ms_to_display(ms: int | None) -> str:
    """Convert milliseconds to H:MM:SS.mmm display string."""
    if ms is None:
        return "—"
    h  = ms // 3_600_000;  ms %= 3_600_000
    m  = ms // 60_000;     ms %= 60_000
    s  = ms // 1_000;      ms %= 1_000
    if h:
        return f"{h}:{m:02d}:{s:02d}.{ms:03d}"
    return f"{m}:{s:02d}.{ms:03d}"


# Maximalzeit (= DNF-Zeit) einer Stage. RaceNet vergibt sie fest pro STRECKE, und sie haengt nur an der
# Streckenlaenge. Geprueft an 263 Strecken aus der DB (15.11.2026): keine einzige Ausnahme, die Grenzen
# liegen in Datenluecken (8 Min: 3.4-6.9 km | 16: 7.2-14.8 | 25: 15.1-24.6 | 35: 25.6-34.8).
# Obergrenze (km, inklusive) -> Minuten. Strecke ueber 25 km = 35 Min.
STAGE_MAX_TIERS_KM = ((7.0, 8), (15.0, 16), (25.0, 25))
STAGE_MAX_TOP_MIN  = 35
ALL_STAGE_MAX_MS = frozenset(m * 60_000 for _, m in STAGE_MAX_TIERS_KM) | {STAGE_MAX_TOP_MIN * 60_000}


def stage_max_ms(distance_km) -> int | None:
    """Maximalzeit (ms) einer Stage aus ihrer Streckenlaenge in km. None, wenn die Laenge fehlt
    (dann wird NICHT geraten — der Aufrufer ueberspringt die Strafzeit und warnt im Log)."""
    try:
        d = float(distance_km)
    except (TypeError, ValueError):
        return None
    if d <= 0:
        return None
    for limit, minutes in STAGE_MAX_TIERS_KM:
        if d <= limit:
            return minutes * 60_000
    return STAGE_MAX_TOP_MIN * 60_000


def _stage_route_fields(stage: dict) -> dict:
    """Strecken-Infos aus stage.stageSettings (RaceNet): route_id, route_name, distance_km.
    Leer, wenn RaceNet sie nicht liefert (dann bleiben vorhandene DB-Werte unangetastet)."""
    ss = (stage or {}).get("stageSettings") or {}
    out = {}
    if ss.get("routeID") is not None:
        out["route_id"] = int(ss["routeID"])
    if ss.get("route"):
        out["route_name"] = str(ss["route"])
    if ss.get("distance") is not None:
        out["distance_km"] = ss["distance"]
    return out


def is_dnf_ms(ms: int | None, max_ms: int | None = None) -> bool:
    """
    DNF = die Zeit ist EXAKT die Maximalzeit der Strecke (RaceNet traegt sie bei Ausfall ein).
    max_ms: Maximalzeit der Stage (stage_max_ms, aus der Streckenlaenge).
    Ohne max_ms (Laenge unbekannt) zaehlt nur eine der vier moeglichen Maximalzeiten
    (8/16/25/35 Min, exakt). Die alte Regel "jede runde Minute ab 4:00" ist ENTFERNT
    (15.11.2026): eine echte Zeit wie 4:00.000 ist kein DNF.
    """
    if ms is None:
        return False
    if max_ms is not None:
        return ms == max_ms
    return ms in ALL_STAGE_MAX_MS


def pg_in_list(values: list[str]) -> str:
    """
    Baut die Werteliste für einen PostgREST `in.(...)`-Filter aus Freitext-
    Werten (z.B. Fahrernamen, die roh/ungefiltert von RaceNet kommen und
    Kommas oder Anführungszeichen enthalten könnten). Jeder Wert wird in
    doppelte Anführungszeichen gesetzt, enthaltene " werden auf "" verdoppelt
    (PostgREST-CSV-Quoting-Regel) — sonst würde z.B. ein Name mit Komma den
    Filter in mehrere falsche Werte zerreißen.
    """
    return ",".join('"' + v.replace('"', '""') + '"' for v in values)


def get_base_points(position: int, is_dnf: bool) -> int:
    if is_dnf or position <= 0:
        return DNF_POINTS
    if position <= len(POINTS_TABLE):
        return POINTS_TABLE[position - 1]
    return POINTS_TABLE[-1]


# ─────────────────────────────────────────────────────────────────────────────
#  CUSTOM SCORING — pro-Championship-Overrides für Clubs mit eigenem
#  Punktesystem (abweichend vom GRF-Standard oben). Bewusst nach
#  championship_id geschlüsselt, nicht nach club_id — gilt NUR für die
#  explizit eingetragene Championship, nicht automatisch auch für eine
#  spätere Saison desselben Clubs (die müsste bei Bedarf separat
#  eingetragen werden). Kein Admin-UI dafür (Owner-Entscheidung,
#  Session 10) — wird direkt hier im Code gepflegt.
#
#  Frontend hat dieselben Zahlen zur Anzeige (index.html, CLUB_SCORING_INFO)
#  — beide Stellen müssen bei Änderungen synchron gehalten werden.
# ─────────────────────────────────────────────────────────────────────────────

# Eigene Punktesysteme: die Modi selbst stehen in scoring_modes.py (SCORING_MODES). Welcher Modus
# für eine Championship gilt, entscheidet _register_custom_scoring() (Reihenfolge s. scoring_modes.py):
# championships.scoring_mode → Club-Standard (nur für Championships ohne Ergebnisse, wird dann fest
# eingetragen) → alte Regel unten. Admin: Championship Setup → "Punktesystem".
#
# Alte Regel (vor scoring_mode): gilt für die angegebene Championship UND jede spätere
# (start_date >= deren start_date) dieses Clubs, wenn scoring_mode leer ist.
CUSTOM_SCORING_CLUBS = {
    # Club 14317, ab Championship "2pBfWYxRdRTDb1tCP" (Session 10 Test, ab 28.10.2026 dauerhaft)
    "14317": {
        "since_championship_id": "2pBfWYxRdRTDb1tCP",
        "mode":                  "rally2_event",
    },
}

# championship_id -> Scoring-Konfiguration (Eintrag aus SCORING_MODES); wird pro Lauf in
# sync_championship() über _register_custom_scoring() befüllt (alle get_*_for()-Funktionen lesen hier).
CUSTOM_SCORING: dict = {}
_SCORING_SINCE_START: dict = {}
_CLUB_SCORING_DEFAULTS: dict | None = None
SCORING_DEFAULT_PREFIX = "scoring_default:"


def _club_scoring_defaults(db) -> dict:
    """club_id -> Modus aus system_config ("scoring_default:<club_id>"), einmal pro Lauf geladen."""
    global _CLUB_SCORING_DEFAULTS
    if _CLUB_SCORING_DEFAULTS is None:
        try:
            rows = db.select("system_config", f"key=like.{SCORING_DEFAULT_PREFIX}*&select=key,value")
            _CLUB_SCORING_DEFAULTS = {r["key"][len(SCORING_DEFAULT_PREFIX):]: r["value"]
                                      for r in rows if valid_mode(r.get("value"))}
        except Exception as ex:
            log(f"    ⚠ Club-Standard-Punktesysteme nicht ladbar ({ex})")
            _CLUB_SCORING_DEFAULTS = {}
    return _CLUB_SCORING_DEFAULTS


def _legacy_scoring_mode(db, club_id, champ_id, start_date):
    cfg = CUSTOM_SCORING_CLUBS.get(str(club_id))
    if not cfg or not champ_id:
        return None
    since_id = cfg["since_championship_id"]
    if champ_id == since_id:
        return cfg["mode"]
    if since_id not in _SCORING_SINCE_START:
        try:
            rows = db.select("championships", f"select=start_date&id=eq.{since_id}&limit=1")
            _SCORING_SINCE_START[since_id] = (rows[0].get("start_date") if rows else None)
        except Exception:
            _SCORING_SINCE_START[since_id] = None
    first = _SCORING_SINCE_START[since_id]
    return cfg["mode"] if (first and start_date and str(start_date)[:10] >= str(first)[:10]) else None


def resolve_scoring_mode(db, club_id, champ_id, start_date, test: bool = False):
    """Modus-Schlüssel dieser Championship (oder None = GRF-Standard), s. scoring_modes.py."""
    mode = None
    try:
        rows = db.select("championships", f"select=scoring_mode&id=eq.{champ_id}&limit=1")
        mode = rows[0].get("scoring_mode") if rows else None
    except Exception:
        mode = None   # Spalte fehlt (SQL noch nicht ausgeführt) → alte Regel
    if mode is None:
        default = _club_scoring_defaults(db).get(str(club_id))
        if default and not db.exists("event_results", f"championship_id=eq.{champ_id}&select=id"):
            mode = default
            if not test:
                try:
                    db.patch("championships", f"id=eq.{champ_id}", {"scoring_mode": default})
                    log(f"    🎯 Club-Standard-Punktesystem '{default}' für diese Championship festgelegt")
                except Exception as ex:
                    log(f"    ⚠ scoring_mode nicht speicherbar ({ex})")
    if mode is None:
        mode = _legacy_scoring_mode(db, club_id, champ_id, start_date)
    return None if (mode is None or mode == STANDARD_MODE) else (mode if mode in SCORING_MODES else None)


def _register_custom_scoring(db, club_id, champ_id, start_date, test: bool = False) -> bool:
    """Trägt champ_id in CUSTOM_SCORING ein, falls für sie ein eigenes Punktesystem gilt."""
    if not champ_id:
        return False
    CUSTOM_SCORING.pop(champ_id, None)
    mode = resolve_scoring_mode(db, club_id, champ_id, start_date, test=test)
    if mode:
        CUSTOM_SCORING[champ_id] = {**SCORING_MODES[mode], "key": mode}
    return bool(mode)


def is_per_stage_scoring(championship_id: str) -> bool:
    cfg = CUSTOM_SCORING.get(championship_id)
    return bool(cfg and cfg.get("per_stage"))


def is_time_scoring(championship_id: str) -> bool:
    """Gesamtzeit-Wertung (Paris-Dakar, scoring_modes 'total_time'): kein Punktestand von RaceNet."""
    cfg = CUSTOM_SCORING.get(championship_id)
    return bool(cfg and cfg.get("time_based"))


_HAS_PENALTY_COL: dict = {}


def _has_penalty_col(db) -> bool:
    """True, wenn stage_results.time_penalty_ms existiert (total_time.sql ausgefuehrt). Einmal pro Lauf geprueft,
    damit ein noch nicht ausgefuehrtes SQL den normalen Sync nie bricht."""
    if "v" not in _HAS_PENALTY_COL:
        try:
            db.select("stage_results", "select=time_penalty_ms&limit=1")
            _HAS_PENALTY_COL["v"] = True
        except Exception:
            _HAS_PENALTY_COL["v"] = False
    return _HAS_PENALTY_COL["v"]


_HAS_ASSIST_COL: dict = {}


def _has_assist_col(db) -> bool:
    """True, wenn stage_results.assist_mask existiert (assists.sql ausgefuehrt). Wie _has_penalty_col: ein noch
    nicht ausgefuehrtes SQL bricht den normalen Sync nie."""
    if "v" not in _HAS_ASSIST_COL:
        try:
            db.select("stage_results", "select=assist_mask&limit=1")
            _HAS_ASSIST_COL["v"] = True
        except Exception:
            _HAS_ASSIST_COL["v"] = False
    return _HAS_ASSIST_COL["v"]


_HAS_EV_PEN_COL: dict = {}


def _has_ev_penalty_col(db) -> bool:
    """True, wenn event_results.penalty_ms existiert (time_penalties.sql ausgefuehrt): Anzeige-Summe der Strafen."""
    if "v" not in _HAS_EV_PEN_COL:
        try:
            db.select("event_results", "select=penalty_ms&limit=1")
            _HAS_EV_PEN_COL["v"] = True
        except Exception:
            _HAS_EV_PEN_COL["v"] = False
    return _HAS_EV_PEN_COL["v"]


def _load_manual_penalties(db, ev_id, no_by_sid: dict) -> list:
    """Manuelle Strafen (Admin) eines Events fuer time_mode.compute_event_runs. Fehlt die Tabelle (SQL noch nicht
    ausgefuehrt), gibt es einfach keine Strafen — die Gesamtzeit-Berechnung bricht deshalb nie ab."""
    try:
        rows = db.select_all("time_penalties", f"event_id=eq.{ev_id}&select=driver_name,stage_id,seconds,is_max")
    except Exception:
        return []
    out = []
    for r in rows:
        if not r.get("driver_name"):
            continue
        sid = r.get("stage_id")
        no = no_by_sid.get(sid) if sid else None
        if sid and no is None:
            continue                       # Stage gehoert nicht (mehr) zu diesem Event
        out.append({"driver_name": r["driver_name"], "stage_no": no, "seconds": r.get("seconds") or 0,
                    "is_max": bool(r.get("is_max"))})
    return out


# Strafe fuer Automatik/TC (time_mode.assist_penalty_ms): gilt ab dieser Runde (Paris-Dakar: Leg 1 nur Warnung,
# ab Leg 2 automatisch fuer alle). Nur Gesamtzeit-Championships.
ASSIST_PENALTY_FROM_ROUND = 2


def get_base_points_for(position: int, is_dnf: bool, championship_id: str) -> int:
    """Wie get_base_points(), respektiert aber einen CUSTOM_SCORING-Override
    für die übergebene championship_id, falls vorhanden."""
    cfg = CUSTOM_SCORING.get(championship_id)
    if not cfg:
        return get_base_points(position, is_dnf)
    if is_dnf or position <= 0:
        return cfg["dnf_points"]
    table = cfg["position_points"]
    if position <= len(table):
        return table[position - 1]
    return table[-1]


def get_stage_bonus_points_for(championship_id: str) -> int:
    """Punkte pro Stage-Sieg für die übergebene championship_id — 0 für alle
    Clubs ohne CUSTOM_SCORING-Eintrag (GRF-Standard kennt keinen Stage-Bonus)."""
    cfg = CUSTOM_SCORING.get(championship_id)
    return cfg["stage_bonus_points"] if cfg else 0


def parse_date(s: str | None) -> str | None:
    if not s:
        return None
    try:
        return datetime.fromisoformat(s.replace("Z", "+00:00")).date().isoformat()
    except Exception:
        return None


def extract_dates(obj: dict) -> tuple[str | None, str | None]:
    """Extract start/end dates from any RaceNet object (event, championship, etc.)
    RaceNet stores dates in two ways:
      - Nested in eventSettings/settings/championshipSettings as startDate/endDate
      - Directly on the object as absoluteOpenDate/absoluteCloseDate (events)
    We check both, preferring the direct fields as they are more reliable.
    """
    # Direct fields on the object (events use these)
    direct_start = parse_date(obj.get("absoluteOpenDate"))
    direct_end   = parse_date(obj.get("absoluteCloseDate"))
    if direct_start or direct_end:
        return direct_start, direct_end

    # Nested in settings sub-object (championships may use these)
    s = (obj.get("eventSettings")
         or obj.get("settings")
         or obj.get("championshipSettings")
         or {})
    return (
        parse_date(s.get("startDate") or s.get("start_date")),
        parse_date(s.get("endDate")   or s.get("end_date")),
    )


def derive_champ_dates(champ: dict) -> tuple[str | None, str | None]:
    """Start/Ende einer Championship.
    Mit Events: fruehestes Open- und spaetestes Close-Datum ALLER Events (die Reihenfolge der
    Event-Liste spielt keine Rolle). Ein eigenes Datum der Championship in RaceNet kann vom
    echten Ende abweichen und gilt deshalb nur, wenn die Events keine Daten liefern."""
    events = champ.get("events", []) or champ.get("legs", []) or []
    starts, ends = [], []
    for ev in events:
        s_, e_ = extract_dates(ev)
        if s_:
            starts.append(s_)
        if e_:
            ends.append(e_)
    own_start, own_end = extract_dates(champ)
    return (min(starts) if starts else own_start,
            max(ends) if ends else own_end)


# ─────────────────────────────────────────────────────────────────────────────
#  SUPABASE CLIENT
# ─────────────────────────────────────────────────────────────────────────────

class SupabaseClient:
    def __init__(self, url: str, key: str):
        self.url     = url.rstrip("/")
        self.headers = {
            "apikey":        key,
            "Authorization": f"Bearer {key}",
            "Content-Type":  "application/json",
        }
        # Egress-Diagnose (Owner-Meldung, ~140MB/Tag trotz vorheriger Fixes):
        # zeichnet jeden Lesezugriff auf (Tabelle, Bytes, Zeilen), damit
        # main() am Ende eine echte Aufschlüsselung ausgeben kann — Messwerte
        # statt Schätzung.
        self.read_log: list = []

    def select(self, table: str, filters: str = "") -> list:
        url = f"{self.url}/rest/v1/{table}"
        if filters:
            url += f"?{filters}"
        r = requests.get(url, headers=self.headers, timeout=15)
        r.raise_for_status()
        data = r.json()
        self.read_log.append((table, len(r.content), len(data) if isinstance(data, list) else 1))
        return data

    def count(self, table: str, filters: str = "") -> int:
        """
        Nur die ANZAHL passender Zeilen, ohne die Zeilen selbst zu laden —
        HEAD-Request mit "Prefer: count=exact", die Zahl steht im
        Content-Range-Response-Header ("0-0/42"), der Body bleibt leer.
        Praktisch egress-frei im Vergleich zu select_all() für denselben
        Filter, wenn nur die Anzahl gebraucht wird.
        """
        url = f"{self.url}/rest/v1/{table}"
        if filters:
            url += f"?{filters}"
        h = {**self.headers, "Prefer": "count=exact"}
        r = requests.head(url, headers=h, timeout=15)
        r.raise_for_status()
        content_range = r.headers.get("content-range", "")  # z.B. "0-0/42" oder "*/42"
        try:
            return int(content_range.split("/")[-1])
        except (ValueError, IndexError):
            return 0

    def select_all(self, table: str, filters: str = "", page_size: int = 1000) -> list:
        """
        Wie select(), aber holt ALLE Zeilen via limit/offset-Pagination.
        Notwendig weil Supabase/PostgREST unpaginierte Reads still auf 1000
        Zeilen kappt — kein Fehler, keine Warnung, einfach weniger Daten.
        (Bug-Klasse aus dem Briefing, Known Issue #5 — dies ist einer der
        bestätigten Fälle: event_results ist mit 25k+ Zeilen weit über dem Cap.)

        Erzwingt eine stabile Sortierung (order=id.asc), falls der Aufrufer
        keine eigene angibt — ohne deterministische Order sind aufeinander-
        folgende limit/offset-Seiten nicht garantiert überlappungsfrei.
        """
        if "order=" not in filters:
            sep = "&" if filters else ""
            filters = f"{filters}{sep}order=id.asc"

        all_rows: list = []
        offset = 0
        while True:
            sep = "&" if filters else ""
            page_filters = f"{filters}{sep}limit={page_size}&offset={offset}"
            page = self.select(table, page_filters)
            if not page:
                break
            all_rows.extend(page)
            if len(page) < page_size:
                break
            offset += page_size
        return all_rows

    def upsert(self, table: str, data: dict | list, on_conflict: str = "id") -> None:
        # Egress-Fix (Session 10): return=minimal statt return=representation —
        # kein Aufrufer dieser Methode hat je den Rückgabewert genutzt (geprüft,
        # alle 8 Aufrufstellen), Supabase hat also bei jedem einzelnen Schreib-
        # vorgang unnötig die komplette geschriebene Zeile zurückgeschickt.
        if isinstance(data, dict):
            data = [data]
        h = {**self.headers,
             "Prefer": "resolution=merge-duplicates,return=minimal"}
        r = requests.post(
            f"{self.url}/rest/v1/{table}?on_conflict={on_conflict}",
            headers=h, json=data, timeout=15,
        )
        r.raise_for_status()

    def insert_ignore(self, table: str, data: list, on_conflict: str = "id") -> None:
        """Insert, silently skip duplicates."""
        if not data:
            return
        h = {**self.headers,
             "Prefer": "resolution=ignore-duplicates,return=minimal"}
        requests.post(
            f"{self.url}/rest/v1/{table}?on_conflict={on_conflict}",
            headers=h, json=data, timeout=15,
        )

    def upsert_all(self, table: str, rows: list, on_conflict: str, chunk_size: int = 500) -> None:
        """
        Bulk-Upsert in Chunks statt N sequenzieller PATCH-Calls — ein POST pro
        Chunk (Prefer: resolution=merge-duplicates → nur mitgeschickte Spalten
        werden überschrieben, alle anderen bleiben unangetastet).

        Gleiches Muster/gleicher Grund wie admin_api.py's sb_upsert_all():
        seit dem Pagination-Fix (select_all) werden korrekt ALLE Fahrer aus
        event_results für starts/wins verarbeitet statt nur den ersten ~1000 —
        das macht die alte, sequenzielle requests.patch()-Schleife (ein Call
        pro Fahrer) zum dominanten Kostenfaktor in Step 6. Chunked Bulk-Upsert
        macht daraus wenige Calls statt hunderte/tausende.
        """
        if not rows:
            return
        h = {**self.headers, "Prefer": "resolution=merge-duplicates,return=minimal"}
        for i in range(0, len(rows), chunk_size):
            chunk = rows[i:i + chunk_size]
            r = requests.post(
                f"{self.url}/rest/v1/{table}?on_conflict={on_conflict}",
                headers=h, json=chunk, timeout=30,
            )
            if not r.ok:
                print(f"[upsert_all ERROR] {table} chunk {i}-{i+len(chunk)} → "
                      f"HTTP {r.status_code}: {r.text}")
            r.raise_for_status()

    def delete(self, table: str, filters: str) -> None:
        r = requests.delete(
            f"{self.url}/rest/v1/{table}?{filters}",
            headers=self.headers, timeout=15,
        )
        r.raise_for_status()

    def patch(self, table: str, filters: str, data: dict) -> None:
        r = requests.patch(
            f"{self.url}/rest/v1/{table}?{filters}",
            headers={**self.headers, "Prefer": "return=minimal"}, json=data, timeout=15,
        )
        r.raise_for_status()

    def exists(self, table: str, filters: str) -> bool:
        rows = self.select(table, filters + "&limit=1")
        return len(rows) > 0

    def get_car_ratings(self, championship_id: str) -> dict:
        """Returns {vehicle_name: cr_value}. Empty dict if none set yet."""
        try:
            rows = self.select("car_ratings",
                               f"championship_id=eq.{championship_id}")
            return {r["vehicle"]: float(r["cr_value"])
                    for r in rows if r.get("vehicle")}
        except Exception:
            return {}


# ─────────────────────────────────────────────────────────────────────────────
#  LOAD SINGLE STAGE LEADERBOARD
# ─────────────────────────────────────────────────────────────────────────────

def load_stage_leaderboard(client, club_id: str, lb_id: str) -> list[dict]:
    """
    Load all entries for one stage leaderboard from RaceNet.
    Returns list of raw entry dicts.
    """
    try:
        entries = client.get_event_leaderboard(club_id, lb_id, max_results=500)
        return entries or []
    except Exception as ex:
        log(f"        ⚠ Leaderboard {lb_id} failed: {ex}")
        return []


def load_stage_leaderboards_adaptive(
    client, club_id: str, stage_specs: list[tuple],
    start_concurrency: int = 3, min_concurrency: int = 1,
) -> dict:
    """
    Lädt mehrere Stage-Leaderboards eines Events parallel — mit schrumpfender
    (nie wieder wachsender) Parallelität innerhalb dieses Laufs. "Variante A":
    einfacher, sicherer Startpunkt, kein Hochregeln — jeder neue Sync-Lauf
    startet wieder frisch bei start_concurrency.

    RaceNet hat keine dokumentierte/bekannte Rate-Limit-Angabe (inoffizielle,
    interne API — nachrecherchiert, nichts gefunden), deshalb reagieren statt
    raten: die Parallelität wird nach jedem Batch verkleinert, wenn eines von
    zwei Signalen auftritt:
      - RaceNet hat während des Batches mit 429/5xx geantwortet
        (client.throttle_events ist gestiegen, siehe racenet_client.py._get())
        → Parallelität halbieren.
      - Die durchschnittliche Antwortzeit des Batches ist > 2x so hoch wie die
        des allerersten Batches dieses Events (RaceNet wird spürbar langsamer,
        auch OHNE Fehlercode — deckt z.B. tageszeit-/wochentagsbedingt hohe
        Gesamtlast auf RaceNet ab, nicht nur unsere eigene Anfragerate)
        → Parallelität um 1 verringern.
    Sinkt nie unter min_concurrency, steigt nie über start_concurrency zurück.

    stage_specs: Liste von (i, stage_dict, lb_id) in der Original-Reihenfolge.
    Rückgabe: {lb_id: [entries]} — Verarbeitung/Logging der Ergebnisse bleibt
    beim Aufrufer in Original-Reihenfolge, nur der Netzwerk-Teil läuft parallel.
    """
    results: dict = {}
    concurrency = start_concurrency
    baseline_avg = None
    remaining = list(stage_specs)

    def _fetch(spec):
        _, _, lb_id = spec
        t0 = time.time()
        entries = load_stage_leaderboard(client, club_id, lb_id)
        return lb_id, entries, time.time() - t0

    while remaining:
        batch, remaining = remaining[:concurrency], remaining[concurrency:]
        throttle_before = client.throttle_events
        batch_times = []

        with ThreadPoolExecutor(max_workers=concurrency) as pool:
            futures = [pool.submit(_fetch, spec) for spec in batch]
            for fut in as_completed(futures):
                lb_id, entries, elapsed = fut.result()
                results[lb_id] = entries
                batch_times.append(elapsed)

        avg_time = sum(batch_times) / len(batch_times) if batch_times else 0
        if baseline_avg is None:
            baseline_avg = avg_time

        throttled = client.throttle_events > throttle_before
        new_concurrency = concurrency
        if throttled:
            new_concurrency = max(min_concurrency, concurrency // 2)
            if new_concurrency != concurrency:
                log(f"        ⚠ RaceNet-Throttling erkannt (429/5xx) — "
                    f"parallele Anfragen {concurrency} → {new_concurrency}")
        elif baseline_avg > 0 and avg_time > baseline_avg * 2:
            new_concurrency = max(min_concurrency, concurrency - 1)
            if new_concurrency != concurrency:
                log(f"        ⚠ RaceNet-Antworten werden langsamer "
                    f"({avg_time:.1f}s vs {baseline_avg:.1f}s Baseline) — "
                    f"parallele Anfragen {concurrency} → {new_concurrency}")
        concurrency = new_concurrency

    return results


# ─────────────────────────────────────────────────────────────────────────────
#  Teilnahmeberechtigung (Teamed): nur angemeldete Fahrer werden gewertet
# ─────────────────────────────────────────────────────────────────────────────

def _eligible_names(db: SupabaseClient, champ_id: str):
    """Menge (casefold) der Fahrer, die in dieser Championship mitfahren duerfen: Anmeldungen
    (team_signups) + Teammitglieder. Gibt es keine Anmeldeliste (alle Clubs ausser Teamed) oder
    schlaegt die Abfrage fehl, kommt None zurueck = es wird NICHT gefiltert."""
    try:
        names = {r.get("driver_name", "") for r in
                 db.select_all("team_signups", f"championship_id=eq.{champ_id}&select=driver_name")}
        try:   # Anmeldungen "on hold" (>= 2 Flags, nicht freigegeben) sind nicht in der Auslosung -> Privateer
            names -= {r.get("driver_name", "") for r in
                      db.select_all("team_signup_holds", f"championship_id=eq.{champ_id}&admitted=eq.false&select=driver_name")}
        except Exception:
            pass
        for t in db.select_all("teams", f"championship_id=eq.{champ_id}&select=team_members(driver_name)"):
            names |= {m.get("driver_name", "") for m in (t.get("team_members") or [])}
        names = {n.strip().casefold() for n in names if n and n.strip()}
        return names or None
    except Exception as e:
        log(f"    ⚠ Teilnahmeliste nicht lesbar ({e}) — es wird nicht gefiltert")
        return None


def _event_has_ineligible(db: SupabaseClient, ev_id: str, eligible) -> bool:
    """True, wenn die gespeicherten Ergebnisse eines Events nicht zur aktuellen Teilnahmeliste passen
    (Nicht-Angemeldeter mit Punkten, oder als 'not eligible' markierter Fahrer ist inzwischen angemeldet)."""
    try:
        for r in db.select_all("event_results", f"event_id=eq.{ev_id}&select=driver_name,ineligible,hyp_points"):
            known = (r.get("driver_name") or "").strip().casefold() in eligible
            if bool(r.get("ineligible")) == known:
                return True
            if r.get("ineligible") and r.get("hyp_points") is None:   # altes Format (vor der Privateer-Wertung)
                return True
    except Exception:
        return False
    return False


def _privateer_rows(ev_id: str, champ_id: str, stage_lists: list, car_ratings: dict, rule=None) -> list:
    """Privateer-Feld (Teamed): alle Fahrer OHNE Team werden NUR untereinander gerankt (eigenes P1) und bekommen
    Punkte nach derselben Tabelle x CR. Das Team-Feld bleibt davon voellig unberuehrt. Gespeichert wird als
    'ineligible'-Zeile mit position=NULL / total_points=0 (zaehlt so nirgends in Statistiken) und dem Privateer-Platz
    in hyp_position / hyp_points.
    stage_lists: [(max_ms, [{'key': (name, src), 'time_ms', 'driver_id', 'vehicle', 'platform'}, ...]), ...]
    in Stage-Reihenfolge, nur Stages mit Privateer-Eintraegen. rule: Doppelstarter-Regel (worst/best/both) oder None."""
    if not stage_lists:
        return []
    info: dict = {}
    total: dict = {}
    done: dict = {}
    for _mx, rows in stage_lists:
        for r in rows:
            k = r["key"]
            info.setdefault(k, {"driver_id": r.get("driver_id", ""), "vehicle": r.get("vehicle", ""),
                                "platform": str(r.get("platform", ""))})
            total.setdefault(k, 0)
            done.setdefault(k, 0)
            if r.get("time_ms") is not None:
                total[k] += r["time_ms"]
                done[k] += 1
    for mx, rows in stage_lists:       # fehlende Stage-Zeit = Maximalzeit der Strecke (wie im Team-Feld)
        if mx is None:
            continue
        have = {r["key"] for r in rows if r.get("time_ms") is not None}
        for k in info:
            if k not in have:
                total[k] += mx
    last_mx, last_rows = stage_lists[-1]
    is_dnf = {k: True for k in info}
    for r in last_rows:
        if r.get("time_ms") is not None and not is_dnf_ms(r["time_ms"], last_mx):
            is_dnf[r["key"]] = False
    # Doppelstarter (zwei Klassen): Regel anwenden, nicht zaehlende Laeufe fallen im Privateer-Feld weg
    keys = set(info)
    if rule in ("worst", "best"):
        by_name: dict = {}
        for k in info:
            by_name.setdefault(k[0], []).append(k)
        for ks in by_name.values():
            if len(ks) > 1:
                bad = lambda k: (is_dnf[k], 0 if is_dnf[k] else total[k])
                keep = max(ks, key=bad) if rule == "worst" else min(ks, key=bad)
                keys -= {k for k in ks if k != keep}
    finishers = sorted([k for k in keys if not is_dnf[k]], key=lambda k: total[k])
    dnfs = sorted(k for k in keys if is_dnf[k])
    out = []
    def _row(k, pos, dnf):
        i = info[k]
        cr = car_ratings.get(i["vehicle"], 1.0)
        return {
            "event_id": ev_id, "championship_id": champ_id, "driver_name": k[0], "driver_id": i["driver_id"],
            "position": None, "vehicle": i["vehicle"], "platform": i["platform"],
            "total_time_ms": None, "time": "DNF" if dnf else ms_to_display(total[k]),
            "stages_completed": done[k], "is_dnf": False,
            "base_points": 0, "cr_multiplier": cr, "cr_points": 0, "bonus_points": 0, "total_points": 0,
            "is_invalid": True, "ineligible": True,
            "hyp_position": None if dnf else pos,
            "hyp_points": round(get_base_points_for(0 if dnf else pos, dnf, champ_id) * cr, 2),
            "src_championship_id": k[1],
        }
    for pos, k in enumerate(finishers, start=1):
        out.append(_row(k, pos, False))
    for k in dnfs:
        out.append(_row(k, None, True))
    return out


def _write_ineligible_rows(db: SupabaseClient, ev_id: str, championship_id: str, rows: list):
    """Privateer-Zeilen (s. _privateer_rows) schreiben. Eigene Aufrufe, damit ein Fehler (z.B. Spalte `ineligible`
    fehlt) die normalen Ergebnisse nicht beruehrt. rows=[] entfernt veraltete Privateer-Zeilen."""
    try:
        db.delete("event_results", f"event_id=eq.{ev_id}&ineligible=eq.true")
        for b in range(0, len(rows), 50):
            db.upsert("event_results", rows[b:b + 50], on_conflict="id")
    except Exception as e:
        log(f"      ⚠ Privateer-Zeilen nicht geschrieben (SQL ineligible_drivers.sql ausgefuehrt?): {e}")


# ─────────────────────────────────────────────────────────────────────────────
#  SYNC: single event (all stages)
# ─────────────────────────────────────────────────────────────────────────────

def sync_event(db: SupabaseClient, client,
               club_id: str, event: dict,
               championship_id: str, car_ratings: dict,
               round_number: int = 0,
               test: bool = False,
               eligible=None) -> bool:

    ev_settings = event.get("eventSettings") or {}
    ev_id       = event.get("id")
    ev_name     = ev_settings.get("name") or f"Event {ev_id}"
    ev_location = ev_settings.get("location") or ev_settings.get("locationName") or ""
    ev_status   = event.get("status", 0)
    ev_start, ev_end = extract_dates(event)

    log(f"    🗓  {ev_name} | {ev_location} | status={ev_status}")

    stages = event.get("stages", [])
    if not stages:
        log("      ℹ No stages in this event.")
        # Still write event metadata
        if not test:
            db.upsert("events", {
                "id": ev_id, "championship_id": championship_id,
                "club_id": club_id, "name": ev_name, "location": ev_location,
                "round_number": round_number,
                "start_date": ev_start, "end_date": ev_end, "status": ev_status,
            }, on_conflict="id")
        return False

    log(f"      Loading {len(stages)} stage(s)...")

    # ── 1. Write event metadata ───────────────────────────────────────────────
    if not test:
        db.upsert("events", {
            "id": ev_id, "championship_id": championship_id,
            "club_id": club_id, "name": ev_name, "location": ev_location,
            "round_number": round_number,
            "start_date": ev_start, "end_date": ev_end, "status": ev_status,
        }, on_conflict="id")

    # ── 2. Load every stage individually ─────────────────────────────────────
    # stage_data[stage_index] = list of raw entries from RaceNet
    stage_data: list[tuple[dict, list[dict]]] = []

    # Phase A: Stage-Metadaten schreiben (schnell, reine DB-Writes, bleibt
    # sequenziell — keine RaceNet-Calls hier) + Liste der zu holenden
    # Leaderboards für Phase B sammeln.
    stage_specs = []  # (i, stage, lb_id) — nur Stages MIT leaderboardID
    for i, stage in enumerate(stages, start=1):
        lb_id      = stage.get("leaderboardID")
        stage_id   = stage.get("id") or lb_id or f"{ev_id}_s{i}"
        stage_name = stage.get("name") or f"Stage {i}"

        if not lb_id:
            log(f"        ⚠ Stage {i} ({stage_name}): no leaderboardID — skipping")
            stage_data.append((stage, []))
            continue

        if not test:
            db.upsert("stages", {
                "id":              stage_id,
                "event_id":        ev_id,
                "championship_id": championship_id,
                "club_id":         club_id,
                "name":            stage_name,
                "stage_number":    i,
                "leaderboard_id":  lb_id,
                "status":          stage.get("status", 0),
                **_stage_route_fields(stage),
            }, on_conflict="id")

        stage_specs.append((i, stage, lb_id))

    # Phase B: RaceNet-Leaderboards parallel laden (schrumpfende Parallelität,
    # startet bei 3, reagiert auf 429/5xx oder spürbare Verlangsamung — siehe
    # load_stage_leaderboards_adaptive). Ersetzt das alte strikt-sequenzielle
    # Laden + festes time.sleep(0.3) pro Stage; die Drosselung passiert jetzt
    # dynamisch statt über eine blind feste Pause.
    leaderboards = (
        load_stage_leaderboards_adaptive(client, club_id, stage_specs)
        if stage_specs else {}
    )

    # Phase B2: Nicht angemeldete Fahrer (nur Championships mit Anmeldeliste, s. _eligible_names) sind PRIVATEERS.
    # Sie werden vor JEDER Team-Berechnung entfernt: kein Platz im Team-Feld, keine Team-Punkte, niemand rutscht
    # ihretwegen nach hinten. Gerankt werden sie nur untereinander (s. _privateer_rows).
    priv_entries: dict = {}     # lb_id -> [Eintraege]
    if eligible:
        for lb_id in list(leaderboards):
            keep = []
            for e in leaderboards[lb_id]:
                nm = (e.get("displayName") or "")
                if nm and nm.strip().casefold() not in eligible:
                    priv_entries.setdefault(lb_id, []).append(e)
                else:
                    keep.append(e)
            leaderboards[lb_id] = keep
        if priv_entries:
            names = sorted({(e.get("displayName") or "") for v in priv_entries.values() for e in v})
            log(f"      🏁 Privateers (eigene Wertung): {', '.join(names)}")

    def _priv_rows():
        if not priv_entries:
            return []
        lists = []
        for _i, stg, lb in stage_specs:
            ents = priv_entries.get(lb)
            if not ents:
                continue
            ents = sorted(ents, key=lambda e: (time_str_to_ms(e.get("time", "")) is None, time_str_to_ms(e.get("time", "")) or 0))
            lists.append((stage_max_ms(((stg or {}).get("stageSettings") or {}).get("distance")),
                          [{"key": (e.get("displayName", ""), None), "time_ms": time_str_to_ms(e.get("time", "")),
                            "driver_id": e.get("ssid", ""), "vehicle": e.get("vehicle", ""),
                            "platform": e.get("platform", "")} for e in ents]))
        return _privateer_rows(ev_id, championship_id, lists, car_ratings)

    # Phase C: Ergebnisse in Original-Reihenfolge verarbeiten (Logging + DB-
    # Writes) — unabhängig davon, in welcher Reihenfolge die parallelen
    # RaceNet-Calls in Phase B tatsächlich fertig wurden.
    for i, stage, lb_id in stage_specs:
        stage_id   = stage.get("id") or lb_id or f"{ev_id}_s{i}"
        stage_name = stage.get("name") or f"Stage {i}"
        entries    = leaderboards.get(lb_id, [])
        stage_data.append((stage, entries))

        if entries:
            log(f"        Stage {i} ({stage_name}): {len(entries)} entries")
        else:
            log(f"        Stage {i} ({stage_name}): no entries yet")

        # Write stage results (Team-Feld; Privateers mit stage_position 0, damit sie in keiner Stage-Statistik zaehlen)
        priv_here = priv_entries.get(lb_id, [])
        if not test and (entries or priv_here):
            stage_rows = []
            for rank, entry in enumerate(entries, start=1):
                t_str = entry.get("time", "")
                t_ms  = time_str_to_ms(t_str)
                dnf   = is_dnf_ms(t_ms, stage_max_ms((stage.get("stageSettings") or {}).get("distance")))
                stage_rows.append({
                    "stage_id":        stage_id,
                    "event_id":        ev_id,
                    "championship_id": championship_id,
                    "driver_name":     entry.get("displayName", ""),
                    "driver_id":       entry.get("ssid", ""),
                    "vehicle":         entry.get("vehicle", ""),
                    "time_ms":         t_ms,
                    "time_str":        t_str,
                    "stage_position":  rank,
                    "is_dnf":          dnf,
                    "platform":        str(entry.get("platform", "")),
                })
                if _has_penalty_col(db):
                    stage_rows[-1]["time_penalty_ms"] = TM.penalty_to_ms(entry.get("timePenalty"))
                if _has_assist_col(db):
                    stage_rows[-1]["assist_mask"] = TM.assists_to_mask(entry.get("assists"))
            _mx = stage_max_ms((stage.get("stageSettings") or {}).get("distance"))
            for entry in priv_here:
                t_str = entry.get("time", "")
                t_ms  = time_str_to_ms(t_str)
                stage_rows.append({
                    "stage_id": stage_id, "event_id": ev_id, "championship_id": championship_id,
                    "driver_name": entry.get("displayName", ""), "driver_id": entry.get("ssid", ""),
                    "vehicle": entry.get("vehicle", ""), "time_ms": t_ms, "time_str": t_str,
                    "stage_position": 0, "is_dnf": is_dnf_ms(t_ms, _mx),
                    "platform": str(entry.get("platform", "")),
                })
                if _has_assist_col(db):
                    stage_rows[-1]["assist_mask"] = TM.assists_to_mask(entry.get("assists"))

            try:
                db.delete("stage_results", f"stage_id=eq.{stage_id}")
            except Exception:
                pass
            for batch_start in range(0, len(stage_rows), 50):
                db.upsert("stage_results",
                          stage_rows[batch_start:batch_start+50],
                          on_conflict="id")
                time.sleep(0.05)

    # ── 3. Calculate event results from stage data ────────────────────────────
    # Collect all drivers and their info (vehicle, driver_id, platform)
    # Use stage 1 as primary source for vehicle/platform
    driver_info: dict[str, dict] = {}
    for _stage, entries in stage_data:
        for entry in entries:
            name = entry.get("displayName", "")
            if name and name not in driver_info:
                driver_info[name] = {
                    "driver_id": entry.get("ssid", ""),
                    "vehicle":   entry.get("vehicle", ""),
                    "platform":  str(entry.get("platform", "")),
                }

    if not driver_info:
        log("      ℹ No drivers found across all stages.")
        if priv_entries and not test:
            _write_ineligible_rows(db, ev_id, championship_id, _priv_rows())
        return False

    # Sum times per driver; DNF/Finisher decided ONLY by the driver's status
    # on the LAST stage with data — never by what happened on earlier stages.
    #
    # Rules (confirmed with owner):
    #   1. Every stage entry a driver has — real time OR RaceNet's own max/penalty
    #      time — counts fully toward the total.
    #   1b. (15.11.2026) Fehlt der Eintrag auf einer Stage voellig, zaehlt dort die feste
    #      Maximalzeit der Strecke (stage_max_ms, aus der Streckenlaenge) — kein Event-DNF.
    #   2. Finisher vs. DNF is decided EXCLUSIVELY by the LAST stage with data:
    #        - real time there              -> finisher (regardless of earlier stages)
    #        - max/round-number time there  -> DNF (regardless of earlier stages)
    #        - missing entirely there       -> DNF (quit and never came back)
    driver_total_ms:    dict[str, int]  = {n: 0     for n in driver_info}
    driver_is_dnf:      dict[str, bool] = {n: True  for n in driver_info}  # DNF until proven otherwise below
    driver_stages_done: dict[str, int]  = {n: 0     for n in driver_info}

    stages_with_data = [(s, e) for s, e in stage_data if e]

    # 1) Sum every stage entry a driver has, real or max-time alike.
    for _stage, entries in stages_with_data:
        for entry in entries:
            name = entry.get("displayName", "")
            if not name:
                continue
            t_ms = time_str_to_ms(entry.get("time", ""))
            if t_ms is not None:
                driver_total_ms[name]    += t_ms
                driver_stages_done[name] += 1

    # 1b) Fehlt einem Fahrer der Eintrag auf einer Stage, die andere gefahren haben, wird die
    #     Maximalzeit DIESER Strecke (aus ihrer Laenge, s. stage_max_ms) addiert — die Stage wird
    #     nicht uebersprungen. Fehlt die Streckenlaenge: keine Strafzeit, laute Warnung.
    driver_missing_stages: dict[str, int] = {n: 0 for n in driver_info}
    for stage_obj, entries in stages_with_data:
        dist   = ((stage_obj or {}).get("stageSettings") or {}).get("distance")
        max_ms = stage_max_ms(dist)
        have = {e.get("displayName", "") for e in entries
                if time_str_to_ms(e.get("time", "")) is not None}
        if max_ms is None:
            n_missing = sum(1 for n in driver_info if n not in have)
            if n_missing:
                log(f"      ⚠ Stage ohne Streckenlaenge — {n_missing} Fahrer ohne Zeit bekommen KEINE "
                    f"Strafzeit (stage {stage_obj.get('id')})")
            continue
        # Kontrolle: Eine beobachtete DNF-Zeit dieser Stage muss der Regel entsprechen.
        seen_dnf = {time_str_to_ms(e.get("time", "")) for e in entries
                    if is_dnf_ms(time_str_to_ms(e.get("time", "")))}
        if seen_dnf - {max_ms}:
            log(f"      ⚠ Stage {stage_obj.get('id')}: Zeit(en) {sorted(seen_dnf - {max_ms})} sehen wie eine "
                f"andere Maximalzeit aus als die Regel {max_ms} (Laenge {dist} km) — Regel pruefen")
        for name in driver_info:
            if name not in have:
                driver_total_ms[name]       += max_ms
                driver_missing_stages[name] += 1

    # 2) Finisher/DNF decided exclusively by the LAST stage with data.
    #    Anyone not explicitly cleared here (incl. drivers absent from the last
    #    stage entirely) stays DNF from the default above.
    if stages_with_data:
        last_entries = stages_with_data[-1][1]
        last_max = stage_max_ms((((stages_with_data[-1][0]) or {}).get("stageSettings") or {}).get("distance"))
        for entry in last_entries:
            name = entry.get("displayName", "")
            if not name:
                continue
            t_ms = time_str_to_ms(entry.get("time", ""))
            if t_ms is not None and not is_dnf_ms(t_ms, last_max):
                driver_is_dnf[name] = False

    # Split finishers / DNFs and rank
    finishers = sorted(
        [n for n in driver_info if not driver_is_dnf[n]],
        key=lambda n: driver_total_ms[n]
    )
    dnfs = [n for n in driver_info if driver_is_dnf[n]]

    # Stage-Siege pro Fahrer zählen (für CUSTOM_SCORING-Stage-Bonus, s.o.).
    # entries ist bereits nach Zeit sortiert (Index 0 = schnellste Zeit,
    # s. stage_rows-Aufbau weiter oben, das denselben Index direkt als
    # 1-basierten Rang verwendet) — Sieger einer Stage ist also entries[0],
    # sofern die Zeit nicht als DNF zählt. Für Clubs OHNE CUSTOM_SCORING-
    # Eintrag ist stage_bonus_pts weiter unten ohnehin 0, diese Zählung
    # kostet dort also nur ein paar überflüssige Dict-Updates, kein
    # zusätzlicher Netzwerk-/DB-Aufwand.
    stage_wins_by_driver: dict[str, int] = {}
    for _stage, entries in stage_data:
        if not entries:
            continue
        first = entries[0]
        t_ms  = time_str_to_ms(first.get("time", ""))
        if t_ms is not None and not is_dnf_ms(t_ms, stage_max_ms(((_stage or {}).get("stageSettings") or {}).get("distance"))):
            name = first.get("displayName", "")
            if name:
                stage_wins_by_driver[name] = stage_wins_by_driver.get(name, 0) + 1

    stage_bonus_pts = get_stage_bonus_points_for(championship_id)

    # Pro-Stage-Wertung (scoring_modes, per_stage): jede Stage einzeln, letzte Stage = Power
    # Stage. Reihenfolge aus `stages` (nicht stage_data — dort stehen Stages ohne
    # leaderboardID vorne). Punkte ersetzen die Positionspunkte, auch bei Event-DNF.
    per_stage_pts = None
    if is_per_stage_scoring(championship_id):
        ordered = []
        for st in stages:
            ents = leaderboards.get(st.get("leaderboardID"), []) if st.get("leaderboardID") else []
            mx = stage_max_ms((st.get("stageSettings") or {}).get("distance"))
            ordered.append([(e.get("displayName", ""), time_str_to_ms(e.get("time", "")),
                             is_dnf_ms(time_str_to_ms(e.get("time", "")), mx))
                            for e in ents if e.get("displayName")])
        per_stage_pts = _mode_stage_points(CUSTOM_SCORING[championship_id], ordered)

    def _base(name, pos, dnf):
        if per_stage_pts is not None:
            return per_stage_pts.get(name, 0)
        return get_base_points_for(pos, dnf, championship_id)

    event_rows = []

    for pos, name in enumerate(finishers, start=1):
        info  = driver_info[name]
        base  = _base(name, pos, False)
        cr    = car_ratings.get(info["vehicle"], 1.0)
        crpts = round(base * cr, 2)
        bonus = stage_wins_by_driver.get(name, 0) * stage_bonus_pts
        event_rows.append({
            "event_id":         ev_id,
            "championship_id":  championship_id,
            "driver_name":      name,
            "driver_id":        info["driver_id"],
            "position":         pos,
            "vehicle":          info["vehicle"],
            "platform":         info["platform"],
            "total_time_ms":    driver_total_ms[name],
            "time":             ms_to_display(driver_total_ms[name]),
            "stages_completed": driver_stages_done[name],
            "is_dnf":           False,
            "base_points":      base,
            "cr_multiplier":    cr,
            "cr_points":        crpts,
            "bonus_points":     bonus,
            "total_points":     round(crpts + bonus, 2),
        })

    for name in dnfs:
        info  = driver_info[name]
        base  = _base(name, 0, True)
        cr    = car_ratings.get(info["vehicle"], 1.0)
        crpts = round(base * cr, 2)
        # Stage-Bonus bleibt bei DNF erhalten (für Stages VOR dem Ausfall
        # gewonnen) — nur die Positions-Punkte fallen weg. Spec-Entscheidung
        # Session 10, gilt nur für Clubs mit CUSTOM_SCORING (stage_bonus_pts
        # ist sonst 0, hat also für den GRF-Standard keine Auswirkung).
        bonus = stage_wins_by_driver.get(name, 0) * stage_bonus_pts
        event_rows.append({
            "event_id":         ev_id,
            "championship_id":  championship_id,
            "driver_name":      name,
            "driver_id":        info["driver_id"],
            "position":         0,
            "vehicle":          info["vehicle"],
            "platform":         info["platform"],
            "total_time_ms":    None,
            "time":             "DNF",
            "stages_completed": driver_stages_done[name],
            "is_dnf":           True,
            "base_points":      base,
            "cr_multiplier":    cr,
            "cr_points":        crpts,
            "bonus_points":     bonus,
            "total_points":     round(crpts + bonus, 2),
        })

    n_fin = len(finishers)
    n_dnf = len(dnfs)
    log(f"      ✅ {n_fin} finisher(s) | {n_dnf} DNF | CR: {bool(car_ratings)}")
    penalised = [(n, driver_missing_stages[n]) for n in finishers if driver_missing_stages[n]]
    if penalised:
        log("      ⏱  Maximalzeit fuer fehlende Stage-Zeit bei: "
            + ", ".join(f"{n} ({k}x)" for n, k in penalised))

    # Nur im --test-Modus: volle Ergebnisliste loggen (Position, Fahrer, Zeit,
    # Stages) — für gezielte Kontrolle einzelner Events (z.B. reload_single_
    # events.py --test) ohne die Live-Logs bei normalen Cron-Läufen
    # aufzublähen (die haben test=False, dieser Block feuert dort nie).
    if test and event_rows:
        for r in sorted(event_rows, key=lambda x: x["position"]):
            log(f"         P{r['position']:>2}  {r['driver_name']:<20} "
                f"{r['time']:>14}  stages={r['stages_completed']}"
                f"{'  DNF' if r['is_dnf'] else ''}")

    # ── 4. Write event results ────────────────────────────────────────────────
    if not test and event_rows:
        try:
            db.delete("event_results", f"event_id=eq.{ev_id}")
        except Exception:
            pass
        for batch_start in range(0, len(event_rows), 50):
            db.upsert("event_results",
                      event_rows[batch_start:batch_start+50],
                      on_conflict="id")
            time.sleep(0.1)
    if priv_entries and not test:
        _write_ineligible_rows(db, ev_id, championship_id, _priv_rows())

    # ── 5. Ensure drivers exist in drivers table ──────────────────────────────
    # Egress-Fix (Session 10): statt der KOMPLETTEN drivers-Tabelle (2200+
    # Namen) bei jedem Event-Sync nur die Namen abfragen, die in DIESEM Event
    # tatsächlich mitgefahren sind (driver_info, typischerweise 20-40 Fahrer).
    # Kein club_id/championship_id-Filter — bewusst weiterhin fahrer-, nicht
    # event-gescoped (siehe Schritt 6).
    existing_drivers: set = set()
    if not test and driver_info:
        names = list(driver_info.keys())
        name_list = pg_in_list(names)
        existing_drivers = {
            r["name"] for r in db.select_all("drivers", f"name=in.({name_list})&select=name")
        }
        new_drivers = [
            {"name": name, "elo": 1000, "wins": 0, "starts": 0, "country": ""}
            for name in names
            if name and name not in existing_drivers
        ]
        if new_drivers:
            db.insert_ignore("drivers", new_drivers, on_conflict="name")
            log(f"      👤 {len(new_drivers)} new driver(s) added")
            existing_drivers |= {d["name"] for d in new_drivers}

    # ── 6. Update driver stats (starts, wins) ───────────────────────────────
    # Egress-Fix (Owner-Meldung, ~140MB/Tag): DIES war der eigentliche
    # Hauptverursacher, bestätigt durch die Log-Diagnose (968.5 KB von
    # 1087.4 KB grf_sync.py-Egress in einem einzigen Lauf, ~89%). Die
    # frühere "Session 10"-Optimierung (nur die Fahrer DIESES Events statt
    # der ganzen Liga) hat das Problem verkleinert, aber nicht behoben: für
    # jeden Fahrer wird weiterhin seine KOMPLETTE Ergebnis-Historie (alle
    # Events, alle Clubs, seit jeher) neu geladen, nur um starts/wins neu
    # zu zählen — UND das passierte bei einem noch laufenden (status=1)
    # Event bei JEDEM der 144 täglichen 10-Minuten-Läufe erneut, nicht nur
    # einmal.
    #
    # Fix: läuft jetzt NUR NOCH, wenn das Event tatsächlich FERTIG ist
    # (status==2) — nicht bei jedem Zwischenstand eines laufenden Events.
    # Das ist sicher, weil sync_event() für ein Event mit status==2 UND
    # bereits vorhandenen stage_results beim nächsten Lauf ohnehin
    # komplett übersprungen wird (s. Skip-Logik in sync_championship()) —
    # der teure Vollrecompute läuft dadurch effektiv genau EINMAL pro
    # Event-Lebenszyklus (wenn es fertig wird), nicht mehr wiederholt
    # während der gesamten ~1 Woche, die ein Event typischerweise läuft.
    # Nebeneffekt (bewusst in Kauf genommen): starts/wins eines Fahrers
    # zählen ein laufendes Event erst mit, sobald es fertig ist, nicht
    # schon während es noch läuft — bei ~1 Woche Eventdauer ein kleiner,
    # sinnvoller Kompromiss für die massive Egress-Einsparung.
    if not test and driver_info and ev_status == 2:
        try:
            names = list(driver_info.keys())
            name_list = pg_in_list(names)
            their_results = db.select_all(
                "event_results", f"driver_name=in.({name_list})&select=driver_name,position,is_dnf,is_invalid"
            )
            stats: dict = {}
            for r in their_results:
                name = r.get("driver_name", "")
                if not name or r.get("is_invalid"):   # nicht zaehlende Laeufe (Doppelstarter, not eligible)
                    continue
                s = stats.setdefault(name, {"starts": 0, "wins": 0})
                if not r.get("is_dnf", False):
                    s["starts"] += 1
                    if r.get("position") == 1:
                        s["wins"] += 1
            upsert_rows = [
                {"name": name, "starts": s["starts"], "wins": s["wins"]}
                for name, s in stats.items()
                if name in existing_drivers
            ]
            skipped = len(stats) - len(upsert_rows)
            db.upsert_all("drivers", upsert_rows, on_conflict="name")
            if skipped:
                log(f"      ⚠ Stats: {skipped} driver name(s) not in drivers table, skipped")
        except Exception as e:
            log(f"      ⚠ Stats update failed: {e}")

    return True


# ─────────────────────────────────────────────────────────────────────────────
#  SYNC: championship
# ─────────────────────────────────────────────────────────────────────────────

def sync_championship_standings(db: SupabaseClient, client, club_id: str, champ_id: str, test: bool = False):
    """
    Lädt RaceNets eigenen (dynamischen, fahreranzahl-abhängigen) Championship-
    Punktestand über den bislang ungenutzten /championship/points/-Endpoint
    (racenet_client.get_championship_standings, existierte im Client schon,
    wurde bisher nirgends aufgerufen) und speichert ihn in
    championship_standings. Wir bauen RaceNets Punkteformel NICHT selbst
    nach — RaceNet liefert das fertig berechnete Ergebnis direkt mit.
    Bewusst delete-then-insert (nicht nur upsert): RaceNets Antwort ist ein
    kompletter Snapshot, kein Delta — Fahrer, die z.B. aus der Championship
    entfernt wurden, sollen dadurch auch bei uns verschwinden.
    """
    if is_time_scoring(champ_id):
        return        # Gesamtzeit-Wertung: Standings schreibt sync_time_mode() selbst
    try:
        # max_results=100 ist der DEFAULT in racenet_client.py — bricht die
        # cursor-Pagination künstlich nach der ersten Seite ab, obwohl die
        # Funktion selbst problemlos beliebig viele Seiten laden kann.
        # Championships mit mehr als 100 Fahrern wurden dadurch stumm
        # abgeschnitten (sichtbar z.B. als exakt "100 driver(s)" in vielen
        # aufeinanderfolgenden Log-Zeilen — kein Zufall, sondern genau die
        # Kappung). 10.000 ist komfortabel über jeder realistischen
        # Championship-Größe; die Schleife bricht ohnehin von selbst ab,
        # sobald RaceNet kein cursorNext mehr liefert.
        entries = client.get_championship_standings(club_id, champ_id, max_results=10000)
    except Exception as ex:
        log(f"    ⚠ Could not load championship standings: {ex}")
        return

    if not entries:
        return

    rows = []
    for e in entries:
        name = e.get("displayName", "")
        if not name:
            continue
        rows.append({
            "championship_id":    champ_id,
            "driver_name":        name,
            "rank":                e.get("rank"),
            "points_accumulated": e.get("pointsAccumulated"),
        })

    if not test and rows:
        db.delete("championship_standings", f"championship_id=eq.{champ_id}")
        db.upsert_all("championship_standings", rows, on_conflict="championship_id,driver_name")
        log(f"    🏆 Standings synced: {len(rows)} driver(s)")


def _fill_season_numbers(db: SupabaseClient, club_id: str, log):
    """
    Setzt season_number automatisch für Championships eines Clubs, wo noch
    keine manuell gesetzt wurde: älteste Championship = Season 1,
    aufsteigend nach start_date. Bereits gesetzte Werte (egal ob vom Admin
    manuell oder aus einem früheren Lauf dieser Funktion) werden NIE
    überschrieben — die Funktion befüllt ausschließlich echte NULL-Werte.

    Bewusst pro Club einzeln aufgerufen (nicht global über alle Clubs
    hinweg) — die Nummerierung ist club-relativ, nicht club-übergreifend.
    """
    # Egress-Fix (Owner-Meldung, ~140MB/Tag trotz vorheriger Fixes): diese
    # Funktion lief bisher bei JEDEM 10-Minuten-Sync mit `select_all()` über
    # die KOMPLETTE Championship-Historie eines Clubs (bei mittlerweile
    # 140+ Championships pro Club × 11 Clubs × 144 Läufe/Tag ein
    # signifikanter, fast immer unnötiger Dauer-Verbrauch — season_number
    # ist so gut wie nie noch NULL, nachdem der erste Durchlauf alles
    # aufgefüllt hat). Jetzt: nur Championships MIT season_number IS NULL
    # laden — nach dem ersten Auffüllen ist das praktisch immer eine leere
    # oder sehr kurze Liste statt der ganzen Historie.
    #
    # select=* (komplette Zeile, nicht nur einzelne Spalten): zwei Runden
    # zuvor scheiterte der Upsert erst an "name", dann an "club_id" NOT
    # NULL — beide standen nicht im (veralteten) supabase_schema.sql als
    # NOT NULL. Statt eine dritte fehlende Spalte zu raten: komplette
    # bestehende Zeile laden und unverändert mit der neuen season_number
    # zurückschicken — unabhängig davon, welche Spalten tatsächlich NOT
    # NULL sind. Bleibt trotzdem klein, da nur die (üblicherweise 0 oder
    # sehr wenigen) noch unnummerierten Zeilen betroffen sind, nicht die
    # ganze Historie.
    champs = db.select_all(
        "championships",
        f"club_id=eq.{club_id}&season_number=is.null&select=*"
    )
    if not champs:
        return

    # Für die korrekte Season-Nummer (Rang unter ALLEN Championships des
    # Clubs, nicht nur den noch unnummerierten) brauchen wir trotzdem die
    # Gesamtzahl der bereits nummerierten — aber nur EIN Zähl-Wert, nicht
    # jede einzelne Zeile.
    #
    # Bekannte, bewusst in Kauf genommene Einschränkung: diese Annahme geht
    # davon aus, dass neu entdeckte (season_number IS NULL) Championships
    # chronologisch NEUER sind als alle bereits nummerierten — im normalen
    # 10-Minuten-Sync praktisch immer der Fall, da RaceNet Championships
    # fortlaufend anlegt, keine rückwirkend eingefügten alten Saisons.
    # Einziger Fall, wo das kippen könnte: ein `--full`-Lauf entdeckt eine
    # ÄLTERE, bisher nie synchronisierte historische Championship NACHDEM
    # neuere bereits nummeriert wurden — dann bekäme sie fälschlich eine zu
    # hohe statt einer niedrigeren Nummer. Sehr seltener Fall (season_number
    # ist ohnehin nur Anzeige, keine funktionskritische Zahl); der volle,
    # korrekte Rebuild über die gesamte Historie ist bewusst nicht mehr Teil
    # des routinemäßigen 10-Minuten-Laufs, aus Egress-Gründen.
    already_numbered = db.count("championships", f"club_id=eq.{club_id}&season_number=not.is.null")

    champs.sort(key=lambda c: c.get("start_date") or "")
    updates = []
    for i, c in enumerate(champs, start=1):
        row = dict(c)  # komplette bestehende Zeile unverändert übernehmen
        row["season_number"] = already_numbered + i
        updates.append(row)

    if updates:
        db.upsert_all("championships", updates, on_conflict="id")
        log(f"  🔢 Season numbers filled: {len(updates)} championship(s)")


def sync_championship(db: SupabaseClient, client,
                      club_id: str, champ: dict,
                      test: bool = False, force_stage_reload: bool = False):

    champ_id = champ.get("id")
    if not champ_id:
        log("  ⚠ No championship ID.")
        return

    settings   = champ.get("settings") or champ.get("championshipSettings") or {}
    champ_name = settings.get("name") or champ.get("name") or champ_id
    veh_class  = settings.get("vehicleClass") or ""
    # Start = fruehester Event-Open, Ende = spaetestes Event-Close (s. derive_champ_dates)
    start, end = derive_champ_dates(champ)
    events = champ.get("events", [])
    if start:
        log(f"    📅 Championship dates: {start} → {end or '?'}")

    log(f"  📋 {champ_name} ({champ_id})")

    if not test:
        row = {
            "id":         champ_id,
            "club_id":    club_id,
            "name":       champ_name,
            "start_date": start,
            "end_date":   end,
        }
        # Die Klasse waehlt der Admin im Setup (RaceNet liefert keine passende) —
        # ein vorhandener Wert darf vom Sync nicht ueberschrieben werden.
        have = db.select("championships", f"id=eq.{champ_id}&select=vehicle_class")
        if not (have and have[0].get("vehicle_class")):
            row["vehicle_class"] = veh_class
        db.upsert("championships", row, on_conflict="id")

    # Nach dem Upsert: die Zeile existiert, ein Club-Standard kann dort festgeschrieben werden.
    if _register_custom_scoring(db, club_id, champ_id, start, test=test):
        log(f"    🎯 Eigenes Punktesystem aktiv: {CUSTOM_SCORING[champ_id]['key']}")

    car_ratings = db.get_car_ratings(champ_id)
    if car_ratings:
        log(f"    🚗 CR loaded: {len(car_ratings)} vehicles")
    else:
        log(f"    🚗 No CR set yet — using 1.0 (configure via Admin before season)")

    events  = champ.get("events", [])
    synced  = 0
    skipped = 0
    log(f"    {len(events)} event(s) total.")
    eligible = _eligible_names(db, champ_id)   # None = keine Anmeldeliste -> kein Filter
    if eligible:
        log(f"    ✋ Nur angemeldete Fahrer werden gewertet ({len(eligible)} auf der Liste)")

    for round_num, event in enumerate(events, start=1):
        ev_id   = event.get("id")
        ev_name = (event.get("eventSettings") or {}).get("name") or ev_id

        # ── Always backfill event metadata, regardless of skip decision below.
        # This is a single cheap Supabase upsert — NOT a RaceNet stage call —
        # so it's safe to run even for events whose stage data we're skipping.
        # This is what fills in start_date/end_date for events that were
        # created earlier (e.g. via Admin's RaceNet import) without dates.
        ev_settings_bf = event.get("eventSettings") or {}
        ev_location_bf = ev_settings_bf.get("location") or ev_settings_bf.get("locationName") or ""
        ev_start_bf, ev_end_bf = extract_dates(event)

        if not test:
            db.upsert("events", {
                "id": ev_id, "championship_id": champ_id,
                "club_id": club_id, "name": ev_name, "location": ev_location_bf,
                "round_number": round_num,
                "start_date": ev_start_bf, "end_date": ev_end_bf,
                "status": event.get("status", 0),
            }, on_conflict="id")

        # Smart skip: only skip completed events that already have stage_results
        # Do NOT skip based on status==0 alone (unreliable per RaceNet client notes)
        #
        # Kein log() mehr pro geskipptem Event (vorher hier UND bei den Skip-
        # Meldungen unten) — bei hunderten bereits synchronisierten Events in
        # einem Lauf feuerte das ungebremst (kein time.sleep() im Skip-Pfad,
        # der `continue` unten überspringt den Sleep am Ende der Schleife) und
        # hat Railways 500-Logs/Sekunde-Limit gerissen. Skips zählen weiterhin
        # still mit (`skipped`-Zähler), sichtbar über die vorhandene
        # "📊 Synced: X | Skipped: Y"-Zusammenfassung am Ende. Der Date-Log
        # bleibt nur für tatsächlich verarbeitete Events (aktiv/neu/force-reload).
        if not force_stage_reload:
            has_stage_results = db.exists("stage_results", f"event_id=eq.{ev_id}")
            ev_status = event.get("status", 0)

            # Completed with data: skip stage-level reload (dates already backfilled above)
            # Ausnahme: passen die gespeicherten Ergebnisse nicht zur Anmeldeliste (z.B. Nicht-Angemeldeter
            # mit Punkten aus der Zeit vor dem Filter), wird das Event einmal neu berechnet.
            stale = bool(eligible) and has_stage_results and ev_status in (0, 2) \
                and _event_has_ineligible(db, ev_id, eligible)
            if stale:
                log(f"      ♻ Rd.{round_num}: Ergebnisse passen nicht zur Anmeldeliste — neu berechnen")
            if ev_status == 2 and has_stage_results and not stale:
                skipped += 1
                continue
            # Status==0 with data already: skip (past championship events)
            elif ev_status == 0 and has_stage_results and not stale:
                skipped += 1
                continue

            log(f"      📅 Rd.{round_num} dates: {ev_start_bf or '?'} → {ev_end_bf or '?'}")
            # Active event (status==1): always re-sync (live updates)
            if ev_status == 1:
                log(f"    🟢 Rd.{round_num} {ev_name} — active, syncing...")
            # No data yet: always try to sync
            else:
                log(f"    ↻  Rd.{round_num} {ev_name} — loading...")
        else:
            log(f"      📅 Rd.{round_num} dates: {ev_start_bf or '?'} → {ev_end_bf or '?'}")

        ok = sync_event(db, client, club_id, event,
                        champ_id, car_ratings, round_number=round_num, test=test, eligible=eligible)
        if ok:
            synced += 1
        time.sleep(0.5)

    log(f"    📊 Synced: {synced} | Skipped: {skipped}")

    sync_championship_standings(db, client, club_id, champ_id, test=test)

    return synced


# ─────────────────────────────────────────────────────────────────────────────
#  MULTICLASS-MERGE
#
#  Eine Haupt-Championship (Themed) kann im Admin (Championship Setup) mit
#  1..n Partner-Championships anderer Clubs verknüpft werden
#  (championships.multiclass_partners). Alle Zeiten aller verknüpften
#  Championships kommen in EINE gemeinsame Tabelle; erst danach wird sortiert
#  und werden Punkte vergeben (Punkte x CR der Haupt-Championship — ein
#  gemeinsames CR-Set für alle Klassen). Alles landet unter der Haupt-
#  Championship (stage_results/event_results mit src_championship_id =
#  Herkunfts-Championship des Partners; NULL = eigene Fahrer der Haupt-
#  Championship). Partner-Championships laufen nur im Hintergrund: ihre
#  event_results werden nach dem Merge entfernt, damit ELO, Club-Stats und
#  Fahrer-Statistiken nichts doppelt zählen (ihre stage_results bleiben als
#  Rohdaten erhalten).
#
#  Events werden über die Rundennummer gepaart (Rd.N der Haupt-Championship
#  = Rd.N jedes Partners), Stages über die Stage-Nummer im Event.
#
#  Doppelstarter-Regel (championships.double_starter_rule), wenn ein Fahrer in
#  mehreren Klassen desselben Events startet:
#    worst = nur der schlechtere Lauf zählt (Standard)
#    best  = nur der bessere Lauf zählt
#    both  = alle Läufe zählen (Summe)
#  Die Regel wird VOR der Platzierung angewendet: nicht zählende Läufe stehen
#  weiter in event_results (is_invalid=true, ausgegraut, position NULL, total_points 0;
#  hyp_position/hyp_points zeigen, was der Lauf im Feld wert gewesen wäre), nehmen aber
#  keinem anderen Fahrer Platz oder Punkte weg und zählen nirgends.
#
#  Voraussetzung (SQL, einmalig): claude/multiclass_schema_2.sql
#    (Spalte src_championship_id auf stage_results + event_results).
# ─────────────────────────────────────────────────────────────────────────────

MC_STAGE_COLS = ("stage_id,event_id,championship_id,driver_name,driver_id,vehicle,"
                 "time_ms,time_str,stage_position,is_dnf,platform")


def _mc_stage_cols(db) -> str:
    return (MC_STAGE_COLS + (",time_penalty_ms" if _has_penalty_col(db) else "")
            + (",assist_mask" if _has_assist_col(db) else ""))


def _mc_loyalty_refs(db: "SupabaseClient", champ_id: str, round_number) -> dict:
    """
    Referenz-Auto je Fahrer aus FRÜHEREN Events der Haupt-Championship: das Auto
    des zählenden Laufs im ersten Event, in dem es feststeht. Nicht festgelegt
    ("offen") ist es, wenn beide Läufe eines Events DNF waren. Ein Event mit nur
    einem Start legt das Auto fest. Leeres Dict, wenn es kein früheres Event gibt.
    """
    if round_number is None:
        return {}
    try:
        evs = db.select_all("events", f"championship_id=eq.{champ_id}&round_number=lt.{round_number}"
                                      f"&select=id,round_number&order=round_number.asc")
        if not evs:
            return {}
        order = {e["id"]: i for i, e in enumerate(evs)}
        ids = ",".join(e["id"] for e in evs)
        rows = db.select_all("event_results",
                             f"event_id=in.({ids})&select=event_id,driver_name,vehicle,is_invalid,is_dnf,time")
    except Exception as ex:
        log(f"      ⚠ Loyalty-Referenz nicht ladbar ({ex}) — Regel gilt ohne festes Auto")
        return {}
    grouped: dict = {}
    for r in rows:
        grouped.setdefault((r["driver_name"], r["event_id"]), []).append(r)
    refs: dict = {}
    for (name, eid), rs in sorted(grouped.items(), key=lambda x: order.get(x[0][1], 0)):
        if name in refs:
            continue
        counting = [r for r in rs if not r.get("is_invalid")]
        inv      = [r for r in rs if r.get("is_invalid")]
        if not counting:
            continue
        if all(r.get("is_dnf") for r in counting) and any(r.get("time") == "DNF" for r in inv):
            continue                                  # beide Läufe DNF → offen, nächstes Event entscheidet
        vehicles = {r.get("vehicle") for r in counting if r.get("vehicle")}
        if len(vehicles) == 1:
            refs[name] = next(iter(vehicles))
    return refs


def _mc_merge_event(db: "SupabaseClient", main: dict, main_ev: dict,
                    partner_evs: list, car_ratings: dict, rule: str, test: bool) -> bool:
    """Führt ein Event der Haupt-Championship mit den gepaarten Partner-Events zusammen."""
    champ_id = main["id"]
    ev_id    = main_ev["id"]
    ev_status = main_ev.get("status", 0)

    # Stages der Haupt-Championship (Ziel) nach Stage-Nummer
    main_stages = db.select_all("stages", f"event_id=eq.{ev_id}&select=id,stage_number,distance_km&order=stage_number.asc")
    dist_by_no  = {st["stage_number"]: st.get("distance_km") for st in main_stages}
    if not main_stages:
        return False
    stage_id_by_no = {s["stage_number"]: s["id"] for s in main_stages}

    # Zeilen je (stage_nummer, Herkunft)
    # Herkunft None = Haupt-Championship, sonst Partner-Championship-ID.
    entries_by_stage: dict = {no: [] for no in stage_id_by_no}   # no -> [row, ...]

    # Eigene Zeilen — nur die mit src NULL (Partner-Zeilen früherer Merge-Läufe werden neu erzeugt)
    own = db.select_all("stage_results",
                        f"event_id=eq.{ev_id}&src_championship_id=is.null&select={_mc_stage_cols(db)}")
    no_by_stage = {sid: no for no, sid in stage_id_by_no.items()}
    for r in own:
        no = no_by_stage.get(r.get("stage_id"))
        if no is not None:
            entries_by_stage[no].append({**r, "_src": None})

    partner_event_ids = []
    for pev in partner_evs:
        partner_event_ids.append(pev["id"])
        p_stages = db.select_all("stages", f"event_id=eq.{pev['id']}&select=id,stage_number")
        p_no_by_sid = {s["id"]: s["stage_number"] for s in p_stages}
        prows = db.select_all("stage_results",
                              f"event_id=eq.{pev['id']}&src_championship_id=is.null&select={_mc_stage_cols(db)}")
        for r in prows:
            no = p_no_by_sid.get(r.get("stage_id"))
            if no in entries_by_stage:
                entries_by_stage[no].append({**r, "_src": pev["championship_id"]})

    # Teilnahmeberechtigung (Teamed): Nicht angemeldete Fahrer (egal in welcher Klasse) sind PRIVATEERS. Sie werden
    # VOR jeder Team-Berechnung entfernt (kein Platz, keine Team-Punkte, niemand rutscht ihretwegen nach hinten) und
    # nur untereinander gerankt (_privateer_rows). Ohne Anmeldeliste: kein Filter.
    eligible = _eligible_names(db, champ_id)
    priv_by_stage: dict = {}
    if eligible:
        for no in list(entries_by_stage):
            keep = []
            for r in entries_by_stage[no]:
                nm = (r.get("driver_name") or "")
                if nm and nm.strip().casefold() not in eligible:
                    priv_by_stage.setdefault(no, []).append(r)
                else:
                    keep.append(r)
            entries_by_stage[no] = keep
        if priv_by_stage:
            names = sorted({r["driver_name"] for v in priv_by_stage.values() for r in v})
            log(f"      🏁 Privateers (eigene Wertung): {', '.join(names)}")

    def _priv_rows():
        lists = []
        for no in sorted(priv_by_stage):
            ents = sorted(priv_by_stage[no], key=lambda r: (r.get("time_ms") is None, r.get("time_ms") or 0))
            lists.append((stage_max_ms(dist_by_no.get(no)),
                          [{"key": (r["driver_name"], r["_src"]), "time_ms": r.get("time_ms"),
                            "driver_id": r.get("driver_id", ""), "vehicle": r.get("vehicle", ""),
                            "platform": r.get("platform", "")} for r in ents]))
        return _privateer_rows(ev_id, champ_id, lists, car_ratings, rule)

    # Pro Stage: gemeinsam nach Zeit sortieren
    stage_data = []   # [(stage_no, [rows sortiert])]
    for no in sorted(entries_by_stage):
        rows = entries_by_stage[no]
        if not rows:
            continue
        rows.sort(key=lambda r: (r.get("time_ms") is None, r.get("time_ms") or 0))
        stage_data.append((no, rows))

    if not stage_data:
        if priv_by_stage and not test:
            _write_ineligible_rows(db, ev_id, champ_id, _priv_rows())
        return False

    # Event-Ergebnis je (Fahrer, Herkunft) — gleiche Logik wie sync_event():
    # alle Stage-Zeiten summieren, Finisher/DNF allein nach der LETZTEN Stage mit Daten.
    info: dict = {}      # (name, src) -> {driver_id, vehicle, platform}
    total: dict = {}
    done:  dict = {}
    for _no, rows in stage_data:
        for r in rows:
            k = (r["driver_name"], r["_src"])
            info.setdefault(k, {"driver_id": r.get("driver_id", ""), "vehicle": r.get("vehicle", ""),
                                "platform": r.get("platform", "")})
            if r.get("time_ms") is not None:
                total[k] = total.get(k, 0) + r["time_ms"]
                done[k]  = done.get(k, 0) + 1
    # Fehlt einem Eintrag die Zeit auf einer Stage, zaehlt dort die Maximalzeit der Strecke
    # (stage_max_ms aus distance_km; Regel wie in sync_event). Ohne Streckenlaenge: keine Strafzeit.
    for no, rows in stage_data:
        max_ms = stage_max_ms(dist_by_no.get(no))
        have   = {(r["driver_name"], r["_src"]) for r in rows if r.get("time_ms") is not None}
        if max_ms is None:
            if any(k not in have for k in info):
                log(f"      ⚠ Stage {no}: keine Streckenlaenge — fehlende Zeiten ohne Strafzeit")
            continue
        for k in info:
            if k not in have:
                total[k] = total.get(k, 0) + max_ms
    is_dnf = {k: True for k in info}
    last_max = stage_max_ms(dist_by_no.get(stage_data[-1][0]))
    for r in stage_data[-1][1]:
        k = (r["driver_name"], r["_src"])
        if r.get("time_ms") is not None and not is_dnf_ms(r["time_ms"], last_max):
            is_dnf[k] = False

    # Doppelstarter-Regel ZUERST, vor jeder Platzierung: pro Fahrer wird festgelegt,
    # welche Wertung(en) zählen. Nicht zählende Läufe ("ungültig") bekommen weder
    # Platz noch Punkte und nehmen anderen Fahrern keinen Platz/keine Punkte weg —
    # gerankt wird nur unter den zählenden Wertungen. Schlechter/besser = DNF vor
    # Finisher, dann nach Gesamtzeit.
    keys_by_driver: dict = {}
    for k in info:
        keys_by_driver.setdefault(k[0], []).append(k)
    invalid: set = set()
    # Auto fest nach dem ersten Event: hat der Fahrer schon ein Loyalty-Auto und fährt es
    # in diesem Event, zählt IMMER dessen Lauf (worst/best gilt nur für das erste Event
    # bzw. solange das Auto noch offen ist). Ohne Lauf mit diesem Auto (Fahrer hat sich
    # umentschieden) entscheidet die Regel wie gewohnt.
    loyalty_refs = _mc_loyalty_refs(db, champ_id, main_ev.get("round_number")) if rule in ("worst", "best") else {}
    if rule in ("worst", "best"):
        for name, ks in keys_by_driver.items():
            if len(ks) < 2:
                continue
            ref = loyalty_refs.get(name)
            same = [k for k in ks if ref and info[k]["vehicle"] == ref]
            if len(same) == 1:
                invalid.update(k for k in ks if k != same[0])
                continue
            all_ks = ks
            if len(same) > 1:
                ks = same          # mehrere Läufe mit dem Loyalty-Auto: Regel nur unter diesen
            # DNF ist immer "schlechter" als ein Finish. Sind BEIDE Läufe DNF, entscheiden die
            # DNF-Punkte (hängen am CR des Autos): worst = weniger Punkte, best = mehr Punkte.
            badness = lambda k: (is_dnf[k],
                                 -get_base_points_for(0, True, champ_id) * car_ratings.get(info[k]["vehicle"], 1.0)
                                 if is_dnf[k] else total.get(k, 0))
            keep = max(ks, key=badness) if rule == "worst" else min(ks, key=badness)
            invalid.update(k for k in (all_ks if len(same) > 1 else ks) if k != keep)

    # Stage-Positionen/-Siege nur unter den zählenden Wertungen
    stage_rows_out = []
    wins: dict = {}
    for no, rows in stage_data:
        rank = 0
        for r in rows:
            k = (r["driver_name"], r["_src"])
            if k in invalid:
                pos = 0
            else:
                rank += 1
                pos = rank
                if rank == 1 and r.get("time_ms") is not None and not is_dnf_ms(r["time_ms"], stage_max_ms(dist_by_no.get(no))):
                    wins[k] = wins.get(k, 0) + 1
            stage_rows_out.append({
                "stage_id":        stage_id_by_no[no],
                "event_id":        ev_id,
                "championship_id": champ_id,
                "driver_name":     r["driver_name"],
                "driver_id":       r.get("driver_id", ""),
                "vehicle":         r.get("vehicle", ""),
                "time_ms":         r.get("time_ms"),
                "time_str":        r.get("time_str", ""),
                "stage_position":  pos,
                "is_dnf":          r.get("is_dnf", False),
                "platform":        r.get("platform", ""),
                "src_championship_id": r["_src"],
                **({"time_penalty_ms": r.get("time_penalty_ms")} if _has_penalty_col(db) else {}),
                **({"assist_mask": r.get("assist_mask")} if _has_assist_col(db) else {}),
            })
    for no, rows in priv_by_stage.items():
        for r in rows:
            stage_rows_out.append({
                "stage_id": stage_id_by_no[no], "event_id": ev_id, "championship_id": champ_id,
                "driver_name": r["driver_name"], "driver_id": r.get("driver_id", ""), "vehicle": r.get("vehicle", ""),
                "time_ms": r.get("time_ms"), "time_str": r.get("time_str", ""), "stage_position": 0,
                "is_dnf": r.get("is_dnf", False), "platform": r.get("platform", ""),
                "src_championship_id": r["_src"],
                **({"time_penalty_ms": r.get("time_penalty_ms")} if _has_penalty_col(db) else {}),
                **({"assist_mask": r.get("assist_mask")} if _has_assist_col(db) else {}),
            })
    bonus_per_win = get_stage_bonus_points_for(champ_id)

    finishers = sorted([k for k in info if not is_dnf[k] and k not in invalid], key=lambda k: total.get(k, 0))
    dnfs      = [k for k in info if is_dnf[k] and k not in invalid]

    # Pro-Stage-Wertung (scoring_modes): nur zählende Läufe; Stage-Reihenfolge aus main_stages
    # (letzte = Power Stage, auch wenn dort noch keine Zeiten stehen).
    per_stage_pts = None
    if is_per_stage_scoring(champ_id):
        rows_by_no = dict(stage_data)
        def _ent(no, r):
            return ((r["driver_name"], r["_src"]), r.get("time_ms"),
                    is_dnf_ms(r.get("time_ms"), stage_max_ms(dist_by_no.get(no))))
        ordered_nos = sorted(stage_id_by_no)
        counting = [[_ent(no, r) for r in rows_by_no.get(no, [])
                     if (r["driver_name"], r["_src"]) not in invalid] for no in ordered_nos]
        per_stage_pts = _mode_stage_points(CUSTOM_SCORING[champ_id], counting)
        own_by_key: dict = {}
        for i_no, no in enumerate(ordered_nos):
            for r in rows_by_no.get(no, []):
                k, t, d = _ent(no, r)
                own_by_key.setdefault(k, [None] * len(ordered_nos))[i_no] = (t, d)

    def _row(k, pos, dnf):
        i     = info[k]
        base  = per_stage_pts.get(k, 0) if per_stage_pts is not None else get_base_points_for(pos, dnf, champ_id)
        cr    = car_ratings.get(i["vehicle"], 1.0)
        crpts = round(base * cr, 2)
        bonus = wins.get(k, 0) * bonus_per_win
        return {
            "event_id": ev_id, "championship_id": champ_id,
            "driver_name": k[0], "driver_id": i["driver_id"],
            "position": 0 if dnf else pos, "vehicle": i["vehicle"], "platform": i["platform"],
            "total_time_ms": None if dnf else total[k],
            "time": "DNF" if dnf else ms_to_display(total[k]),
            "stages_completed": done.get(k, 0), "is_dnf": dnf,
            "base_points": base, "cr_multiplier": cr, "cr_points": crpts,
            "bonus_points": bonus, "total_points": round(crpts + bonus, 2),
            "src_championship_id": k[1], "is_invalid": False,
        }

    def _invalid_row(k):
        # Nicht zählender Lauf: zählt nirgends (position NULL, total_points 0), zeigt aber
        # die hypothetische Platzierung/Punkte, die er im Feld der zählenden Läufe hätte
        # (andere Fahrer werden dadurch NICHT verdrängt).
        i = info[k]
        dnf = is_dnf[k]
        cr  = car_ratings.get(i["vehicle"], 1.0)
        if dnf:
            hyp_pos = None
            hyp_pts = round(get_base_points_for(0, True, champ_id) * cr, 2)
        else:
            hyp_pos = 1 + sum(1 for f in finishers if total.get(f, 0) < total.get(k, 0))
            hyp_pts = round(get_base_points_for(hyp_pos, False, champ_id) * cr, 2)
        if per_stage_pts is not None:
            hyp_pts = round(_mode_hyp_stage_points(CUSTOM_SCORING[champ_id], counting,
                                                   own_by_key.get(k, [])) * cr, 2)
        return {
            "event_id": ev_id, "championship_id": champ_id,
            "driver_name": k[0], "driver_id": i["driver_id"],
            "position": None, "vehicle": i["vehicle"], "platform": i["platform"],
            "total_time_ms": None if dnf else total.get(k),
            "time": "DNF" if dnf else ms_to_display(total.get(k)),
            "stages_completed": done.get(k, 0), "is_dnf": False,   # kein DNF: Zeile soll nirgends als Ausfall zählen
            "base_points": 0, "cr_multiplier": cr,
            "cr_points": 0, "bonus_points": 0, "total_points": 0,
            "src_championship_id": k[1], "is_invalid": True,
            "hyp_position": hyp_pos, "hyp_points": hyp_pts,
        }

    event_rows = [_row(k, p, False) for p, k in enumerate(finishers, start=1)] + \
                 [_row(k, 0, True) for k in dnfs] + \
                 [_invalid_row(k) for k in sorted(invalid)]
    n_before = len(info)

    log(f"      🔀 Multiclass Rd.{main_ev.get('round_number')}: "
        f"{len(stage_data)} Stage(s), {n_before} Wertung(en), {len(invalid)} ungültig nach Regel '{rule}' "
        f"(Partner-Events: {len(partner_evs)})")

    if test:
        return True

    # PostgREST verlangt bei Bulk-Inserts identische Schlüssel in allen Zeilen
    # (sonst 400 PGRST102 "All object keys must match") — normale und ungültige
    # Zeilen haben unterschiedliche Felder (hyp_*), daher auffüllen.
    def _same_keys(rows):
        keys = set().union(*(r.keys() for r in rows)) if rows else set()
        return [{k: r.get(k) for k in keys} for r in rows]
    event_rows      = _same_keys(event_rows)
    stage_rows_out  = _same_keys(stage_rows_out)

    # Schreiben: erst alles berechnet, dann ersetzen
    stage_ids = list(stage_id_by_no.values())
    db.delete("stage_results", f"event_id=eq.{ev_id}")
    for i in range(0, len(stage_rows_out), 50):
        db.upsert("stage_results", stage_rows_out[i:i+50], on_conflict="id")
        time.sleep(0.05)
    db.delete("event_results", f"event_id=eq.{ev_id}")
    for i in range(0, len(event_rows), 50):
        db.upsert("event_results", event_rows[i:i+50], on_conflict="id")
        time.sleep(0.05)

    if priv_by_stage:
        _write_ineligible_rows(db, ev_id, champ_id, _priv_rows())

    # Partner-Ergebnisse entfernen (nur event_results — Rohdaten in stage_results bleiben)
    for pid in partner_event_ids:
        try:
            db.delete("event_results", f"event_id=eq.{pid}")
        except Exception as ex:
            log(f"      ⚠ Could not clear partner event_results {pid}: {ex}")

    # starts/wins neu zählen (nur für abgeschlossene Events, wie in sync_event Schritt 6)
    if ev_status == 2:
        try:
            names = sorted({r["driver_name"] for r in event_rows})
            their = db.select_all("event_results",
                                  f"driver_name=in.({pg_in_list(names)})&select=driver_name,position,is_dnf,is_invalid")
            stats: dict = {}
            for r in their:
                if r.get("is_invalid"):
                    continue
                s = stats.setdefault(r["driver_name"], {"starts": 0, "wins": 0})
                if not r.get("is_dnf", False):
                    s["starts"] += 1
                    if r.get("position") == 1:
                        s["wins"] += 1
            existing = {r["name"] for r in db.select_all("drivers", f"name=in.({pg_in_list(names)})&select=name")}
            new_d = [{"name": n, "elo": 1000, "wins": 0, "starts": 0, "country": ""}
                     for n in names if n not in existing]
            if new_d:
                db.insert_ignore("drivers", new_d, on_conflict="name")
                existing |= {d["name"] for d in new_d}
            db.upsert_all("drivers",
                          [{"name": n, "starts": s["starts"], "wins": s["wins"]}
                           for n, s in stats.items() if n in existing], on_conflict="name")
        except Exception as ex:
            log(f"      ⚠ Multiclass stats update failed: {ex}")
    return True


def _mc_rebuild_standings(db: "SupabaseClient", champ_id: str):
    """
    championship_standings der Haupt-Championship aus den zusammengeführten
    event_results neu aufbauen (RaceNets eigener Punktestand kennt nur die
    Fahrer des Haupt-Clubs). Summe total_points je Fahrer; best_of_events
    (schlechteste Events streichen) wird berücksichtigt.
    """
    if is_time_scoring(champ_id):
        return        # Gesamtzeit-Wertung: Standings schreibt sync_time_mode() selbst
    meta = db.select("championships", f"id=eq.{champ_id}&select=best_of_events")
    best_of = (meta[0].get("best_of_events") if meta else None) or None
    rows = db.select_all("event_results",
                         f"championship_id=eq.{champ_id}&is_invalid=eq.false&select=driver_name,event_id,total_points")
    per_driver: dict = {}
    for r in rows:
        per_driver.setdefault(r["driver_name"], []).append(float(r.get("total_points") or 0))
    totals = {}
    for name, pts in per_driver.items():
        pts = sorted(pts, reverse=True)
        if best_of:
            pts = pts[:best_of]
        totals[name] = round(sum(pts), 2)
    ranked = sorted(totals.items(), key=lambda kv: -kv[1])
    out = [{"championship_id": champ_id, "driver_name": n, "rank": i,
            "points_accumulated": p} for i, (n, p) in enumerate(ranked, start=1)]
    if out:
        db.delete("championship_standings", f"championship_id=eq.{champ_id}")
        db.upsert_all("championship_standings", out, on_conflict="championship_id,driver_name")
        log(f"    🏆 Multiclass standings rebuilt: {len(out)} driver(s)")


def _mc_club_roles(db: "SupabaseClient"):
    """(Haupt-Club-IDs, Partner-Club-IDs) aller aktuellen Multiclass-Championships."""
    from datetime import date, timedelta
    cutoff = (date.today() - timedelta(days=14)).isoformat()
    mains = [c for c in db.select_all("championships",
                                      "select=id,club_id,end_date,multiclass_partners&multiclass_partners=neq.%7B%7D")
             if isinstance(c.get("multiclass_partners"), list) and c["multiclass_partners"]
             and (not c.get("end_date") or c["end_date"] >= cutoff)]
    main_clubs = {str(c["club_id"]) for c in mains if c.get("club_id")}
    partner_ids = sorted({pid for c in mains for pid in c["multiclass_partners"]})
    partner_clubs = set()
    if partner_ids:
        for r in db.select_all("championships", f"select=id,club_id&id=in.({','.join(partner_ids)})"):
            if r.get("club_id"):
                partner_clubs.add(str(r["club_id"]))
    return main_clubs, partner_clubs


# ─────────────────────────────────────────────────────────────────────────────
#  FLAGS ("gelbe Karte", Teamed): zu viele verpasste Events als Teammitglied
# ─────────────────────────────────────────────────────────────────────────────
#  Regel: Gratis-Events = Events - best_of_events (ohne best_of: 1). Jedes weitere verpasste Event = 1 Flag.
#  Berechnet erst, wenn ALLE Events der Championship beendet sind (Status 2). Wer in einer Championship alle
#  Events gefahren ist (als Teammitglied ODER als Privateer), dessen aelteren Flags werden erledigt (cleared_by).
#  Ab 2 aktiven Flags kommt eine neue Anmeldung "on hold" (team_signup.py) und muss im Admin freigegeben werden.
#  Voraussetzung (SQL, einmalig): driver_flags.sql

def update_driver_flags(db: "SupabaseClient", test: bool = False):
    from datetime import date, timedelta
    try:
        team_champs = sorted({t["championship_id"] for t in db.select_all("teams", "select=championship_id")
                              if t.get("championship_id")})
    except Exception:
        return
    cutoff = (date.today() - timedelta(days=14)).isoformat()
    for cid in team_champs:
        try:
            evs = db.select_all("events", f"championship_id=eq.{cid}&select=id,status,end_date")
            if not evs or any(e.get("status") != 2 for e in evs):
                continue                      # Saison laeuft noch
            last_end = max((e.get("end_date") or "") for e in evs)
            have = db.select("driver_flags", f"championship_id=eq.{cid}&select=driver_name&limit=1")
            if have and last_end and last_end[:10] < cutoff:
                continue                      # alt und schon berechnet
            meta = db.select("championships", f"id=eq.{cid}&select=best_of_events")
            best_of = (meta[0].get("best_of_events") if meta else None) or None
            n = len(evs)
            free = max(0, n - best_of) if best_of else 1
            ev_ids = {e["id"] for e in evs}
            members = set()
            for t in db.select_all("teams", f"championship_id=eq.{cid}&select=team_members(driver_name)"):
                members |= {m["driver_name"] for m in (t.get("team_members") or []) if m.get("driver_name")}
            driven: dict = {}
            privateers = set()
            for r in db.select_all("event_results", f"championship_id=eq.{cid}&select=driver_name,event_id,ineligible"):
                if r.get("event_id") in ev_ids and r.get("driver_name"):
                    driven.setdefault(r["driver_name"], set()).add(r["event_id"])
                    if r.get("ineligible"):
                        privateers.add(r["driver_name"])
            rows, full = [], set()
            for name in sorted(members):
                missed = n - len(driven.get(name, set()))
                rows.append({"championship_id": cid, "driver_name": name, "events_total": n, "missed": missed,
                             "free": free, "flags": max(0, missed - free),
                             "computed_at": datetime.now(timezone.utc).isoformat()})
                if missed == 0:
                    full.add(name)
            full |= {nm for nm in privateers if nm not in members and len(driven.get(nm, set())) >= n}
            log(f"  🟨 Flags {cid}: {n} Events, best_of={best_of}, gratis={free} — "
                f"{sum(1 for r in rows if r['flags'] > 0)} Fahrer mit Flag(s), {len(full)} Fahrer 'alle Events gefahren'")
            if test:
                continue
            if rows:
                db.upsert_all("driver_flags", rows, on_conflict="championship_id,driver_name")
            for name in sorted(full):
                # aeltere Flags erledigt (nur andere Championships; Zeilen dieser Saison bleiben)
                db.patch("driver_flags",
                         f"driver_name=eq.{quote(name, safe='')}&cleared_by=is.null&flags=gt.0&championship_id=neq.{cid}",
                         {"cleared_by": cid})
        except Exception as ex:
            log(f"  ⚠ Flags {cid} fehlgeschlagen (driver_flags.sql ausgefuehrt?): {ex}")


# ────────────────────────────────────────────────────────
#  GESAMTZEIT-WERTUNG (Paris-Dakar): scoring_mode 'total_time'
# ────────────────────────────────────────────────────────
#  Laeuft NACH Sync und Multiclass-Merge: liest die gespeicherten stage_results (inkl. Partner-Club),
#  rechnet pro Event die gewertete Gesamtzeit (time_mode.py), schreibt event_results neu und baut die
#  Zeit-Standings (nur GESCHLOSSENE Events). Voraussetzung (SQL, einmalig): total_time.sql

def _time_event_recompute(db: "SupabaseClient", cid: str, ev: dict, car_ratings: dict, rule: str, test: bool):
    ev_id = ev["id"]
    stages = db.select_all("stages",
        f"event_id=eq.{ev_id}&select=id,stage_number,distance_km,is_liaison,liaison_limit_ms&order=stage_number.asc")
    if not stages:
        return
    no_by_sid = {s["id"]: s["stage_number"] for s in stages}
    cfg = [{"no": s["stage_number"], "max_ms": stage_max_ms(s.get("distance_km")),
            "is_liaison": bool(s.get("is_liaison")), "limit_ms": s.get("liaison_limit_ms")} for s in stages]
    max_by_no = {c["no"]: c["max_ms"] for c in cfg}
    missed = None if any(c["max_ms"] is None for c in cfg) else sum(c["max_ms"] for c in cfg)
    for c in cfg:
        if c["max_ms"] is None:
            log(f"      ⚠ Stage {c['no']}: keine Streckenlaenge — Maximalzeit unbekannt")
        if c["is_liaison"] and c["limit_ms"] is None:
            log(f"      ⚠ Liaison Stage {c['no']}: kein Zeitlimit gesetzt (Admin) — nur Strafzeit wird gewertet")

    rows = db.select_all("stage_results",
        f"event_id=eq.{ev_id}&select=stage_id,driver_name,driver_id,vehicle,time_ms,platform,"
        f"src_championship_id,time_penalty_ms" + (",assist_mask" if _has_assist_col(db) else ""))
    results = []
    for r in rows:
        no = no_by_sid.get(r.get("stage_id"))
        if no is None or not r.get("driver_name"):
            continue
        results.append({
            "stage_no": no, "driver_name": r["driver_name"], "src": r.get("src_championship_id"),
            "vehicle": r.get("vehicle", ""), "time_ms": r.get("time_ms"),
            "time_penalty_ms": r.get("time_penalty_ms") or 0, "driver_id": r.get("driver_id", ""),
            "platform": r.get("platform", ""), "assist_mask": r.get("assist_mask") or 0,
            "is_max": is_dnf_ms(r.get("time_ms"), max_by_no.get(no))})
    unknown_cars: set = set()

    def cr_of(vehicle):
        if vehicle not in car_ratings:
            unknown_cars.add(vehicle)
        return car_ratings.get(vehicle, 1.0)

    assist_on = (ev.get("round_number") or 0) >= ASSIST_PENALTY_FROM_ROUND
    manual = _load_manual_penalties(db, ev_id, no_by_sid)
    runs = TM.compute_event_runs(cfg, results, cr_of, rule, assist_penalty=assist_on, penalties=manual)
    if manual:
        log(f"      ⚖ Manuelle Strafen: {len(manual)} Eintrag/Eintraege in diesem Event")
    n_ass = sum(r.get("assist_stages", 0) for r in runs if not r["invalid"])
    if n_ass:
        log(f"      🚫 Fahrhilfen (Automatik/TC): {n_ass} Stage(s) mit +10 % Strafe, "
            f"{sum(1 for r in runs if not r['invalid'] and r.get('assist_stages'))} Fahrer")
    if unknown_cars:
        log(f"      ⚠ Auto ohne CR (zaehlt mit 1.0): {', '.join(sorted(str(v) for v in unknown_cars))}")
    event_rows = []
    for r in runs:
        event_rows.append({
            "event_id": ev_id, "championship_id": cid, "driver_name": r["name"], "driver_id": r["driver_id"],
            "position": r["position"], "vehicle": r["vehicle"], "platform": r["platform"],
            "total_time_ms": r["scored_ms"], "time": ms_to_display(r["scored_ms"]),
            "stages_completed": r["done"], "is_dnf": bool(r["is_dnf"] and not r["invalid"]),
            "base_points": 0, "cr_multiplier": car_ratings.get(r["vehicle"], 1.0), "cr_points": 0,
            "bonus_points": 0, "total_points": 0, "src_championship_id": r["src"],
            "is_invalid": r["invalid"], "cars": r["cars"], "hyp_position": None, "hyp_points": None,
            **({"penalty_ms": r.get("penalty_ms") or 0} if _has_ev_penalty_col(db) else {})})
    log(f"      ⏱  Gesamtzeit Rd.{ev.get('round_number')}: {len(runs)} Wertung(en), "
        f"{sum(1 for r in runs if r['invalid'])} ungueltig (Regel '{rule}')")
    if test or not event_rows:
        return
    db.delete("event_results", f"event_id=eq.{ev_id}")
    for i in range(0, len(event_rows), 50):
        db.upsert("event_results", event_rows[i:i + 50], on_conflict="id")
        time.sleep(0.05)
    if missed != ev.get("missed_ms"):
        db.patch("events", f"id=eq.{ev_id}", {"missed_ms": missed})
        ev["missed_ms"] = missed


def _time_rebuild_standings(db: "SupabaseClient", cid: str, events: list, test: bool):
    rows = db.select_all("event_results",
        f"championship_id=eq.{cid}&is_invalid=eq.false&select=driver_name,event_id,total_time_ms,cars,is_dnf")
    data = [{"driver_name": r["driver_name"], "event_id": r["event_id"], "scored_ms": r.get("total_time_ms"),
             "cars": r.get("cars") or [], "is_dnf": bool(r.get("is_dnf"))} for r in rows if r.get("driver_name")]
    st = TM.build_standings(events, data)
    if not st:
        return
    out = [{"championship_id": cid, "driver_name": x["driver_name"], "rank": x["rank"],
            "points_accumulated": None, "total_time_ms": x["total_time_ms"],
            "car_penalty_ms": x["car_penalty_ms"], "events_counted": x["events_counted"],
            "finisher": x["finisher"]} for x in st]
    log(f"    ⏱  Zeit-Standings {cid}: {len(out)} Fahrer, {sum(1 for e in events if e.get('status') == 2)}/{len(events)} Events geschlossen")
    if test:
        return
    db.delete("championship_standings", f"championship_id=eq.{cid}")
    db.upsert_all("championship_standings", out, on_conflict="championship_id,driver_name")


def sync_time_mode(db: "SupabaseClient", test: bool = False, only: str | None = None, force: bool = False):
    from datetime import date, timedelta
    try:
        champs = db.select_all("championships", "select=id,double_starter_rule&scoring_mode=eq.total_time"
                               + (f"&id=eq.{only}" if only else ""))
    except Exception:
        return
    recent = (date.today() - timedelta(days=3)).isoformat()
    for c in champs:
        cid = c["id"]
        try:
            events = db.select_all("events",
                f"championship_id=eq.{cid}&select=id,status,round_number,end_date,missed_ms&order=round_number.asc")
            if not events:
                continue
            car_ratings = db.get_car_ratings(cid)
            rule = c.get("double_starter_rule") or "worst"
            for ev in events:
                # offene Events und frisch beendete bei jedem Lauf; alte nur, wenn noch nie gerechnet
                fresh = force or ev.get("status") != 2 or ev.get("missed_ms") is None or (ev.get("end_date") or "")[:10] >= recent
                if fresh and ev.get("status") in (1, 2):
                    _time_event_recompute(db, cid, ev, car_ratings, rule, test)
            _time_rebuild_standings(db, cid, events, test)
        except Exception as ex:
            log(f"  ⚠ Gesamtzeit {cid} fehlgeschlagen (total_time.sql ausgefuehrt?): {ex}")


def sync_multiclass(db: "SupabaseClient", test: bool = False, remerge_all: bool = False,
                    only_club=None, merged_clubs=None):
    """
    Führt Haupt-Championships mit Partner-Verknüpfung zusammen. Wird direkt nach
    dem Sync des Haupt-Clubs aufgerufen (only_club=<club_id>), damit die
    kombinierte Wertung nicht minutenlang durch die rohe Einzel-Club-Wertung
    ersetzt ist, und am Ende des Laufs für alle noch nicht gemergten Haupt-Clubs
    (merged_clubs). Fehler hier brechen den restlichen Sync nie ab (Aufrufer
    fängt Exceptions).
    """
    from datetime import date, timedelta
    cutoff = (date.today() - timedelta(days=14)).isoformat()
    filt = "select=id,club_id,start_date,end_date,multiclass_partners,double_starter_rule,best_of_events&multiclass_partners=neq.%7B%7D"
    mains = [c for c in db.select_all("championships", filt)
             if isinstance(c.get("multiclass_partners"), list) and c["multiclass_partners"]
             and (remerge_all or not c.get("end_date") or c["end_date"] >= cutoff)]
    if only_club is not None:
        mains = [c for c in mains if str(c.get("club_id")) == str(only_club)]
    elif merged_clubs:
        mains = [c for c in mains if str(c.get("club_id")) not in merged_clubs]
    if not mains:
        return
    if merged_clubs is not None:
        merged_clubs.update(str(c.get("club_id")) for c in mains)

    for main in mains:
        partners = main["multiclass_partners"]
        rule = main.get("double_starter_rule") or "worst"
        if main["id"] not in CUSTOM_SCORING:   # z.B. --remerge alter Championships ohne Sync in diesem Lauf
            _register_custom_scoring(db, main.get("club_id"), main["id"], main.get("start_date"), test=test)
        log(f"\n🔀 Multiclass: {main['id']} + {len(partners)} Partner ({', '.join(partners)}), Regel={rule}")

        ev_cols = "select=id,championship_id,round_number,status,location,start_date"
        main_evs = db.select_all("events", f"championship_id=eq.{main['id']}&{ev_cols}&order=round_number.asc")
        partner_evs_by_champ = {
            pid: {e["round_number"]: e for e in
                  db.select_all("events", f"championship_id=eq.{pid}&{ev_cols}&order=round_number.asc")}
            for pid in partners
        }
        car_ratings = db.get_car_ratings(main["id"])

        changed = False
        for ev in main_evs:
            rn = ev.get("round_number")
            pevs = [partner_evs_by_champ[pid][rn] for pid in partners if rn in partner_evs_by_champ[pid]]
            if not pevs:
                continue
            for pev in pevs:
                if (pev.get("location") or "") != (ev.get("location") or ""):
                    log(f"      ⚠ Rd.{rn}: Location weicht ab ('{ev.get('location')}' vs "
                        f"'{pev.get('location')}' in {pev['championship_id']}) — Pairing nach Rundennummer prüfen!")

            statuses = [ev.get("status", 0)] + [p.get("status", 0) for p in pevs]
            if not any(s in (1, 2) for s in statuses):
                continue   # noch nichts gefahren

            # Aktive Events (status 1) bei jedem Lauf; abgeschlossene nur, wenn noch nie gemergt
            live = 1 in statuses
            if not live and not remerge_all:
                already = db.exists("stage_results",
                                    f"event_id=eq.{ev['id']}&src_championship_id=not.is.null")
                if already:
                    continue
            try:
                if _mc_merge_event(db, main, ev, pevs, car_ratings, rule, test):
                    changed = True
            except Exception as ex:
                log(f"      ❌ Multiclass merge Rd.{rn} failed: {ex}")

        if changed and not test:
            try:
                _mc_rebuild_standings(db, main["id"])
            except Exception as ex:
                log(f"    ⚠ Multiclass standings failed: {ex}")


# ─────────────────────────────────────────────────────────────────────────────
#  MAIN
# ─────────────────────────────────────────────────────────────────────────────

def main():
    test_mode      = "--test" in sys.argv
    force_full     = "--full" in sys.argv           # visit ALL championships (not just current)
    force_stages   = "--force-stages" in sys.argv    # ALSO re-fetch stage data for already-synced events
    standings_only = "--standings-only" in sys.argv  # NUR championship_standings nachladen (kein Event-/Stage-Sync)

    print("=" * 60)
    print("  GRF Sync Script v3")
    if test_mode:
        print("  Mode: TEST — no writes to Supabase")
    elif standings_only:
        print("  Mode: STANDINGS-ONLY — refresh championship_standings for every championship, no event/stage/result sync")
    elif force_full and force_stages:
        print("  Mode: FULL RE-SYNC — all championships, all stages re-fetched")
    elif force_full:
        print("  Mode: FULL — all championships, smart-skip on stage data")
    else:
        print("  Mode: SMART — all clubs, current championship only, skips completed & synced events")
    print(f"  Time: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    print("=" * 60)

    # RaceNet
    log("Connecting to RaceNet...")
    try:
        from racenet_client import RacenetClient
        client   = RacenetClient()
        identity = client.test_auth()
        log(f"✅ RaceNet: {identity.get('displayName', '?')}")
    except Exception as ex:
        log(f"❌ RaceNet failed: {ex}")
        sys.exit(1)

    # Supabase
    if not SUPABASE_KEY:
        log("❌ SUPABASE_SERVICE_KEY environment variable is not set (or empty).")
        log("   This script now requires the service_role key from Supabase")
        log("   (Dashboard → Settings → API → service_role), set as an environment")
        log("   variable — it no longer has the key hardcoded. If running locally,")
        log("   set it in your shell before running, e.g.:")
        log("   export SUPABASE_SERVICE_KEY='eyJ...'  (Mac/Linux)")
        log("   $env:SUPABASE_SERVICE_KEY='eyJ...'     (Windows PowerShell)")
        sys.exit(1)

    log("Connecting to Supabase...")
    try:
        db = SupabaseClient(SUPABASE_URL, SUPABASE_KEY)
        db.select("championships", "limit=1")
        log("✅ Supabase: connected")
    except Exception as ex:
        log(f"❌ Supabase failed: {ex}")
        sys.exit(1)

    t0 = time.time()
    total_synced = 0

    # Club-Liste: IMMER alle Clubs vom RaceNet-Account (nicht nur GRF_CLUBS) —
    # sowohl im normalen 10-Min-Cron als auch unter --full. Der Unterschied
    # zwischen den beiden Modi ist NICHT "wie viele Clubs", sondern "wie viele
    # Championships pro Club" (siehe force_full-Verzweigung weiter unten:
    # ALLE Championships vs. nur currentChampionship). GRF_CLUBS bleibt nur
    # als Fallback, falls der RaceNet-Call fehlschlägt.
    try:
        all_clubs = client.get_active_clubs()
        club_ids  = [str(c.get("clubID") or c.get("id","")) for c in all_clubs]
        club_ids  = [cid for cid in club_ids if cid]
        if not club_ids:
            club_ids = GRF_CLUBS
        log(f"Syncing {len(club_ids)} club(s) from RaceNet account")
    except Exception as ex:
        log(f"  ⚠ Could not load club list ({ex}), falling back to GRF_CLUBS")
        club_ids = GRF_CLUBS

    if standings_only:
        # Leichtgewichtiger Modus (Session 10): NUR championship_standings
        # für JEDE Championship jedes Clubs nachladen — kein
        # get_championship()-Call (der lädt teuer die komplette
        # Championship inkl. aller Events/Stages mit, den brauchen wir
        # hier gar nicht), kein Event-/Stage-/Result-Sync. Spart gegenüber
        # einem vollen --full-Lauf den kompletten, schweren Teil — für den
        # Fall, dass historische Championships nie ihre Standings bekommen
        # haben (z.B. weil sync_championship_standings() erst nachträglich
        # eingebaut wurde).
        for club_id in club_ids:
            log(f"\n🏆 Club {club_id} (standings only)...")
            try:
                champ_ids = client.get_all_championship_ids(club_id)
            except Exception as ex:
                log(f"  ❌ Could not load championship list: {ex}")
                continue

            if not champ_ids:
                log("  ℹ No championships found for this club.")
                continue

            log(f"  Found {len(champ_ids)} championship(s) — refreshing standings for each.")
            for champ_id in champ_ids:
                sync_championship_standings(db, client, club_id, champ_id, test=test_mode)
                time.sleep(0.3)

        elapsed = time.time() - t0
        log(f"\n✅ Standings-only sync complete in {elapsed:.1f}s")
        return

    # Multiclass: Partner-Clubs zuerst, Haupt-Club direkt danach mergen (s. unten)
    mc_main_clubs, mc_partner_clubs = set(), set()
    try:
        mc_main_clubs, mc_partner_clubs = _mc_club_roles(db)
    except Exception as ex:
        log(f"  ⚠ Multiclass roles failed: {ex}")
    club_ids = ([c for c in club_ids if c in mc_partner_clubs] +
                [c for c in club_ids if c not in mc_partner_clubs])
    mc_merged = set()

    for club_id in club_ids:
        log(f"\n🏁 Club {club_id}...")
        try:
            club = client.get_club(club_id)
        except Exception as ex:
            log(f"  ❌ Could not load club: {ex}")
            continue

        log(f"  {club.get('clubName', club_id)}")

        # Club-Namen in die clubs-Tabelle schreiben (für den Club-Filter im
        # ELO-Tab auf der Website — vorher gab es nirgends eine Zuordnung
        # club_id -> lesbarer Name, nur die rohe ID).
        club_name = club.get("clubName") or f"Club {club_id}"
        if not test_mode:
            try:
                db.upsert("clubs", {"club_id": club_id, "name": club_name}, on_conflict="club_id")
            except Exception as ex:
                log(f"  ⚠ Could not write club name: {ex}")

        if force_full:
            # Load every championship this club has ever run (current + historical),
            # not just currentChampionship. This is the actual fix for --full.
            try:
                champ_ids = client.get_all_championship_ids(club_id)
            except Exception as ex:
                log(f"  ❌ Could not load championship list: {ex}")
                continue

            if not champ_ids:
                log("  ℹ No championships found for this club.")
                continue

            log(f"  Found {len(champ_ids)} championship(s) for this club (full history).")

            for champ_id in champ_ids:
                try:
                    champ = client.get_championship(club_id, champ_id)
                except Exception as ex:
                    log(f"  ❌ Could not load championship {champ_id}: {ex}")
                    continue

                n = sync_championship(db, client, club_id, champ,
                                       test=test_mode, force_stage_reload=force_stages)
                total_synced += (n or 0)
                time.sleep(0.5)
        else:
            current = club.get("currentChampionship", {})
            if not current or not current.get("id"):
                log("  ℹ No active championship.")
                continue

            n = sync_championship(db, client, club_id, current,
                              test=test_mode, force_stage_reload=force_stages)
            total_synced += (n or 0)

        # Season-Nummern automatisch auffüllen (Session 10, Owner-Wunsch):
        # älteste Championship eines Clubs = Season 1, aufsteigend nach
        # start_date. Überschreibt NIE einen bereits gesetzten Wert (auch
        # nicht bei --full) — nur dort befüllt, wo season_number aktuell
        # NULL ist, damit ein manuell im Admin-Panel gesetzter Wert
        # garantiert erhalten bleibt.
        if not test_mode:
            try:
                _fill_season_numbers(db, club_id, log)
            except Exception as ex:
                log(f"  ⚠ Could not fill season numbers: {ex}")

        # Haupt-Club eines Multiclass-Paars: sofort mergen (Partner sind schon
        # synchronisiert), sonst zeigt die Website bis zum Ende des Gesamtlaufs
        # nur die Einzel-Club-Wertung.
        if club_id in mc_main_clubs and not test_mode:
            try:
                sync_multiclass(db, test=test_mode, only_club=club_id, merged_clubs=mc_merged)
            except Exception as ex:
                log(f"  ⚠ Multiclass merge failed: {ex}")

    # Multiclass: verknüpfte Championships (Partner-Clubs) zu einer Wertung
    # zusammenführen — NACH dem Sync aller Clubs, damit Haupt- und Partner-
    # Daten frisch sind (siehe sync_multiclass()).
    try:
        sync_multiclass(db, test=test_mode, remerge_all="--remerge" in sys.argv,
                        merged_clubs=mc_merged if not test_mode else None)
    except Exception as ex:
        log(f"  ⚠ Multiclass merge failed: {ex}")

    # Flags (Teamed): nach dem letzten Event einer Saison berechnen
    try:
        update_driver_flags(db, test=test_mode)
    except Exception as ex:
        log(f"  ⚠ Flags failed: {ex}")
    try:
        sync_time_mode(db, test=test_mode)
    except Exception as ex:
        log(f"  ⚠ Gesamtzeit failed: {ex}")

    print()
    print("=" * 60)
    print(f"  ✅ Done in {time.time() - t0:.1f}s")
    if test_mode:
        print("  ℹ TEST MODE — nothing written to Supabase")
    print("=" * 60)

    # Egress-Diagnose (Owner-Meldung, ~140MB/Tag trotz vorheriger Fixes):
    # Aufschlüsselung nach Tabelle für ALLE Lesezugriffe dieses grf_sync.py-
    # Laufs selbst (die separate Aufschlüsselung für /elo/update kommt weiter
    # unten mit dessen Response). Absteigend nach Bytes sortiert — die
    # Tabelle ganz oben ist der größte Verdächtige dieses Laufs.
    if db.read_log:
        by_table: dict = {}
        for table, nbytes, nrows in db.read_log:
            e = by_table.setdefault(table, {"bytes": 0, "rows": 0, "calls": 0})
            e["bytes"] += nbytes
            e["rows"]  += nrows
            e["calls"] += 1
        total_bytes = sum(e["bytes"] for e in by_table.values())
        print(f"  📊 grf_sync.py egress this run: {total_bytes/1024:.1f} KB total")
        for table, e in sorted(by_table.items(), key=lambda x: -x[1]["bytes"]):
            print(f"     {table}: {e['bytes']/1024:.1f} KB ({e['rows']} rows, {e['calls']} calls)")
        print("=" * 60)

    # ── ELO automatisch aktualisieren ──────────────────────────────────────
    # WICHTIG: läuft bei JEDEM Sync-Durchlauf, nicht nur wenn total_synced > 0.
    # Grund: die Inaktivitäts-Decay-Berechnung (4-Wochen-Frist) hängt vom
    # aktuellen Datum ab, nicht von neuen Ergebnissen. Wäre dieser Trigger an
    # total_synced > 0 gekoppelt, würde die Inaktivitäts-Neuberechnung in
    # Phasen ohne frische Resultate (zwischen Events/Saisons) komplett
    # einfrieren — Fahrer blieben dann unbegrenzt lange fälschlich "aktiv".
    #
    # club_ids ist bewusst NICHT mehr hardcoded auf GRF_CLUBS — die ELO läuft
    # automatisch für ALLE Clubs, die gerade am RaceNet-Account hängen (auch
    # neu dazugekommene, ohne Code-Änderung). force_reset bleibt False (Delta-
    # Update); der einmalige volle Rebuild läuft weiterhin manuell über Admin
    # (Checkbox "alle Clubs" + Force-Reset-Toggle, siehe elo/update im Admin-Tab).
    if not test_mode:
        # "Last synced"-Kachel im Frontend-Footer (Session 10) — reiner
        # Zeitstempel, wann der Sync zuletzt tatsächlich durchgelaufen ist.
        # Bewusst HIER (Datensync selbst fertig, bevor der ELO-Update-
        # Trigger unten läuft) statt danach — soll widerspiegeln, wann GRFs
        # eigene Daten zuletzt von RaceNet geholt wurden, nicht wann die
        # ELO-Neuberechnung fertig war.
        try:
            db.upsert("system_config",
                      {"key": "last_sync_at", "value": datetime.now(timezone.utc).isoformat()},
                      on_conflict="key")
        except Exception as ex:
            log(f"  ⚠ Could not write last_sync_at: {ex}")

    # Wiederverwendet dieselbe club_ids-Liste vom Sync-Loop oben (Zeile ~700) —
    # kein zweiter get_active_clubs()-Call nötig, RaceNet-Aufrufe sparen.
    if not test_mode:
        elo_club_ids = club_ids

        # Egress-Fix (Owner-Vorschlag): ELO-Update lief bisher bei JEDEM
        # 10-Minuten-Sync (144x/Tag) — für ein Hobby-Projekt unnötig oft,
        # zumal ELO ohnehin die am wenigsten "live-kritische" Funktion ist
        # (niemand erwartet, dass sich das eigene Rating innerhalb von
        # Minuten nach einem Rennen ändert). Jetzt: automatischer Trigger
        # nur noch 1x/Tag, geprüft über denselben system_config-Zeitstempel-
        # Ansatz wie schon bei last_sync_at/driver_stats_summary. Ergebnisse/
        # Zeiten selbst bleiben davon unberührt — die laufen weiterhin über
        # den normalen Sync alle 10 Minuten, nur die ELO-NEUBERECHNUNG
        # verzögert sich um bis zu 24h. Der manuelle "ELO Update"-Knopf im
        # Admin-Panel nutzt einen ANDEREN Code-Pfad (direkter Browser-Aufruf
        # von /elo/update) und ist von diesem Gate nicht betroffen — jederzeit
        # sofort auslösbar.
        already_today = False
        try:
            existing = db.select("system_config", "key=eq.last_elo_update_at&select=value")
            today_str = datetime.now(timezone.utc).date().isoformat()
            already_today = bool(existing) and str(existing[0].get("value", ""))[:10] == today_str
        except Exception as ex:
            log(f"  ⚠ Could not check last_elo_update_at: {ex}")

        if already_today:
            log("\n🔢 ELO/inactivity update already ran today — skipping automatic trigger.")
        else:
            log(f"\n🔢 Triggering ELO/inactivity update for {len(elo_club_ids)} club(s) "
                f"({total_synced} new event(s) this run)...")
            try:
                admin_api_url = os.environ.get("ADMIN_API_URL", "").rstrip("/")
                admin_api_pw  = os.environ.get("ADMIN_API_PASSWORD", "")
                if not admin_api_url:
                    log("  ⚠ ADMIN_API_URL not set — skipping ELO auto-update")
                else:
                    resp = requests.post(
                        f"{admin_api_url}/elo/update",
                        headers={"X-Admin-Password": admin_api_pw, "Content-Type": "application/json"},
                        json={"club_ids": elo_club_ids, "force_reset": False},
                        timeout=120,
                    )
                    if resp.ok:
                        data = resp.json()
                        log(f"  ✅ ELO updated: {data.get('drivers', '?')} drivers")
                        try:
                            db.upsert("system_config",
                                      {"key": "last_elo_update_at", "value": datetime.now(timezone.utc).isoformat()},
                                      on_conflict="key")
                        except Exception as ex:
                            log(f"  ⚠ Could not write last_elo_update_at: {ex}")
                        # Egress-Diagnose (Owner-Meldung, ~140MB/Tag): Aufschlüsselung
                        # aus der elo_update-Response mit ins Sync-Log übernehmen,
                        # damit alles an einer Stelle in den Railway-Logs steht.
                        by_table = data.get("egress_by_table") or {}
                        if by_table:
                            log(f"     📊 Egress this run: {data.get('egress_kb', '?')} KB total")
                            for table, e in sorted(by_table.items(), key=lambda x: -x[1]["kb"]):
                                log(f"        {table}: {e['kb']} KB ({e['rows']} rows, {e['calls']} calls)")
                    else:
                        log(f"  ❌ ELO update failed: HTTP {resp.status_code} — {resp.text[:200]}")
            except Exception as ex:
                log(f"  ❌ ELO update request failed: {ex}")


if __name__ == "__main__":
    main()

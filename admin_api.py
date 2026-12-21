"""
GRF Admin API — Railway Web Service
════════════════════════════════════════════════════════════════════════════════
Environment Variables (Railway):
  ADMIN_PASSWORD        → Admin-Passwort
  SUPABASE_URL          → https://ixuhhzdijvtlfdjtrnyi.supabase.co
  SUPABASE_SERVICE_KEY  → service_role key
  RACENET_REFRESH_TOKEN → RaceNet Refresh Token
  ALLOWED_ORIGIN        → https://deine-domain.vercel.app
════════════════════════════════════════════════════════════════════════════════
"""

import urllib.parse
import os, re, hmac, secrets, statistics, requests
from datetime import datetime, timezone
from flask import Flask, request, jsonify
from functools import wraps
from racenet_client import RacenetClient
from vehicle_classes_data import VEHICLE_CLASSES
# extract_dates/parse_date: dieselbe, bereits bewährte Parsing-Logik wie im
# laufenden Sync (grf_sync.py) — bewusst wiederverwendet statt hier separat
# neu implementiert, das war die Ursache für falsche/fehlende RaceNet-Felder
# (Datum, Location) im Admin-Championship-Import (Session X).
#
# NACHTRAG: "Klasse" (vehicle_class) NICHT über RaceNet automatisierbar —
# GRFs Klassen-Taxonomie (vehicle_classes_data.py) ist eine eigene, owner-
# gepflegte Zuordnung, die RaceNet nicht kennt. settings.get("vehicleClass")
# liefert dafür nichts Brauchbares (verifiziert: Feld existiert dort nicht
# in nutzbarer Form). Klasse bleibt bewusst manuelle Admin-Auswahl.
from grf_sync import extract_dates, parse_date
from scoring_modes import SCORING_MODES, STANDARD as STANDARD_SCORING, valid_mode as valid_scoring_mode

app = Flask(__name__)


def _err_detail(e):
    """
    requests' raise_for_status() nur "400 Client Error: Bad Request for url: ..."
    zurueckgibt — die eigentliche PostgREST-Fehlermeldung (z.B. welche Spalte
    fehlt oder welcher Constraint verletzt wurde) steht im Response-Body, den
    str(e) nicht zeigt. Dieser Helper holt den echten Body raus, falls vorhanden.
    Gibt IMMER einen String zurueck (nicht ein dict) — sonst zeigt das Frontend
    nur "[object Object]" an, da jsonify(error=dict) dort als Objekt ankommt.
    """
    resp = getattr(e, "response", None)
    if resp is not None:
        try:
            body = resp.json()
            # PostgREST-Fehler haben fast immer ein "message"-Feld — das ist
            # der eigentlich lesbare Teil, details/hint/code nur als Zusatz.
            if isinstance(body, dict) and body.get("message"):
                extra = f" ({body['details']})" if body.get("details") else ""
                return f"{body['message']}{extra}"
            return str(body)
        except Exception:
            return resp.text
    return str(e)


ADMIN_PASSWORD   = os.environ.get("ADMIN_PASSWORD", "")
SUPABASE_URL     = os.environ.get("SUPABASE_URL", "")
SUPABASE_SVC_KEY = os.environ.get("SUPABASE_SERVICE_KEY", "")
ALLOWED_ORIGIN   = os.environ.get("ALLOWED_ORIGIN", "*")

# Egress-Diagnose (s. sb_get() unten) — pro elo_update()-Aufruf zurückgesetzt.
_read_log: list = []

SB = {
    "apikey":        SUPABASE_SVC_KEY,
    "Authorization": f"Bearer {SUPABASE_SVC_KEY}",
    "Content-Type":  "application/json",
    "Prefer":        "return=representation",
}

# ── CORS ─────────────────────────────────────────────────────────────────────

@app.after_request
def cors(r):
    r.headers["Access-Control-Allow-Origin"]  = ALLOWED_ORIGIN
    r.headers["Access-Control-Allow-Methods"] = "GET,POST,DELETE,PATCH,OPTIONS"
    r.headers["Access-Control-Allow-Headers"] = "Content-Type,X-Admin-Password"
    return r

@app.route("/", defaults={"path": ""}, methods=["OPTIONS"])
@app.route("/<path:path>",             methods=["OPTIONS"])
def preflight(path): return jsonify({})

# ── AUTH ─────────────────────────────────────────────────────────────────────

def auth(f):
    @wraps(f)
    def inner(*a, **kw):
        if not ADMIN_PASSWORD:
            return jsonify({"error": "ADMIN_PASSWORD not set"}), 500
        pw = request.headers.get("X-Admin-Password") or (request.json or {}).get("password","")
        # hmac.compare_digest() statt != — konstante Vergleichszeit, verhindert
        # Timing-Angriffe auf das Admin-Passwort (Zeichen-für-Zeichen-Ableitung
        # über Antwortzeit-Unterschiede bei frühem Abbruch von !=).
        if not hmac.compare_digest(pw, ADMIN_PASSWORD):
            return jsonify({"error": "Unauthorized"}), 401
        return f(*a, **kw)
    return inner

# ── SUPABASE HELPERS ──────────────────────────────────────────────────────────

# IDs, die vor dem Einbau in einen PostgREST-Filter-String (f"id=eq.{value}")
# geprüft werden müssen — verhindert Filter-Injection über Sonderzeichen wie
# &, =, ,, (), Leerzeichen, Anführungszeichen, die PostgREST's Query-Syntax
# manipulieren könnten (z.B. zusätzliche Filter-Parameter einschleusen und so
# den Scope eines DELETE/PATCH unbeabsichtigt über die eine gemeinte Zeile
# hinaus ausweiten). Deckt die realen ID-Formate im Schema ab: kurze
# alphanumerische Strings wie "3uQ7Za9R6C4NL9oGk", UUIDs, numerische IDs.
_ID_RE = re.compile(r'^[A-Za-z0-9_-]{1,64}$')


def valid_id(value) -> bool:
    return isinstance(value, str) and bool(_ID_RE.match(value))


def sb_get(table, qs=""):
    r = requests.get(f"{SUPABASE_URL}/rest/v1/{table}?{qs}", headers=SB, timeout=10)
    r.raise_for_status()
    data = r.json()
    # Egress-Diagnose (Owner-Meldung, ~140MB/Tag trotz vorheriger Fixes):
    # zeichnet jeden Lesezugriff auf, damit elo_update() am Ende eine echte
    # Aufschlüsselung nach Tabelle zurückgeben kann — Messwerte statt
    # Schätzung. _read_log wird pro elo_update()-Aufruf zurückgesetzt (s.
    # dort), sammelt sich also nicht über die Lebensdauer des Prozesses an.
    _read_log.append((table, len(r.content), len(data) if isinstance(data, list) else 1))
    return data

def sb_get_all(table, qs="", page_size=1000):
    """
    Wie sb_get(), aber holt ALLE Zeilen via limit/offset-Pagination.
    Supabase/PostgREST kappt unpaginierte Reads still auf 1000 Zeilen — kein
    Fehler, keine Warnung, einfach weniger Daten. (Bug-Klasse aus dem Briefing,
    Known Issue #5 — dies ist der Fall, der den drivers-Namens-Match in
    elo_update() bei 2219 Fahrern kaputt gemacht hat: alles jenseits der ersten
    ~1000 gelesenen Namen wurde als "unmatched" verworfen und nie geschrieben.)

    Erzwingt eine stabile Sortierung (order=id.asc), falls der Aufrufer keine
    eigene angibt — ohne deterministische Order sind aufeinanderfolgende
    limit/offset-Seiten nicht garantiert überlappungsfrei.
    """
    if "order=" not in qs:
        sep = "&" if qs else ""
        qs = f"{qs}{sep}order=id.asc"

    all_rows = []
    offset = 0
    while True:
        sep = "&" if qs else ""
        page_qs = f"{qs}{sep}limit={page_size}&offset={offset}"
        page = sb_get(table, page_qs)
        if not page:
            break
        all_rows.extend(page)
        if len(page) < page_size:
            break
        offset += page_size
    return all_rows

def sb_post(table, data):
    r = requests.post(f"{SUPABASE_URL}/rest/v1/{table}", headers=SB, json=data, timeout=10)
    if not r.ok:
        print(f"[sb_post ERROR] {table} → HTTP {r.status_code}: {r.text}")
    r.raise_for_status(); return r.json()

def sb_patch(table, qs, data):
    h = {**SB, "Prefer": "return=minimal"}
    r = requests.patch(f"{SUPABASE_URL}/rest/v1/{table}?{qs}", headers=h, json=data, timeout=10)
    if not r.ok:
        print(f"[sb_patch ERROR] {table}?{qs} → HTTP {r.status_code}: {r.text}")
    r.raise_for_status()

def sb_upsert_all(table, rows, on_conflict, chunk_size=500):
    """
    Bulk-Upsert statt N sequenzieller sb_patch()-Calls — EIN POST pro Chunk
    (Prefer: resolution=merge-duplicates → nur die mitgeschickten Spalten
    werden überschrieben, alle anderen bleiben unangetastet, exakt wie beim
    bisherigen sb_patch() pro Zeile).

    Grund: die alte for-Schleife mit einem sb_patch() pro Fahrer war bei
    ~1000 durch den Pagination-Cap "unmatched" Fahrern unbemerkt schnell
    genug — seit dem Pagination-Fix werden korrekt alle ~2219 Fahrer
    geschrieben, was die 43s auf mehrere hundert Sekunden (Cron: 14min statt
    ~90s) hochgetrieben hat. Das ist der dazugehörige Performance-Fix
    (im Briefing als "Fix direction: batch/bulk-upsert" vorgemerkt).

    rows: Liste von dicts, JEDES muss die on_conflict-Spalte enthalten
          (hier: "name"), sonst kann Supabase nicht matchen.
    """
    if not rows:
        return
    h = {**SB, "Prefer": "resolution=merge-duplicates,return=minimal"}
    for i in range(0, len(rows), chunk_size):
        chunk = rows[i:i + chunk_size]
        r = requests.post(
            f"{SUPABASE_URL}/rest/v1/{table}?on_conflict={on_conflict}",
            headers=h, json=chunk, timeout=30,
        )
        if not r.ok:
            print(f"[sb_upsert_all ERROR] {table} chunk {i}-{i+len(chunk)} → "
                  f"HTTP {r.status_code}: {r.text}")
        r.raise_for_status()

def sb_delete(table, qs):
    h = {**SB, "Prefer": "return=minimal"}
    r = requests.delete(f"{SUPABASE_URL}/rest/v1/{table}?{qs}", headers=h, timeout=10)
    r.raise_for_status()

# ── HEALTH ────────────────────────────────────────────────────────────────────

@app.route("/health")
@auth
def health(): return jsonify({"status": "ok"})


# ── Page-View-Zähler ─────────────────────────────────────────────────────────
# BEWUSST OHNE @auth — das ist die einzige öffentliche, unauthentifizierte
# Route in diesem File. Rechtfertigung: die einzige mögliche "Aktion" ist,
# einen kosmetischen Zähler um genau 1 zu erhöhen — keine Nutzerdaten, keine
# Championship-Daten, kein anderes Feld betroffen. Selbst absichtlicher
# Missbrauch (Skript das den Endpoint spammt) hat keine schädlichere Folge
# als eine unrealistisch hohe Zahl auf der Startseite, kein echtes Risiko.
@app.route("/stats/last-sync", methods=["GET"])
def stats_last_sync():
    """
    Öffentlicher, unauthentifizierter Endpoint für die "Last synced"-Kachel
    im Frontend-Footer — analog zu /stats/pageview oben. Bewusst über einen
    Backend-Endpoint statt eines direkten Frontend-sb()-Aufrufs: system_config
    war nie für Lesezugriff über den Anon-Key gedacht (nur Server-seitig via
    Service-Role-Key), ein direkter Frontend-Zugriff würde an RLS scheitern.
    Reine Lesezugriff auf einen Zeitstempel, kein Sicherheitsrisiko.
    """
    try:
        rows = sb_get("system_config", "key=eq.last_sync_at&select=value")
        return jsonify({"last_sync_at": rows[0]["value"] if rows else None})
    except Exception as e:
        return jsonify({"error": _err_detail(e)}), 500


@app.route("/stats/pageview", methods=["POST"])
def stats_pageview():
    """
    system_config ist eine Key-Value-Tabelle (Spalten: key, value — siehe
    racenet_client.py's Refresh-Token-Handling, nicht {id, page_views} wie
    fälschlich zuerst angenommen). Zähler lebt daher als eigene Zeile
    {key: "page_views", value: "<Zahl als Text>"}, gleiches Upsert-Muster
    wie _supabase_save_refresh_token().
    """
    try:
        rows = sb_get("system_config", "key=eq.page_views&select=value")
        current = int(rows[0]["value"]) if rows and rows[0].get("value") else 0
        new_count = current + 1
        r = requests.post(
            f"{SUPABASE_URL}/rest/v1/system_config",
            headers={
                "apikey":        SUPABASE_SVC_KEY,
                "Authorization": f"Bearer {SUPABASE_SVC_KEY}",
                "Content-Type":  "application/json",
                "Prefer":        "resolution=merge-duplicates",
            },
            json={"key": "page_views", "value": str(new_count)},
            timeout=5,
        )
        if not r.ok:
            print(f"[stats_pageview ERROR] {r.status_code}: {r.text}")
            r.raise_for_status()
        return jsonify({"page_views": new_count})
    except Exception as e:
        return jsonify({"error": _err_detail(e)}), 500

# ══════════════════════════════════════════════════════════════════════════════
#  STAGE COMMENTS ("Stage-End Interview") — Session 10
#
#  /comments/submit und /comments/discord-post sind bewusst OHNE @auth — das
#  sind die einzigen zwei Endpunkte hier, die normale Website-Besucher direkt
#  aufrufen sollen, ohne das Admin-Passwort zu kennen. Identitätsschutz läuft
#  stattdessen über einen separaten, pro Fahrer vergebenen 4-stelligen PIN
#  (driver_pins-Tabelle) — kein echtes Login, aber verhindert spontanes
#  Kommentieren unter fremdem Namen. PINs werden AUSSCHLIESSLICH vom Admin
#  vergeben (kein Self-Signup, s. /admin/pins/generate) — bewusste
#  Owner-Entscheidung, um Missbrauch von vornherein auszuschließen statt ihn
#  nur nachträglich zu moderieren.
#
#  driver_pins ist NICHT über den anon-Key erreichbar (kein RLS-Grant in der
#  SQL-Datei) — nur der Service-Role-Key hier im Backend kann die Tabelle
#  lesen/schreiben. PINs liegen bewusst im Klartext (kleine Community, ~20
#  Nutzer, Owner-Entscheidung) — die eigentliche Absicherung ist, dass die
#  Tabelle serverseitig abgeschottet ist, nicht die Verschlüsselung des PINs.
# ══════════════════════════════════════════════════════════════════════════════

def _resolve_club_id_for_event(event_id: str):
    """event_id → events.championship_id → championships.club_id. Gibt None
    zurück, falls irgendwo in der Kette nichts gefunden wird."""
    ev_rows = sb_get("events", f"id=eq.{requests.utils.quote(event_id)}&select=championship_id&limit=1")
    if not ev_rows or not ev_rows[0].get("championship_id"):
        return None
    champ_id = ev_rows[0]["championship_id"]
    champ_rows = sb_get("championships", f"id=eq.{requests.utils.quote(champ_id)}&select=club_id&limit=1")
    if not champ_rows:
        return None
    return champ_rows[0].get("club_id")


def _get_webhook_for_club(club_id) -> str:
    """
    Club-spezifischer Discord-Webhook aus club_discord_webhooks — fällt,
    falls für diesen Club (noch) keiner konfiguriert ist, auf die globale
    DISCORD_WEBHOOK_URL-Umgebungsvariable zurück (falls gesetzt). So
    funktioniert Discord-Posten für neue Clubs schon "irgendwie" (in den
    Standard-Kanal), bis jemand explizit einen eigenen Kanal einträgt.
    """
    if club_id:
        rows = sb_get("club_discord_webhooks", f"club_id=eq.{requests.utils.quote(str(club_id))}&select=webhook_url&limit=1")
        if rows and rows[0].get("webhook_url"):
            return rows[0]["webhook_url"]
    return os.environ.get("DISCORD_WEBHOOK_URL", "")


def _check_pin(driver_name: str, pin: str):
    """
    Prüft PIN gegen driver_pins — case-insensitiv beim Namen (ilike statt
    eq), da der Name jetzt auch frei getippt werden kann (Event-basierter
    Interview-Einstieg, s. Session 10 Folgeänderung) und nicht mehr
    garantiert exakt aus einer angeklickten Ergebniszeile stammt.
    hmac.compare_digest() für den PIN-Vergleich selbst (wie beim Admin-
    Passwort) — verhindert Timing-Angriffe.

    Gibt bei Erfolg den KANONISCH gespeicherten driver_name zurück (nicht
    das, was der Aufrufer übergeben hat) — wichtig, damit stage_comments
    immer mit derselben Schreibweise wie überall sonst auf der Seite
    gespeichert wird. Bei Misserfolg None.
    """
    rows = sb_get("driver_pins", f"driver_name=ilike.{requests.utils.quote(driver_name)}&select=driver_name,pin&limit=1")
    if not rows:
        return None
    stored_pin = str(rows[0].get("pin", ""))
    if not hmac.compare_digest(str(pin), stored_pin):
        return None
    return rows[0]["driver_name"]


@app.route("/comments/whoami", methods=["POST"])
def comments_whoami():
    """
    Löst allein aus dem PIN den zugehörigen Fahrernamen auf (Session 10
    Folgeänderung: Identität läuft jetzt ausschließlich über den PIN,
    kein separates Namensfeld mehr im Frontend nötig — PIN ist über
    admin_pins_generate() garantiert eindeutig). Bei Mehrdeutigkeit
    (theoretisch nur für PINs möglich, die VOR der Eindeutigkeits-
    Erzwingung vergeben wurden) wird bewusst ein Fehler zurückgegeben,
    statt irgendeinen der Treffer zu raten.
    """
    try:
        body = request.json or {}
        pin  = str(body.get("pin") or "").strip()
        if not pin:
            return jsonify({"error": "PIN required"}), 400

        rows = sb_get("driver_pins", f"pin=eq.{requests.utils.quote(pin)}&select=driver_name")
        if not rows:
            return jsonify({"error": "PIN not recognized"}), 404
        if len(rows) > 1:
            return jsonify({"error": "This PIN matches more than one driver — ask zephyr for a fresh PIN"}), 409
        return jsonify({"driver_name": rows[0]["driver_name"]})
    except Exception as e:
        return jsonify({"error": _err_detail(e)}), 500


@app.route("/comments/submit", methods=["POST"])
def comments_submit():
    """
    Legt einen Stage-Kommentar an oder überschreibt den bestehenden — gleicher
    Fahrer + gleiches Event + gleiche Stage = derselbe Kommentar (editierbar,
    kein Duplikat). Erfordert einen gültigen, vom Admin vergebenen PIN.
    """
    try:
        body         = request.json or {}
        driver_name  = (body.get("driver_name") or "").strip()
        pin          = str(body.get("pin") or "").strip()
        event_id     = (body.get("event_id") or "").strip()
        stage_id     = (body.get("stage_id") or "").strip()
        comment_text = (body.get("comment_text") or "").strip()

        is_final     = bool(body.get("final"))   # "Rally Summary" = pro Event statt pro Stage
        # comment_text darf leer sein = Kommentar löschen
        if not all([driver_name, pin, event_id]) or (not is_final and not stage_id):
            return jsonify({"error": "Missing required field"}), 400
        if len(comment_text) > 2000:
            return jsonify({"error": "Comment too long (max 2000 characters)"}), 400
        canonical_name = _check_pin(driver_name, pin)
        if not canonical_name:
            return jsonify({"error": "Invalid PIN"}), 401
        driver_name = canonical_name  # kanonische Schreibweise, nicht die getippte

        if is_final:
            if not comment_text:
                sb_delete("event_comments",
                          f"event_id=eq.{requests.utils.quote(event_id, safe='')}"
                          f"&driver_name=eq.{requests.utils.quote(driver_name, safe='')}")
                return jsonify({"ok": True, "deleted": True})
            r = requests.post(
                f"{SUPABASE_URL}/rest/v1/event_comments?on_conflict=event_id,driver_name",
                headers={**SB, "Prefer": "resolution=merge-duplicates,return=minimal"},
                json={"event_id": event_id, "driver_name": driver_name,
                      "comment_text": comment_text,
                      "updated_at": datetime.now(timezone.utc).isoformat()},
                timeout=10,
            )
            if not r.ok:
                print(f"[comments_submit final ERROR] HTTP {r.status_code}: {r.text}")
            r.raise_for_status()
            return jsonify({"ok": True})

        if not comment_text:
            sb_delete("stage_comments",
                      f"event_id=eq.{requests.utils.quote(event_id, safe='')}&stage_id=eq.{requests.utils.quote(stage_id, safe='')}"
                      f"&driver_name=eq.{requests.utils.quote(driver_name, safe='')}")
            return jsonify({"ok": True, "deleted": True})

        r = requests.post(
            f"{SUPABASE_URL}/rest/v1/stage_comments?on_conflict=event_id,stage_id,driver_name",
            headers={**SB, "Prefer": "resolution=merge-duplicates,return=minimal"},
            json={
                "event_id":     event_id,
                "stage_id":     stage_id,
                "driver_name":  driver_name,
                "comment_text": comment_text,
                "updated_at":   datetime.now(timezone.utc).isoformat(),
            },
            timeout=10,
        )
        if not r.ok:
            print(f"[comments_submit ERROR] HTTP {r.status_code}: {r.text}")
        r.raise_for_status()
        return jsonify({"ok": True})
    except Exception as e:
        return jsonify({"error": _err_detail(e)}), 500


@app.route("/comments/discord-post", methods=["POST"])
def comments_discord_post():
    """
    Postet alle Kommentare eines Fahrers zu einem Event als fertig formatierte
    Nachricht an den Discord-Webhook. DISCORD_WEBHOOK_URL ist eine reine
    Railway-Umgebungsvariable — steht nie im Code, nie in Supabase.
    """
    try:
        body        = request.json or {}
        driver_name = (body.get("driver_name") or "").strip()
        pin         = str(body.get("pin") or "").strip()
        event_id    = (body.get("event_id") or "").strip()

        if not all([driver_name, pin, event_id]):
            return jsonify({"error": "Missing required field"}), 400
        canonical_name = _check_pin(driver_name, pin)
        if not canonical_name:
            return jsonify({"error": "Invalid PIN"}), 401
        driver_name = canonical_name  # kanonische Schreibweise, nicht die getippte

        club_id     = _resolve_club_id_for_event(event_id)
        webhook_url = _get_webhook_for_club(club_id)
        if not webhook_url:
            return jsonify({"error": "No Discord webhook configured for this club yet — ask an admin to set one up."}), 500

        event_rows = sb_get("events", f"id=eq.{requests.utils.quote(event_id)}&select=location,name&limit=1")
        event_name = "Event"
        if event_rows:
            event_name = event_rows[0].get("location") or event_rows[0].get("name") or "Event"

        comments = sb_get(
            "stage_comments",
            f"event_id=eq.{requests.utils.quote(event_id)}"
            f"&driver_name=eq.{requests.utils.quote(driver_name)}"
            f"&select=stage_id,comment_text"
        )
        try:
            final_rows = sb_get(
                "event_comments",
                f"event_id=eq.{requests.utils.quote(event_id)}"
                f"&driver_name=eq.{requests.utils.quote(driver_name)}"
                f"&select=comment_text&limit=1")
        except Exception as fe:   # Tabelle evtl. noch nicht angelegt
            print(f"[discord-post] event_comments nicht lesbar: {fe}")
            final_rows = []
        final_text = final_rows[0]["comment_text"] if final_rows else ""
        if not comments and not final_text:
            return jsonify({"error": "No comments found for this driver/event"}), 400

        stage_ids   = [c["stage_id"] for c in comments if c.get("stage_id")]
        stage_qs    = ",".join(requests.utils.quote(s) for s in stage_ids)
        stages_rows = sb_get("stages", f"id=in.({stage_qs})&select=id,name,stage_number") if stage_ids else []
        stage_lookup = {s["id"]: s for s in stages_rows}

        def _stage_num(c):
            return stage_lookup.get(c["stage_id"], {}).get("stage_number", 0) or 0

        lines = [f"🎙️ **Stage Interview — {driver_name}**", f"_{event_name}_", ""]
        for c in sorted(comments, key=_stage_num):
            stage = stage_lookup.get(c["stage_id"], {})
            stage_label = stage.get("name") or f"SS{stage.get('stage_number', '?')}"
            lines.append(f"**{stage_label}:** {c['comment_text']}")
        if final_text:
            if comments:
                lines.append("")
            lines.append(f"**Rally Summary:** {final_text}")
        message = "\n".join(lines)

        r = requests.post(webhook_url, json={"content": message}, timeout=10)
        if not r.ok:
            print(f"[comments_discord_post ERROR] HTTP {r.status_code}: {r.text}")
        r.raise_for_status()
        return jsonify({"ok": True})
    except Exception as e:
        return jsonify({"error": _err_detail(e)}), 500


def _resolve_canonical_driver_name(name: str) -> str:
    """
    Findet die korrekte Groß-/Kleinschreibung eines Fahrernamens aus der
    kanonischen `drivers`-Tabelle (dieselbe Namensbasis wie ELO/Standings/
    event_results) — case-insensites Exakt-Match. Wichtig, damit ein PIN
    z.B. für "alice" tatsächlich unter "Alice" gespeichert wird (dem
    RaceNet-echten Namen), sonst würde die spätere Kommentar-Prüfung
    (_check_pin, case-sensitiver Vergleich) den PIN nie finden. Falls kein
    Treffer existiert (z.B. Fahrer hat noch keine Events gefahren), wird
    der eingegebene Name unverändert zurückgegeben.
    """
    try:
        rows = sb_get("drivers", f"name=ilike.{requests.utils.quote(name)}&select=name&limit=1")
        if rows:
            return rows[0]["name"]
    except Exception:
        pass
    return name


@app.route("/admin/pins/generate", methods=["POST"])
@auth
def admin_pins_generate():
    """
    Erzeugt (oder ersetzt) den PIN für einen Fahrer und gibt ihn im Klartext
    zurück, damit der Admin ihn manuell weitergeben kann (z.B. per Discord-
    DM). Ersetzt einen evtl. schon bestehenden PIN vollständig — dient auch
    als "PIN vergessen"-Reset, kein separater Reset-Endpoint nötig.

    PIN wird über ALLE Fahrer hinweg eindeutig erzwungen (Session 10
    Folgeänderung): die Interview-Identität läuft jetzt ausschließlich über
    den PIN selbst (kein Namensfeld mehr im Frontend), daher MUSS
    Eindeutigkeit garantiert sein, nicht nur wahrscheinlich.
    """
    try:
        body        = request.json or {}
        driver_name = (body.get("driver_name") or "").strip()
        if not driver_name:
            return jsonify({"error": "driver_name required"}), 400

        driver_name = _resolve_canonical_driver_name(driver_name)

        existing_pins = {r.get("pin") for r in sb_get_all("driver_pins", "select=pin&order=driver_name.asc")}
        pin = f"{secrets.randbelow(10000):04d}"
        attempts = 0
        while pin in existing_pins and attempts < 50:
            pin = f"{secrets.randbelow(10000):04d}"
            attempts += 1

        r = requests.post(
            f"{SUPABASE_URL}/rest/v1/driver_pins?on_conflict=driver_name",
            headers={**SB, "Prefer": "resolution=merge-duplicates,return=minimal"},
            json={"driver_name": driver_name, "pin": pin},
            timeout=10,
        )
        if not r.ok:
            print(f"[admin_pins_generate ERROR] HTTP {r.status_code}: {r.text}")
        r.raise_for_status()
        return jsonify({"driver_name": driver_name, "pin": pin})
    except Exception as e:
        return jsonify({"error": _err_detail(e)}), 500


@app.route("/admin/pins/<driver_name>", methods=["GET"])
@auth
def admin_pins_get(driver_name):
    """Zeigt den aktuell hinterlegten PIN eines Fahrers — fürs erneute
    Weitergeben, ohne extra einen neuen generieren (und damit den alten
    ungültig machen) zu müssen. ilike statt eq: verzeiht abweichende
    Groß-/Kleinschreibung beim Nachschlagen."""
    try:
        rows = sb_get("driver_pins", f"driver_name=ilike.{requests.utils.quote(driver_name)}&select=driver_name,pin&limit=1")
        if not rows:
            return jsonify({"error": "No PIN set for this driver"}), 404
        return jsonify(rows[0])
    except Exception as e:
        return jsonify({"error": _err_detail(e)}), 500


@app.route("/admin/pins", methods=["GET"])
@auth
def admin_pins_list():
    """Listet ALLE Fahrer mit bereits vergebenem PIN (Klartext) — schneller
    Überblick, wer schon registriert ist, ohne einzeln nachschlagen zu
    müssen."""
    try:
        rows = sb_get_all("driver_pins", "select=driver_name,pin&order=driver_name.asc")
        return jsonify(rows)
    except Exception as e:
        return jsonify({"error": _err_detail(e)}), 500


@app.route("/admin/pins/<driver_name>", methods=["DELETE"])
@auth
def admin_pins_delete(driver_name):
    """Entfernt den PIN eines Fahrers vollständig (z.B. bei versehentlich
    falsch angelegtem Eintrag). Betrifft NUR den PIN selbst — bereits
    gespeicherte stage_comments dieses Fahrers bleiben davon komplett
    unberührt (s. driver_pins vs. stage_comments: völlig getrennte
    Tabellen, der PIN wird nirgends mit einem Kommentar verknüpft
    gespeichert)."""
    try:
        sb_delete("driver_pins", f"driver_name=eq.{requests.utils.quote(driver_name)}")
        return jsonify({"ok": True})
    except Exception as e:
        return jsonify({"error": _err_detail(e)}), 500


@app.route("/admin/clubs/narrative", methods=["POST"])
@auth
def admin_clubs_set_narrative():
    """
    Setzt (oder löscht, bei leerem Text) das club-eigene, von der aktuellen
    Championship unabhängige Beschreibungs-Narrativ. Wird im Hero als
    Fallback verwendet, wenn die gerade aktive Championship selbst kein
    narrative gesetzt hat.
    """
    try:
        body      = request.json or {}
        club_id   = (body.get("club_id") or "").strip()
        narrative = (body.get("narrative") or "").strip()
        if not club_id:
            return jsonify({"error": "club_id required"}), 400

        r = requests.patch(
            f"{SUPABASE_URL}/rest/v1/clubs?club_id=eq.{requests.utils.quote(club_id)}",
            headers={**SB, "Prefer": "return=minimal"},
            json={"narrative": narrative},
            timeout=10,
        )
        if not r.ok:
            print(f"[admin_clubs_set_narrative ERROR] HTTP {r.status_code}: {r.text}")
        r.raise_for_status()
        return jsonify({"ok": True})
    except Exception as e:
        return jsonify({"error": _err_detail(e)}), 500


@app.route("/admin/webhooks", methods=["GET"])
@auth
def admin_webhooks_list():
    """Listet alle aktuell konfigurierten Club-Webhooks — fürs Admin-Panel."""
    try:
        rows = sb_get_all("club_discord_webhooks", "select=*&order=club_id.asc")
        return jsonify(rows)
    except Exception as e:
        return jsonify({"error": _err_detail(e)}), 500


@app.route("/admin/webhooks/set", methods=["POST"])
@auth
def admin_webhooks_set():
    """Setzt (oder ersetzt) den Discord-Webhook für einen bestimmten Club."""
    try:
        body        = request.json or {}
        club_id     = (body.get("club_id") or "").strip()
        webhook_url = (body.get("webhook_url") or "").strip()
        if not club_id or not webhook_url:
            return jsonify({"error": "club_id and webhook_url required"}), 400
        if not (webhook_url.startswith("https://discord.com/api/webhooks/")
                or webhook_url.startswith("https://discordapp.com/api/webhooks/")):
            return jsonify({"error": "That doesn't look like a Discord webhook URL"}), 400

        r = requests.post(
            f"{SUPABASE_URL}/rest/v1/club_discord_webhooks?on_conflict=club_id",
            headers={**SB, "Prefer": "resolution=merge-duplicates,return=minimal"},
            json={"club_id": club_id, "webhook_url": webhook_url},
            timeout=10,
        )
        if not r.ok:
            print(f"[admin_webhooks_set ERROR] HTTP {r.status_code}: {r.text}")
        r.raise_for_status()
        return jsonify({"ok": True})
    except Exception as e:
        return jsonify({"error": _err_detail(e)}), 500


@app.route("/admin/webhooks/<club_id>", methods=["DELETE"])
@auth
def admin_webhooks_delete(club_id):
    """Entfernt die Club-spezifische Webhook-Konfiguration — fällt danach
    wieder auf die globale DISCORD_WEBHOOK_URL zurück (falls gesetzt)."""
    try:
        sb_delete("club_discord_webhooks", f"club_id=eq.{requests.utils.quote(club_id)}")
        return jsonify({"ok": True})
    except Exception as e:
        return jsonify({"error": _err_detail(e)}), 500


@app.route("/admin/comments", methods=["GET"])
@auth
def admin_comments_list():
    """Listet alle Kommentare (neueste zuerst) für die Moderations-Ansicht im
    Admin-Panel — z.B. um einen unter fremdem Namen geposteten Kommentar zu
    finden und zu löschen."""
    try:
        rows = sb_get_all("stage_comments", "select=*&order=created_at.desc")
        return jsonify(rows)
    except Exception as e:
        return jsonify({"error": _err_detail(e)}), 500


@app.route("/admin/comments/<comment_id>", methods=["DELETE"])
@auth
def admin_comments_delete(comment_id):
    """Löscht einen einzelnen Kommentar (Missbrauch: Fake-Kommentar unter
    fremdem Namen, unangemessener Inhalt o.ä.)."""
    try:
        if not valid_id(comment_id):
            return jsonify({"error": "Invalid comment id"}), 400
        sb_delete("stage_comments", f"id=eq.{comment_id}")
        return jsonify({"ok": True})
    except Exception as e:
        return jsonify({"error": _err_detail(e)}), 500

# ══════════════════════════════════════════════════════════════════════════════
#  CR CALCULATION — exakt portiert aus points_auto_fixed_28.py
# ══════════════════════════════════════════════════════════════════════════════

def _parse_time_ms(time_str: str):
    """Parst RaceNet Zeitstring → Millisekunden. Format: '00:04:28.7960000'"""
    if not time_str: return None
    try:
        t = time_str.strip()
        parts = t.split(":")
        if len(parts) == 3:
            secs = int(parts[0])*3600 + int(parts[1])*60 + float(parts[2])
        elif len(parts) == 2:
            secs = int(parts[0])*60 + float(parts[1])
        else:
            secs = float(t)
        return int(secs * 1000)
    except Exception:
        return None

def _is_dnf_ms(ms, all_ms=None):
    """
    DNF-Erkennung — exakt wie is_dnf_time() in points_auto_fixed_28.py.
    Racenet DNF-Zeiten: exakt ganzzahlig in Sekunden, Vielfaches von 60, mind. 4 Minuten,
    und deutlich über dem Feld (>30% über Median wenn andere Zeiten bekannt).
    """
    if ms is None: return False
    secs = ms / 1000
    # Muss exakt ganzzahlig sein (keine Millisekunden)
    if abs(secs - round(secs)) > 0.01: return False
    secs_int = round(secs)
    # Muss Vielfaches von 60 (ganze Minuten)
    if secs_int % 60 != 0: return False
    # Mindestens 4 Minuten
    if secs_int < 240: return False
    # Wenn andere Zeiten bekannt: >30% über Median
    if all_ms:
        valid = [t for t in all_ms if t and abs(t/1000 - round(t/1000)) > 0.01]
        if valid:
            med = statistics.median(valid)
            if ms < med * 1.3: return False
    return True

def _compute_stage_factors(entries: list, top_pct: float, min_n: int, min_rank: int = 1):
    """
    Pro-Stage-Normalisierung — 1:1 aus points_auto_fixed_28.py portiert.

    Für JEDE Strecke einzeln: pro Auto wird dessen EIGENE Top-top_pct%-Zeit
    als Referenz genommen (nicht eine globale Cutoff-Zeit über alle Autos
    gemischt — das gleicht unterschiedliche Stichprobengrößen pro Auto aus).
    Das schnellste Auto AUF DIESER STRECKE bekommt Faktor 1.0, alle anderen
    einen Wert >= 1.0 relativ dazu. Diese Pro-Stage-Normalisierung ist nötig,
    bevor mehrere Strecken (mit völlig unterschiedlichen absoluten Zeiten)
    überhaupt miteinander verglichen werden dürfen.

    min_rank (Standard 1 = altes Verhalten): Die Referenz liegt nie weiter
    vorn als dieser Rang der EIGENEN sortierten Zeiten des Autos, auch wenn
    top_pct/100*N kleiner wäre. Fängt Autos mit wenig Einträgen ab, deren
    Referenz sonst die Bestzeit eines einzelnen Fahrers wäre (DLC, unbeliebte
    Autos); bei vielen Einträgen ändert sich nichts.

    Gibt (factors_by_car, n_total, n_by_car) zurück, oder (None, 0, {}) wenn
    die Stage übersprungen werden muss (zu wenig Autos / min_n pro Stage nicht
    erreicht). Im Skip-Fall enthält das dritte Element eine Diagnose
    {"reason": "min_n"|"too_few_cars"|"invalid_times", "cars": {auto: n}}
    (bei min_n: die Autos unter min_n). n_by_car = Anzahl der gültigen Zeiten (nach DNF-Filter) JEDES
    einzelnen Autos auf dieser Stage — nur zur Anzeige, geht nicht in die CR ein.
    """
    stage_ms = [_parse_time_ms(e.get("time","")) for e in entries]
    stage_ms = [t for t in stage_ms if t]

    times_by_car: dict[str, list] = {}
    for e in entries:
        ms = _parse_time_ms(e.get("time",""))
        if not ms: continue
        if _is_dnf_ms(ms, stage_ms): continue
        vehicle = e.get("vehicle", "Unknown")
        times_by_car.setdefault(vehicle, []).append(ms)

    if len(times_by_car) < 2:
        return None, 0, {"reason": "too_few_cars",
                         "cars": {c: len(t) for c, t in times_by_car.items()}}

    for car in times_by_car:
        times_by_car[car].sort()

    # min_n gilt PRO STAGE, nicht global über alle Strecken summiert
    if any(len(t) < min_n for t in times_by_car.values()):
        return None, 0, {"reason": "min_n",
                         "cars": {c: len(t) for c, t in times_by_car.items() if len(t) < min_n}}

    n_total = sum(len(t) for t in times_by_car.values())

    # Pro Auto: eigene Top-top_pct%-Stelle in seiner eigenen sortierten Liste
    ref_times = {}
    for car, times in times_by_car.items():
        n_car  = len(times)
        stelle = max(1, min(max(min_rank, round(top_pct / 100 * n_car)), n_car))
        ref_times[car] = times[stelle - 1]

    best_ref = min(ref_times.values())
    if best_ref <= 0:
        return None, 0, {"reason": "invalid_times", "cars": {}}

    factors = {car: ref / best_ref for car, ref in ref_times.items()}
    n_by_car = {car: len(times) for car, times in times_by_car.items()}
    return factors, n_total, n_by_car


def _compute_cr(leaderboards: dict, top_pct: float, exponent: float, min_n: int, min_rank: int = 1):
    """
    CR-Berechnung — nach points_auto_fixed_28.py, MULTICLASS-FIX (2026-10):

    0. Leaderboards einer Strecke aus ALLEN gewählten Klassen werden vor der
       Normierung zu EINEM Feld zusammengeführt. Vorher wurde jedes
       (Strecke, Klasse)-Leaderboard einzeln normiert — dadurch bekam das
       schnellste Auto JEDER Klasse auf jeder Stage den Faktor 1.0, und der
       absolute Zeitunterschied zwischen den Klassen (z.B. AWD S2000 gegen
       FWD S1600) floss nie in die CR ein. Bei nur einer Klasse ändert sich
       am Ergebnis nichts.
       Fehlt eine gewählte Klasse auf einer Strecke komplett (leeres
       Leaderboard, z.B. RaceNet-Timeout), wird die Strecke übersprungen —
       sonst würde sie nur innerhalb der übrigen Klasse normiert und der
       alte Fehler käme für diese Strecke zurück.
    1. Pro Stage einzeln normalisieren (_compute_stage_factors, s.o.)
    2. Über alle Stages gewichtet mitteln — Gewicht = Teilnehmerzahl der
       jeweiligen Stage (eine Strecke mit 80 Fahrern zählt mehr als eine
       mit 12)
    3. Erste Normierung: durch das Minimum teilen → insgesamt schnellstes
       Auto liegt exakt bei 1.0
    4. Exponent anwenden, danach NOCHMAL normieren → garantiert exakt 1.0
       für das schnellste Auto, unabhängig von Anzahl/Auswahl der Autos

    HINWEIS: min_n gilt jetzt für das zusammengeführte Feld — ein Auto mit
    zu wenig Zeiten streicht die Strecke damit für BEIDE Klassen.
    """
    # Leaderboards pro Strecke zusammenführen (alle gewählten Klassen)
    entries_by_route: dict = {}
    incomplete_routes: set = set()
    for (route_id, class_id), entries in leaderboards.items():
        bucket = entries_by_route.setdefault(route_id, [])
        if entries:
            bucket.extend(entries)
        else:
            incomplete_routes.add(route_id)

    wsum: dict[str, float] = {}
    wtot: dict[str, float] = {}
    # Reine Anzeige-/Diagnosewerte pro Auto (gehen NICHT in die CR ein):
    #   n_own   = eigene Zeiten des Autos über alle verwendeten Stages
    #   n_stage = auf wie vielen verwendeten Stages das Auto vorkommt
    #   n_low   = kleinstes N des Autos auf einer einzelnen Stage
    n_own:   dict[str, int] = {}
    n_stage: dict[str, int] = {}
    n_low:   dict[str, int] = {}
    stages_used    = 0
    stages_skipped = 0
    total_entries  = 0
    skipped_detail: list = []   # Übeltäter pro übersprungener Strecke

    for route_id, entries in entries_by_route.items():
        if not entries or route_id in incomplete_routes:
            stages_skipped += 1
            skipped_detail.append({"route_id": route_id, "reason": "no_data", "cars": {}})
            continue
        factors, n_total, n_by_car = _compute_stage_factors(entries, top_pct, min_n, min_rank)
        if factors is None:
            stages_skipped += 1
            skipped_detail.append({"route_id": route_id,
                                   "reason": n_by_car.get("reason", "unknown"),
                                   "cars":   n_by_car.get("cars", {})})
            continue
        stages_used   += 1
        total_entries += n_total
        for car, fac in factors.items():
            wsum[car] = wsum.get(car, 0.0) + fac * n_total
            wtot[car] = wtot.get(car, 0.0) + n_total
            n_car = n_by_car.get(car, 0)
            n_own[car]   = n_own.get(car, 0) + n_car
            n_stage[car] = n_stage.get(car, 0) + 1
            n_low[car]   = min(n_low.get(car, n_car), n_car)

    if not wsum:
        return [], {"stages_used": 0, "stages_skipped": stages_skipped, "total_entries": 0,
                    "skipped_detail": skipped_detail}

    # Gewichteter Durchschnitt über alle Stages
    wavg = {car: wsum[car] / wtot[car] for car in wsum if wtot[car] > 0}

    # Erste Normierung: bestes Auto (insgesamt) = exakt 1.0
    best_avg    = min(wavg.values())
    raw_factors = {car: v / best_avg for car, v in wavg.items()} if best_avg > 0 else wavg

    # Exponent anwenden, dann NOCHMAL normieren — garantiert exakt 1.0
    powered  = {car: f ** exponent for car, f in raw_factors.items()}
    best_pow = min(powered.values())
    final_cr = {car: v / best_pow for car, v in powered.items()} if best_pow > 0 else powered

    # "n" = eigene Zeiten des Autos (vorher: Summe aller Zeiten ALLER Autos der
    # Stages, bei gleichem Stage-Set daher für jedes Auto identisch — reiner
    # Anzeigefehler, die CR war nie betroffen).
    results = [
        {
            "vehicle": car,
            "n":       int(n_own.get(car, 0)),
            "stages":  int(n_stage.get(car, 0)),
            "n_min":   int(n_low.get(car, 0)),
            "cr":      round(cr, 4),
        }
        for car, cr in final_cr.items()
    ]
    results.sort(key=lambda x: x["cr"])
    return results, {"stages_used": stages_used, "stages_skipped": stages_skipped,
                     "total_entries": total_entries, "skipped_detail": skipped_detail}


@app.route("/cr/values", methods=["GET"])
@auth
def cr_values():
    """Lädt Locations + VehicleClasses + Routes von RaceNet."""
    try:
        client = RacenetClient()
        data   = client._get("/api/wrc2023Stats/values")
        return jsonify({
            "locations":       data.get("locations", {}),
            "vehicle_classes": data.get("vehicleClasses", {}),
            "location_routes": data.get("locationRoute", {}),
            "routes":          data.get("routes", {}),
        })
    except Exception as e:
        import traceback
        tb  = traceback.format_exc()
        msg = str(e)
        if "401" in msg or "403" in msg or "token" in msg.lower() or "refresh" in msg.lower():
            detail = "RaceNet Token abgelaufen — RACENET_TOKEN_RESET=1 setzen"
        elif "timeout" in msg.lower() or "connection" in msg.lower():
            detail = "RaceNet nicht erreichbar (Timeout)"
        else:
            detail = msg
        return jsonify({"error": detail, "trace": tb}), 500


# Letzte CR-Läufe (Leaderboards + Parameter) für den Excel-Export, damit
# RaceNet dafür nicht erneut abgefragt werden muss. Nur im Arbeitsspeicher
# (eine Railway-Instanz), maximal 3 Läufe; nach Neustart ist ein Lauf weg →
# dann einfach neu berechnen.
_CR_RUNS: dict = {}
_CR_RUNS_MAX = 3


def _cr_store_run(leaderboards, params, results):
    run_id = secrets.token_hex(6)
    _CR_RUNS[run_id] = {"leaderboards": leaderboards, "params": params,
                        "results": results, "ts": datetime.now(timezone.utc)}
    while len(_CR_RUNS) > _CR_RUNS_MAX:
        _CR_RUNS.pop(next(iter(_CR_RUNS)))
    return run_id


def _entry_has_no_assists(e):
    """True, wenn der Leaderboard-Eintrag ohne Fahrhilfen gefahren wurde
    (assistFlags == [0]). Fehlt das Feld ganz, gilt der Eintrag als unbekannt
    und wird NICHT als "ohne Assists" gezählt."""
    flags = e.get("assistFlags")
    if isinstance(flags, str):
        try:
            import json as _j
            flags = _j.loads(flags)
        except Exception:
            return False
    if not isinstance(flags, (list, tuple)):
        return False
    return all(int(f) == 0 for f in flags)


def _filter_no_assists(leaderboards):
    """Nur Einträge ohne Assists behalten. Zeigt das Feld in den Daten gar nicht
    auf (API-Änderung), wird NICHT gefiltert, statt alles zu verwerfen."""
    if not any(("assistFlags" in e) for lb in leaderboards.values() for e in lb):
        return leaderboards, False
    return {k: [e for e in lb if _entry_has_no_assists(e)] if lb else lb
            for k, lb in leaderboards.items()}, True


def _cr_build_response(leaderboards, client, top_pct, exponent, min_n, min_rank=1, no_assists=False):
    """Gemeinsame Auswertung für normalen und Streaming-Modus → (dict, http_status)."""
    filtered = False
    if no_assists:
        leaderboards, filtered = _filter_no_assists(leaderboards)

    results, stats = _compute_cr(leaderboards, top_pct, exponent, min_n, min_rank)

    if not results:
        return {"error": f"No valid stages found (min N={min_n} per stage, at least 2 cars per stage required)"}, 404

    run_id = _cr_store_run(
        leaderboards,
        {"top_pct": top_pct, "min_n": min_n, "min_rank": min_rank, "exponent": exponent,
         "no_assists": bool(filtered)},
        results,
    )
    return {
        "run_id":  run_id,
        "results": results,
        "stats": {
            "total_entries":  stats["total_entries"],
            "stages_loaded":  stats["stages_used"],
            "stages_skipped": stats["stages_skipped"],
            "vehicles_found": len(results),
            "no_assists":     bool(filtered),
            "skipped_detail": stats.get("skipped_detail", []),
            # Leaderboards, die RaceNet auch nach Wiederholung nicht lieferte
            # (technischer Fehler, nicht "zu wenig Autos")
            "load_failed":    [{"route_id": f["stage_id"], "class_id": f["class_id"]}
                               for f in client.last_load_failures],
        }
    }, 200


# >>> CR-JOB-V2 BEGIN  (Rollback: siehe CR_JOB_ROLLBACK.md)
# Hintergrund-Job fuer die CR-Berechnung mit Abfrage (Polling) statt langer Stream-Verbindung.
# Grund: Bei vielen Leaderboards dauert ein Lauf mehrere Minuten (z. B. 60 Leaderboards = 665 s);
# eine so lange offene HTTP-Verbindung wird unterwegs gekappt ("Error in input stream"), obwohl
# der Server das Ergebnis fertig berechnet. Beim Job startet der Browser den Lauf (POST mit
# job=true -> sofort job_id) und fragt kurz per GET /cr/job/<id> nach Fortschritt und Ergebnis.
# Nur im Arbeitsspeicher (eine Railway-Instanz, wie _CR_RUNS); nach Neustart ist ein Job weg.
# Der alte Stream-Modus (stream=true) und der normale JSON-Modus bleiben unveraendert bestehen.
_CR_JOBS: dict = {}
_CR_JOBS_MAX = 6                 # fertige Jobs, die im Speicher bleiben
_CR_JOB_STALE_S = 45 * 60        # laeuft ein Job laenger, gilt er als haengend (blockiert nichts mehr)
_CR_JOB_RE = re.compile(r"^[0-9a-f]{16}$")


def _cr_job_running():
    """job_id des aktuell laufenden (nicht haengenden) Jobs oder None."""
    import time as _t
    for jid, j in _CR_JOBS.items():
        if j["state"] == "running" and _t.time() - j["t0"] < _CR_JOB_STALE_S:
            return jid
    return None


def _cr_job_prune():
    done = [jid for jid, j in _CR_JOBS.items() if j["state"] != "running"]
    while len(done) > _CR_JOBS_MAX:
        _CR_JOBS.pop(done.pop(0), None)


def _cr_job_start(client, combos, max_results, top_pct, exponent, min_n, min_rank, no_assists):
    import threading, time as _t, traceback
    job_id = secrets.token_hex(8)
    job = {"state": "running", "done": 0, "total": len(combos), "t0": _t.time(),
           "t_end": None, "status": None, "data": None}
    _CR_JOBS[job_id] = job
    _cr_job_prune()
    print(f"  ▶ CR-Job {job_id} gestartet: {len(combos)} Leaderboards")

    def _progress(done, total, sid, cid):
        job["done"] = done
        print(f"  ⏳ CR-Job {job_id}: {done}/{total} Leaderboards ({_t.time() - job['t0']:.0f}s)")

    def _worker():
        try:
            lbs = client.get_public_leaderboards_parallel(
                combos, max_results=max_results, max_workers=8, on_progress=_progress)
            data, status = _cr_build_response(lbs, client, top_pct, exponent, min_n, min_rank, no_assists)
            job.update(status=status, data=data)
            print(f"  ⏱ CR-Berechnung: {len(combos)} Leaderboards in {_t.time() - job['t0']:.0f}s, "
                  f"throttle_events={client.throttle_events}, load_failed={len(client.last_load_failures)} "
                  f"(Job {job_id})")
        except Exception as e:
            print(f"  ❌ CR-Job {job_id} fehlgeschlagen: {e}\n{traceback.format_exc()}")
            job.update(status=500, data={"error": f"RaceNet error: {e}"})
        finally:
            job["t_end"] = _t.time()
            job["state"] = "done"   # status/data zuletzt gesetzt -> Abfrage sieht nie einen halben Stand

    threading.Thread(target=_worker, daemon=True).start()
    return job_id


@app.route("/cr/job/<job_id>", methods=["GET"])
@auth
def cr_job_status(job_id):
    """Status eines CR-Jobs. state=running -> {done,total,elapsed}; state=done -> zusaetzlich
    {status, data} (data wie die normale /cr/calculate-Antwort, bei Fehlern {"error":...})."""
    import time as _t
    job = _CR_JOBS.get(job_id) if _CR_JOB_RE.match(job_id or "") else None
    if not job:
        return jsonify({"error": "Job not found (server restarted or result expired) — please recalculate"}), 404
    end = job["t_end"] or _t.time()
    out = {"state": job["state"], "done": job["done"], "total": job["total"],
           "elapsed": round(end - job["t0"])}
    if job["state"] == "done":
        out["status"] = job["status"]
        out["data"] = job["data"]
    return jsonify(out)
# <<< CR-JOB-V2 END


@app.route("/cr/calculate", methods=["POST"])
@auth
def cr_calculate():
    """
    Berechnet CR aus RaceNet Time Trial Leaderboards.
    Body: { route_ids, class_ids, top_pct, min_n, min_rank, exponent, no_assists, max_results, stream }

    stream=true → NDJSON-Stream (eine JSON-Zeile pro Ereignis):
        {"type":"progress","done":n,"total":m}   nach jedem fertigen Leaderboard
        {"type":"heartbeat"}                     alle 15 s ohne Fortschritt
        {"type":"result","status":200,"data":{...}}   Endergebnis (wie die normale
                                                 JSON-Antwort; bei Fehlern status/data
                                                 mit {"error":...})
    Grund: Bei vielen Locations läuft die Berechnung mehrere Minuten; ohne
    laufende Daten kappen Browser/Proxy die Verbindung ("NetworkError").
    """
    body        = request.json or {}
    route_ids   = [int(x) for x in body.get("route_ids", [])]
    class_ids   = [int(x) for x in body.get("class_ids", [])]
    top_pct     = float(body.get("top_pct",  25))
    min_n       = int(body.get("min_n",      10))
    exponent    = float(body.get("exponent", 1.5))
    min_rank    = max(1, int(body.get("min_rank", 1)))
    no_assists  = bool(body.get("no_assists", False))
    max_results = int(body.get("max_results", 99999))
    stream      = bool(body.get("stream", False))
    job         = bool(body.get("job", False))      # CR-JOB-V2

    if not route_ids or not class_ids:
        return jsonify({"error": "route_ids and class_ids required"}), 400

    client = RacenetClient()
    combos = [(r, c) for r in route_ids for c in class_ids]

    # >>> CR-JOB-V2 BEGIN: Job-Modus (job=true) -> sofort job_id, Fortschritt per GET /cr/job/<id>
    if job:
        running = _cr_job_running()
        if running:
            # kein zweiter Lauf parallel (wuerde RaceNet doppelt belasten); Client haengt sich an den laufenden an
            return jsonify({"error": "A calculation is already running", "job_id": running}), 409
        job_id = _cr_job_start(client, combos, max_results, top_pct, exponent, min_n, min_rank, no_assists)
        return jsonify({"job_id": job_id, "total": len(combos)}), 202
    # <<< CR-JOB-V2 END

    if not stream:
        try:
            leaderboards = client.get_public_leaderboards_parallel(
                combos, max_results=max_results, max_workers=8
            )
        except Exception as e:
            return jsonify({"error": f"RaceNet error: {e}"}), 500
        data, status = _cr_build_response(leaderboards, client, top_pct, exponent, min_n, min_rank, no_assists)
        return jsonify(data), status

    # ── Streaming-Modus ───────────────────────────────────────────────────────
    import json as _json, threading as _threading, queue as _queue, time as _time
    q = _queue.Queue()
    t0 = _time.time()

    def _worker():
        try:
            lbs = client.get_public_leaderboards_parallel(
                combos, max_results=max_results, max_workers=8,
                on_progress=lambda done, total, sid, cid:
                    q.put({"type": "progress", "done": done, "total": total}),
            )
            data, status = _cr_build_response(lbs, client, top_pct, exponent, min_n, min_rank, no_assists)
            print(f"  ⏱ CR-Berechnung: {len(combos)} Leaderboards in "
                  f"{_time.time() - t0:.0f}s, throttle_events={client.throttle_events}, "
                  f"load_failed={len(client.last_load_failures)}")
            q.put({"type": "result", "status": status, "data": data})
        except Exception as e:
            q.put({"type": "result", "status": 500, "data": {"error": f"RaceNet error: {e}"}})

    _threading.Thread(target=_worker, daemon=True).start()

    def _gen():
        yield _json.dumps({"type": "progress", "done": 0, "total": len(combos)}) + "\n"
        while True:
            try:
                ev = q.get(timeout=15)
            except _queue.Empty:
                yield _json.dumps({"type": "heartbeat"}) + "\n"
                continue
            yield _json.dumps(ev) + "\n"
            if ev["type"] == "result":
                return

    resp = app.response_class(_gen(), mimetype="application/x-ndjson")
    resp.headers["Cache-Control"]     = "no-cache"
    resp.headers["X-Accel-Buffering"] = "no"
    return resp


@app.route("/cr/export-xlsx", methods=["POST"])
@auth
def cr_export_xlsx():
    """
    Detail-Excel zu einem berechneten CR-Lauf (siehe cr_export.py).
    Body: { run_id, routes: {route_id: {loc, name}}, classes: {class_id: name} }
    """
    from flask import send_file
    import io as _io
    from cr_export import build_workbook

    body   = request.json or {}
    run    = _CR_RUNS.get(body.get("run_id", ""))
    if not run:
        return jsonify({"error": "Run not found (server restarted or too old) — please calculate again."}), 404

    routes  = {int(k): v for k, v in (body.get("routes")  or {}).items()}
    classes = {int(k): v for k, v in (body.get("classes") or {}).items()}
    try:
        data = build_workbook(
            run, routes, classes, run["results"],
            {"parse_time_ms": _parse_time_ms, "is_dnf_ms": _is_dnf_ms,
             "compute_stage_factors": _compute_stage_factors},
        )
    except Exception as e:
        import traceback
        return jsonify({"error": f"Excel export failed: {e}", "trace": traceback.format_exc()}), 500

    return send_file(_io.BytesIO(data),
                     mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                     as_attachment=True, download_name="cr_detail.xlsx")


@app.route("/cr/save", methods=["POST"])
@auth
def cr_save():
    """
    Speichert ein berechnetes CR-Set wiederverwendbar, UNABHÄNGIG von einer
    Championship. Es gibt keine eigene cr_sets-Tabelle (existiert nicht in
    Supabase) — Sets sind schlicht car_ratings-Zeilen mit championship_id
    = NULL und einem gemeinsamen set_name. /cr/assign kopiert sie später auf
    eine konkrete Championship (siehe unten).
    Body: { name, results: [{vehicle, cr}, ...] }
    (Rezept-Parameter wie top_pct/exponent werden NICHT mitgespeichert —
    Owner-Entscheidung: bei Bedarf im set-Namen selbst vermerken.)
    """
    body    = request.json or {}
    name    = body.get("name","").strip()
    results = body.get("results", [])
    if not name or not results:
        return jsonify({"error": "name and results required"}), 400

    try:
        sb_url = f"{SUPABASE_URL}/rest/v1/car_ratings"
        # Falls unter diesem Namen schon ein Set existiert: ersetzen statt duplizieren
        r_del = requests.delete(
            sb_url, headers=SB,
            params={"championship_id": "is.null", "set_name": f"eq.{name}"},
        )
        if not r_del.ok:
            print(f"[cr_save DELETE ERROR] {r_del.status_code}: {r_del.text}")
            r_del.raise_for_status()

        rows = [{
            "championship_id": None,
            "set_name":  name,
            "vehicle":   r["vehicle"],
            "cr_value":  r["cr"],
        } for r in results if r.get("vehicle") and r.get("cr") is not None]

        if rows:
            r_post = requests.post(sb_url, headers=SB, json=rows)
            if not r_post.ok:
                print(f"[cr_save POST ERROR] {r_post.status_code}: {r_post.text}")
                r_post.raise_for_status()

        return jsonify({"name": name, "saved": len(rows)})
    except Exception as e:
        return jsonify({"error": _err_detail(e)}), 500


@app.route("/cr/sets", methods=["GET"])
@auth
def cr_list_sets():
    """
    Alle gespeicherten CR-Sets auflisten (gruppiert nach set_name, nur
    Zeilen mit championship_id IS NULL — das sind per Definition die Sets).
    """
    try:
        rows = sb_get_all("car_ratings", "championship_id=is.null&select=set_name,vehicle,cr_value")
        sets: dict = {}
        for r in rows:
            n = r.get("set_name")
            if not n:
                continue
            sets.setdefault(n, []).append({"vehicle": r["vehicle"], "cr_value": r["cr_value"]})
        result = [{"name": n, "vehicle_count": len(v)} for n, v in sets.items()]
        result.sort(key=lambda x: x["name"])
        return jsonify(result)
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.route("/cr/sets/values", methods=["GET"])
@auth
def cr_set_values():
    """Die einzelnen Fahrzeug/CR-Werte eines gespeicherten Sets. Query: ?name=..."""
    name = request.args.get("name","").strip()
    if not name:
        return jsonify({"error": "name required"}), 400
    try:
        rows = sb_get("car_ratings", f"championship_id=is.null&set_name=eq.{requests.utils.quote(name)}&select=vehicle,cr_value")
        return jsonify(rows)
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.route("/cr/sets/delete", methods=["POST"])
@auth
def cr_delete_set():
    """
    Löscht ein CR-Set komplett. POST statt DELETE-mit-Pfad-Parameter, weil
    set_name Freitext ist (Leerzeichen/Sonderzeichen) — keine gültige
    valid_id()-ID wie sonst überall in diesem File.
    Body: { name }
    """
    body = request.json or {}
    name = body.get("name","").strip()
    if not name:
        return jsonify({"error": "name required"}), 400
    try:
        sb_delete("car_ratings", f"championship_id=is.null&set_name=eq.{requests.utils.quote(name)}")
        return jsonify({"deleted": name})
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.route("/cr/assign", methods=["POST"])
@auth
def cr_assign():
    """
    Kopiert die Werte eines gespeicherten CR-Sets auf eine konkrete
    Championship — schreibt frische car_ratings-Zeilen mit der Ziel-
    championship_id (macht das Set fuer die echte Punkteberechnung wirksam,
    die in grf_sync.py ausschließlich über championship_id liest).
    Ersetzt vorhandene car_ratings dieser Championship komplett (gleiches
    Verhalten wie /cr/manual-save).
    Body: { championship_id, set_name }
    """
    body     = request.json or {}
    champ    = body.get("championship_id")
    set_name = body.get("set_name","").strip()
    if not champ or not set_name:
        return jsonify({"error": "championship_id and set_name required"}), 400
    if not valid_id(champ):
        return jsonify({"error": "invalid championship_id"}), 400
    try:
        sb_url = f"{SUPABASE_URL}/rest/v1/car_ratings"

        set_rows = sb_get("car_ratings", f"championship_id=is.null&set_name=eq.{requests.utils.quote(set_name)}&select=vehicle,cr_value")
        if not set_rows:
            return jsonify({"error": f"CR-Set '{set_name}' nicht gefunden oder leer"}), 404

        r_del = requests.delete(sb_url, headers=SB, params={"championship_id": f"eq.{champ}"})
        if not r_del.ok:
            print(f"[cr_assign DELETE ERROR] {r_del.status_code}: {r_del.text}")
            r_del.raise_for_status()

        new_rows = [{"championship_id": champ, "vehicle": r["vehicle"], "cr_value": r["cr_value"]} for r in set_rows]
        r_post = requests.post(sb_url, headers=SB, json=new_rows)
        if not r_post.ok:
            print(f"[cr_assign POST ERROR] {r_post.status_code}: {r_post.text}")
            r_post.raise_for_status()

        return jsonify({"ok": True, "assigned": len(new_rows)})
    except Exception as e:
        return jsonify({"error": _err_detail(e)}), 500


# ══════════════════════════════════════════════════════════════════════════════
#  CHAMPIONSHIP — 3 MODI
# ══════════════════════════════════════════════════════════════════════════════

@app.route("/championship/create", methods=["POST"])
@auth
def championship_create():
    """
    Modus 1: Create without RaceNet
    Modus 2: Create with RaceNet (racenet_id + events werden importiert)
    Body: { championship: {...}, rules: [...], mode: "manual"|"racenet" }
    """
    body  = request.json or {}
    champ = body.get("championship", {})
    rules = body.get("rules", [])
    mode  = body.get("mode", "manual")

    if not champ.get("name"):
        return jsonify({"error": "name required"}), 400

    try:
        # WICHTIG: Wenn Mode 2 (RaceNet-Import), muss die Championship-ID
        # exakt der RaceNet-ID entsprechen. grf_sync.py upserted laufende
        # Championships über genau diese ID (on_conflict="id") — wird hier
        # keine explizite id gesetzt, generiert Supabase eine eigene und
        # der Cronjob legt für dieselbe Championship eine ZWEITE, separate
        # Zeile an. Alle Live-Events/Ergebnisse landen dann dort, nicht
        # bei der hier im Admin erstellten Zeile (CR/Bonuses/Narrative
        # wären dadurch "wirkungslos" für die laufende Saison).
        if mode == "racenet" and champ.get("racenet_id"):
            champ["id"] = champ["racenet_id"]

        # Modus 1 (ohne RaceNet): championships.id ist TEXT ohne Default — ohne
        # eigene ID lehnt die Datenbank die Zeile ab ("null value in column id
        # violates not-null constraint", 23502). Deshalb hier eine eigene,
        # eindeutige ID erzeugen; Präfix "manual-" macht sie als nicht-RaceNet
        # erkennbar (grf_sync.py upserted nur über echte RaceNet-IDs, kollidiert
        # also nie damit).
        if not champ.get("id"):
            champ["id"] = "manual-" + secrets.token_hex(6)

        # Nur bekannte Spalten — racenet_id o.ä. würden Supabase 400 geben
        CHAMP_FIELDS = {"id","club_id","name","narrative","vehicle_class","season_number","start_date","end_date"}
        champ = {k: v for k, v in champ.items() if k in CHAMP_FIELDS}

        # Upsert statt Insert — vermeidet 409 wenn dieselbe RaceNet-ID nochmal importiert wird
        h_upsert = {**SB, "Prefer": "resolution=merge-duplicates,return=representation"}
        r_c = requests.post(
            f"{SUPABASE_URL}/rest/v1/championships?on_conflict=id",
            headers=h_upsert, json=champ, timeout=10
        )
        if not r_c.ok:
            return jsonify({"error": f"Championships upsert failed: {r_c.text}"}), 500
        created  = r_c.json()
        champ_id = created[0]["id"] if isinstance(created, list) else created["id"]

        # Rules speichern
        if rules:
            for r in rules: r["championship_id"] = champ_id
            sb_post("championship_rules", rules)

        # Modus 2: Events von RaceNet importieren
        imported_events = []
        if mode == "racenet" and champ.get("racenet_id"):
            try:
                client = RacenetClient()
                imported_events = _import_racenet_events(
                    client, champ_id, champ["racenet_id"], champ.get("club_id","")
                )
            except Exception as e:
                # Events-Import Fehler ist nicht fatal
                return jsonify({
                    "id": champ_id, "name": champ.get("name"),
                    "warning": f"Championship created but RaceNet event import failed: {e}",
                    "events_imported": 0,
                })

        return jsonify({
            "id":             champ_id,
            "name":           champ.get("name"),
            "events_imported": len(imported_events),
        })
    except Exception as e:
        return jsonify({"error": str(e)}), 500


def _import_racenet_events(client, champ_id: str, racenet_champ_id: str, club_id: str) -> list:
    """
    Importiert Events einer RaceNet Championship.
    Benennt Events als 'Rd.N — Location'.
    """
    # Club-Championships laden um Events zu finden
    club_data = client.get_championship(club_id, racenet_champ_id)
    events_raw = club_data.get("events", []) or club_data.get("legs", [])

    imported = []
    for i, ev in enumerate(events_raw, 1):
        # Location liegt bei RaceNet verschachtelt in eventSettings, nicht
        # direkt auf dem Event-Objekt (gleiche Struktur wie in grf_sync.py).
        ev_settings = ev.get("eventSettings") or {}
        loc_name = ev_settings.get("location") or ev_settings.get("locationName") or f"Event {i}"

        name = f"Rd.{i} — {loc_name}"

        start_date, end_date = extract_dates(ev)
        row = {
            "championship_id":  champ_id,
            "racenet_event_id": str(ev.get("id", ev.get("eventId", ""))),
            "name":             name,
            "location":         loc_name,
            "round_number":     i,
            "start_date":       start_date,
            "end_date":         end_date,
        }
        sb_post("events", row)
        imported.append(row)

    return imported


@app.route("/championship/racenet-list", methods=["POST"])
@auth
def championship_racenet_list():
    """
    Lädt verfügbare Championships von RaceNet für einen Club.
    Body: { club_id: "23799" }
    """
    body    = request.json or {}
    club_id = body.get("club_id","").strip()
    if not club_id:
        return jsonify({"error": "club_id required"}), 400
    try:
        client = RacenetClient()
        ids    = client.get_all_championship_ids(club_id)
        result = []
        for cid in ids:
            try:
                c = client.get_championship(club_id, cid)

                settings  = c.get("settings") or c.get("championshipSettings") or {}
                veh_class = settings.get("vehicleClass") or ""

                start, end = extract_dates(c)
                events = c.get("events", []) or c.get("legs", [])

                # Championship selbst hat oft keine eigenen Datumsfelder —
                # dann aus erstem/letztem Event ableiten (gleiche Fallback-
                # Logik wie im Sync).
                if not start and events:
                    start, _ = extract_dates(events[0])
                if not end and events:
                    _, end = extract_dates(events[-1])

                # Locations je Event sammeln — RaceNet-Championships haben
                # meist keinen brauchbaren Namen, Locations sind daher das
                # wichtigste Erkennungsmerkmal für den Admin.
                locations = []
                for ev in events:
                    ev_settings = ev.get("eventSettings") or {}
                    loc = ev_settings.get("location") or ev_settings.get("locationName") or ""
                    if loc:
                        locations.append(loc)

                result.append({
                    "racenet_id":    str(c.get("id", cid)),
                    "name":          settings.get("name") or c.get("name", ""),
                    "start_at":      start or "",
                    "close_at":      end or "",
                    "vehicle_class": veh_class,
                    "event_count":   len(events),
                    "locations":     locations,
                })
            except Exception:
                result.append({
                    "racenet_id": str(cid), "name": f"Championship {cid}",
                    "start_at": "", "close_at": "", "vehicle_class": "",
                    "event_count": 0, "locations": [],
                })
        # Sort by start_at descending (newest first)
        result.sort(key=lambda x: x.get("start_at") or "", reverse=True)
        return jsonify(result)
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.route("/championship/alter", methods=["POST"])
@auth
def championship_alter():
    """
    Modus 3: Alter running championship.
    Body: { championship_id, fields: {...} }  — patcht nur gegebene Felder
    """
    body    = request.json or {}
    champ_id = body.get("championship_id")
    fields   = body.get("fields", {})
    if not champ_id or not fields:
        return jsonify({"error": "championship_id and fields required"}), 400
    if not valid_id(champ_id):
        return jsonify({"error": "invalid championship_id"}), 400
    ALLOWED = {"name","vehicle_class","season_number","start_date","end_date","narrative","best_of_events",
               "multiclass_partners","double_starter_rule"}
    # Punktesystem: "" = automatisch (Club-Standard / alte Regel) → NULL; sonst gültiger Modus
    scoring_mode_set = "scoring_mode" in fields
    scoring_mode = fields.get("scoring_mode") or None
    if scoring_mode_set and scoring_mode is not None and not valid_scoring_mode(scoring_mode):
        return jsonify({"error": "invalid scoring_mode"}), 400
    fields = {k: v for k, v in fields.items() if k in ALLOWED and v is not None}
    if scoring_mode_set:
        fields["scoring_mode"] = scoring_mode
    # Multiclass: Partner-IDs validieren (landen später in PostgREST-Filtern), Regel whitelisten
    if "multiclass_partners" in fields:
        mp = fields["multiclass_partners"]
        if not isinstance(mp, list) or not all(valid_id(x) for x in mp) or champ_id in mp:
            return jsonify({"error": "invalid multiclass_partners"}), 400
    if "double_starter_rule" in fields and fields["double_starter_rule"] not in ("worst", "best", "both"):
        return jsonify({"error": "invalid double_starter_rule"}), 400
    if not fields:
        return jsonify({"error": "no valid fields to update"}), 400
    try:
        sb_patch("championships", f"id=eq.{champ_id}", fields)
        return jsonify({"ok": True})
    except Exception as e:
        return jsonify({"error": str(e)}), 500


# >>> SCORING-MODES BEGIN — Punktesysteme pro Championship + Club-Standard (s. scoring_modes.py)
SCORING_DEFAULT_PREFIX = "scoring_default:"


@app.route("/scoring/config", methods=["GET"])
@auth
def scoring_config():
    """Modi (Schlüssel + Label) und Club-Standards. ?club_id=… liefert zusätzlich dessen Standard."""
    try:
        rows = sb_get("system_config", f"key=like.{SCORING_DEFAULT_PREFIX}*&select=key,value")
        defaults = {r["key"][len(SCORING_DEFAULT_PREFIX):]: r["value"] for r in rows}
    except Exception as e:
        return jsonify({"error": str(e)}), 500
    out = {"modes": [{"key": STANDARD_SCORING, "label": "GRF standard"}] +
                    [{"key": k, "label": v["label"]} for k, v in SCORING_MODES.items()],
           "club_defaults": defaults}
    club_id = request.args.get("club_id")
    if club_id:
        out["club_default"] = defaults.get(str(club_id))
    return jsonify(out)


@app.route("/scoring/club-default", methods=["POST"])
@auth
def scoring_club_default():
    """Body: {club_id, mode} — mode null/"" entfernt den Standard. Gilt für jede Championship
    dieses Clubs ohne eigenen scoring_mode, die noch keine Ergebnisse hat (Sync schreibt ihn fest)."""
    body = request.json or {}
    club_id = str(body.get("club_id") or "")
    mode = body.get("mode") or None
    if not valid_id(club_id):
        return jsonify({"error": "invalid club_id"}), 400
    if mode is not None and not valid_scoring_mode(mode):
        return jsonify({"error": "invalid mode"}), 400
    key = SCORING_DEFAULT_PREFIX + club_id
    try:
        if mode is None:
            sb_delete("system_config", f"key=eq.{key}")
        else:
            sb_upsert_all("system_config", [{"key": key, "value": mode}], on_conflict="key")
        return jsonify({"ok": True, "club_id": club_id, "mode": mode})
    except Exception as e:
        return jsonify({"error": str(e)}), 500


def _scoring_compute(champ_id: str, mode_override=None) -> dict:
    """Rechnet base/cr/bonus/total_points aller event_results einer Championship mit ihrem
    Punktesystem (oder mode_override) neu — nur aus Supabase-Daten, OHNE zu schreiben.
    Rechenregeln identisch zu grf_sync.sync_event()/_mc_merge_event().
    → {champ, mode, rows (Upsert-Zeilen), old (id → bisherige Zeile), details, events, stage_counts}"""
    import grf_sync as gs
    from scoring_modes import stage_points_detail, hyp_stage_points, position_points
    ch = sb_get("championships", f"id=eq.{champ_id}&select=*")
    if not ch:
        raise LookupError("championship not found")
    ch = ch[0]
    if mode_override:
        mode = None if mode_override == STANDARD_SCORING else mode_override
    else:
        db = gs.SupabaseClient(SUPABASE_URL, SUPABASE_SVC_KEY)
        gs._CLUB_SCORING_DEFAULTS = None          # Club-Standards frisch laden (Prozess läuft dauerhaft)
        gs._SCORING_SINCE_START.clear()
        mode = gs.resolve_scoring_mode(db, ch.get("club_id"), champ_id, ch.get("start_date"))
    cfg = SCORING_MODES.get(mode) if mode else None
    if cfg and cfg.get("time_based"):
        raise ValueError("Gesamtzeit-Modus: hier gibt es keine Punkte — 'GESAMTZEIT NEU BERECHNEN' benutzen.")

    results = sb_get_all("event_results", f"championship_id=eq.{champ_id}&select=*")
    srows   = sb_get_all("stage_results", f"championship_id=eq.{champ_id}&select=*") if results else []
    stages  = sb_get_all("stages", f"championship_id=eq.{champ_id}&select=id,event_id,stage_number") if results else []
    events  = sb_get_all("events", f"championship_id=eq.{champ_id}&select=id,name,location,round_number,status") if results else []

    stage_ids_by_ev: dict = {}
    for st in sorted(stages, key=lambda x: x.get("stage_number") or 0):
        stage_ids_by_ev.setdefault(st["event_id"], []).append(st["id"])
    srows_by_stage: dict = {}
    for r in srows:
        srows_by_stage.setdefault(r.get("stage_id"), []).append(r)

    def key(r):
        return (r.get("driver_name"), r.get("src_championship_id"))

    out, details = [], {}
    by_ev: dict = {}
    for r in results:
        by_ev.setdefault(r["event_id"], []).append(r)
    for ev_id, ev_rows in by_ev.items():
        sids = stage_ids_by_ev.get(ev_id, [])
        # zählende Stage-Einträge (stage_position > 0; Multiclass-ungültige stehen mit 0 drin)
        counting = [[(key(r), r.get("time_ms"), bool(r.get("is_dnf")))
                     for r in srows_by_stage.get(sid, []) if (r.get("stage_position") or 0) > 0]
                    for sid in sids]
        wins: dict = {}
        for ents in counting:
            timed = [e for e in ents if e[1] is not None and not e[2]]
            if timed:
                best = min(t for _k, t, _d in timed)
                for k, t, _d in timed:
                    if t == best:
                        wins[k] = wins.get(k, 0) + 1
                        break
        detail = stage_points_detail(cfg, counting) if (cfg and cfg.get("per_stage")) else None
        pts = {k: sum(v) for k, v in detail.items()} if detail is not None else None
        bonus_per_win = cfg["stage_bonus_points"] if cfg else 0
        for r in ev_rows:
            if r.get("ineligible"):   # nicht angemeldet (Teamed): bleibt unangetastet
                continue
            cr = float(r.get("cr_multiplier") or 1.0)
            row = {"id": r["id"], "event_id": r["event_id"], "championship_id": champ_id,
                   "driver_name": r["driver_name"]}
            if r.get("is_invalid"):
                if "hyp_points" in r:
                    if pts is not None:
                        own = []
                        for sid in sids:
                            m = [x for x in srows_by_stage.get(sid, [])
                                 if key(x) == key(r) and (x.get("stage_position") or 0) == 0]
                            own.append((m[0].get("time_ms"), bool(m[0].get("is_dnf"))) if m else None)
                        hyp = hyp_stage_points(cfg, counting, own)
                    elif cfg:
                        hyp = position_points(cfg, r["hyp_position"]) if r.get("hyp_position") else cfg["dnf_points"]
                    else:
                        hyp = gs.get_base_points(r.get("hyp_position") or 0, not r.get("hyp_position"))
                    row.update({"base_points": 0, "cr_points": 0, "bonus_points": 0, "total_points": 0,
                                "hyp_points": round(hyp * cr, 2)})
                    out.append(row)
                continue
            dnf = bool(r.get("is_dnf"))
            pos = r.get("position") or 0
            if pts is not None:
                base = pts.get(key(r), 0)
                details[r["id"]] = [round(p * cr, 2) for p in detail.get(key(r), [0] * len(sids))]
            elif cfg:
                base = cfg["dnf_points"] if (dnf or pos <= 0) else position_points(cfg, pos)
            else:
                base = gs.get_base_points(pos, dnf)
            crpts = round(base * cr, 2)
            bonus = wins.get(key(r), 0) * bonus_per_win
            row.update({"base_points": base, "cr_points": crpts, "bonus_points": bonus,
                        "total_points": round(crpts + bonus, 2)})
            if "hyp_points" in r:
                row["hyp_points"] = r.get("hyp_points")
            out.append(row)
    return {"champ": ch, "mode": mode, "rows": out, "old": {r["id"]: r for r in results},
            "details": details, "events": events,
            "stage_counts": {e: len(v) for e, v in stage_ids_by_ev.items()}}


@app.route("/scoring/recompute", methods=["POST"])
@auth
def scoring_recompute():
    """Body: {championship_id} — schreibt die mit dem aktuellen Punktesystem neu berechneten Punkte
    in event_results (LIVE). Nötig nach einem Moduswechsel, weil der Sync fertige Events nicht
    erneut verarbeitet."""
    import grf_sync as gs
    body = request.json or {}
    champ_id = body.get("championship_id")
    if not valid_id(champ_id):
        return jsonify({"error": "invalid championship_id"}), 400
    try:
        res = _scoring_compute(champ_id)
    except LookupError as e:
        return jsonify({"error": str(e)}), 404
    except Exception as e:
        return jsonify({"error": str(e)}), 500
    try:
        out = res["rows"]
        if not out:
            return jsonify({"ok": True, "mode": res["mode"] or STANDARD_SCORING, "updated": 0})
        # PostgREST-Bulk verlangt identische Schlüssel in allen Zeilen
        keys = set().union(*(o.keys() for o in out))
        for o in out:
            for k in keys:
                o.setdefault(k, None)
        sb_upsert_all("event_results", out, on_conflict="id", chunk_size=200)
        ch = res["champ"]
        if isinstance(ch.get("multiclass_partners"), list) and ch["multiclass_partners"]:
            try:
                gs._mc_rebuild_standings(gs.SupabaseClient(SUPABASE_URL, SUPABASE_SVC_KEY), champ_id)
            except Exception as ex:
                print(f"[scoring_recompute] Multiclass-Standings nicht neu gebaut: {ex}")
        return jsonify({"ok": True, "mode": res["mode"] or STANDARD_SCORING, "updated": len(out),
                        "events": len({o["event_id"] for o in out})})
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.route("/scoring/preview", methods=["POST"])
@auth
def scoring_preview():
    """Body: {championship_id, mode} — Vorschau OHNE Speichern: Punkte je Fahrer und Event mit dem
    angegebenen Modus (neu) gegen die gespeicherten Punkte (jetzt), plus Stage-Punkte bei per_stage.
    Best-of der Championship wird auf beide Summen angewendet."""
    body = request.json or {}
    champ_id = body.get("championship_id")
    mode = body.get("mode") or None
    if not valid_id(champ_id):
        return jsonify({"error": "invalid championship_id"}), 400
    if mode is not None and not valid_scoring_mode(mode):
        return jsonify({"error": "invalid mode"}), 400
    try:
        res = _scoring_compute(champ_id, mode_override=mode)
    except LookupError as e:
        return jsonify({"error": str(e)}), 404
    except Exception as e:
        return jsonify({"error": str(e)}), 500
    ch = res["champ"]
    evs = sorted(res["events"], key=lambda e: e.get("round_number") or 0)
    drivers: dict = {}
    for row in res["rows"]:
        old = res["old"].get(row["id"]) or {}
        if old.get("is_invalid"):
            continue
        d = drivers.setdefault(row["driver_name"], {"name": row["driver_name"], "events": {}})
        e = d["events"].setdefault(row["event_id"], {"new": 0, "old": 0, "stages": None, "dnf": False})
        e["new"] = round(e["new"] + (row.get("total_points") or 0), 2)
        e["old"] = round(e["old"] + float(old.get("total_points") or 0), 2)
        e["dnf"] = e["dnf"] or bool(old.get("is_dnf"))
        if row["id"] in res["details"]:
            st = res["details"][row["id"]]
            e["stages"] = st if e["stages"] is None else [a + b for a, b in zip(e["stages"], st)]
    best_of = ch.get("best_of_events") or None

    def total(vals):
        vals = sorted(vals, reverse=True)
        return round(sum(vals[:best_of] if best_of else vals), 2)
    for d in drivers.values():
        d["total_new"] = total([e["new"] for e in d["events"].values()])
        d["total_old"] = total([e["old"] for e in d["events"].values()])
    for fld, rk in (("total_old", "rank_old"), ("total_new", "rank_new")):
        for i, d in enumerate(sorted(drivers.values(), key=lambda d: -d[fld]), start=1):
            d[rk] = i
    cfg = SCORING_MODES.get(res["mode"]) if res["mode"] else None
    return jsonify({
        "championship": {"id": ch["id"], "name": ch.get("name"), "club_id": ch.get("club_id"),
                         "best_of_events": best_of, "scoring_mode": ch.get("scoring_mode")},
        "mode": res["mode"] or STANDARD_SCORING,
        "mode_label": cfg["label"] if cfg else "GRF standard",
        "per_stage": bool(cfg and cfg.get("per_stage")),
        "events": [{"id": e["id"], "round": e.get("round_number"), "name": e.get("location") or e.get("name"),
                    "status": e.get("status"), "stages": res["stage_counts"].get(e["id"], 0)} for e in evs],
        "drivers": sorted(drivers.values(), key=lambda d: d["rank_new"]),
    })
# <<< SCORING-MODES END


# >>> TOTAL-TIME BEGIN — Gesamtzeit-Wertung (Paris-Dakar), s. time_mode.py / grf_sync.sync_time_mode()
@app.route("/time/stages", methods=["GET"])
@auth
def time_stages():
    """?championship_id= → Strecken je Event mit Liaison-Flag, Zeitlimit und Maximalzeit (aus der Streckenlaenge)."""
    import grf_sync as gs
    champ_id = request.args.get("championship_id", "")
    if not valid_id(champ_id):
        return jsonify({"error": "invalid championship_id"}), 400
    try:
        evs = sb_get_all("events", f"championship_id=eq.{champ_id}&select=id,name,location,round_number&order=round_number.asc")
        sts = sb_get_all("stages", f"championship_id=eq.{champ_id}&select=event_id,stage_number,route_name,name,distance_km,"
                                   f"is_liaison,liaison_limit_ms&order=stage_number.asc")
        out = []
        for e in evs:
            rows = [s for s in sts if s["event_id"] == e["id"]]
            mx = [gs.stage_max_ms(s.get("distance_km")) for s in rows]
            out.append({"event_id": e["id"], "name": e.get("location") or e.get("name"), "round": e.get("round_number"),
                        "missed_ms": None if any(m is None for m in mx) else sum(mx),
                        "stages": [{"no": s["stage_number"], "route": s.get("route_name") or s.get("name"),
                                    "km": s.get("distance_km"), "max_ms": m,
                                    "is_liaison": bool(s.get("is_liaison")), "limit_ms": s.get("liaison_limit_ms")}
                                   for s, m in zip(rows, mx)]})
        return jsonify({"events": out})
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.route("/time/liaisons", methods=["POST"])
@auth
def time_liaisons():
    """Body: {championship_id, items:[{route, is_liaison, limit_ms}]} — gilt fuer ALLE Stages der Championship
    mit diesem Streckennamen (route_name), auch in kuenftigen Events nach dem naechsten Sync NICHT automatisch:
    neue Events bitte erneut speichern."""
    body = request.json or {}
    champ_id = body.get("championship_id")
    items = body.get("items")
    if not valid_id(champ_id) or not isinstance(items, list):
        return jsonify({"error": "championship_id and items required"}), 400
    try:
        n = 0
        for it in items:
            route = str(it.get("route") or "").strip()
            if not route:
                continue
            lim = it.get("limit_ms")
            is_l = bool(it.get("is_liaison"))
            if lim is not None:
                lim = int(lim)
                if lim <= 0 or lim > 3_600_000:
                    return jsonify({"error": f"invalid limit for {route}"}), 400
            if is_l and lim is None:
                return jsonify({"error": f"Liaison {route}: limit required"}), 400
            q = f"championship_id=eq.{champ_id}&route_name=eq.{urllib.parse.quote(route, safe='')}"
            sb_patch("stages", q, {"is_liaison": is_l, "liaison_limit_ms": lim if is_l else None})
            n += 1
        return jsonify({"ok": True, "routes": n})
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.route("/time/recompute", methods=["POST"])
@auth
def time_recompute():
    """Body: {championship_id} — rechnet ALLE Events der Gesamtzeit-Championship neu und baut die Standings."""
    import grf_sync as gs
    champ_id = (request.json or {}).get("championship_id")
    if not valid_id(champ_id):
        return jsonify({"error": "invalid championship_id"}), 400
    try:
        ch = sb_get("championships", f"id=eq.{champ_id}&select=scoring_mode")
        if not ch or not (SCORING_MODES.get(ch[0].get("scoring_mode")) or {}).get("time_based"):
            return jsonify({"error": "Championship nutzt nicht den Modus Gesamtzeit (erst speichern)"}), 400
        gs.sync_time_mode(gs.SupabaseClient(SUPABASE_URL, SUPABASE_SVC_KEY), only=champ_id, force=True)
        return jsonify({"ok": True})
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.route("/time/diag", methods=["GET"])
@auth
def time_diag():
    """?championship_id= → Pruefung der Strafzeit-Daten: wie viele Stage-Zeilen haben time_penalty_ms (Spalte/Sync ok?)."""
    champ_id = request.args.get("championship_id", "")
    if not valid_id(champ_id):
        return jsonify({"error": "invalid championship_id"}), 400
    try:
        rows = sb_get_all("stage_results", f"championship_id=eq.{champ_id}&select=time_penalty_ms")
        pen = [r["time_penalty_ms"] for r in rows if r.get("time_penalty_ms")]
        return jsonify({"rows": len(rows), "with_value": sum(1 for r in rows if r.get("time_penalty_ms") is not None),
                        "with_penalty": len(pen), "max_penalty_ms": max(pen) if pen else 0})
    except Exception as e:
        return jsonify({"error": f"{e} (total_time.sql ausgefuehrt?)"}), 500


@app.route("/time/assists", methods=["GET"])
@auth
def time_assists():
    """?championship_id= → Stages, auf denen ein Fahrer Automatik (AT) oder TC benutzt hat (nur Admin).
    ABS ist erlaubt und wird nicht gelistet. Liaisons und Ausfall-/Maximalzeit-Eintraege werden uebersprungen.
    applies = die +10-%-Strafe gilt in dieser Runde (ab grf_sync.ASSIST_PENALTY_FROM_ROUND), sonst nur Warnung."""
    import grf_sync as gs
    import time_mode as tm
    champ_id = request.args.get("championship_id", "")
    if not valid_id(champ_id):
        return jsonify({"error": "invalid championship_id"}), 400
    try:
        evs = {e["id"]: e for e in sb_get_all("events", f"championship_id=eq.{champ_id}&select=id,location,name,round_number")}
        sts = {s["id"]: s for s in sb_get_all("stages", f"championship_id=eq.{champ_id}&select=id,event_id,stage_number,"
                                                         f"route_name,name,distance_km,is_liaison")}
        rows = sb_get_all("stage_results", f"championship_id=eq.{champ_id}&assist_mask=gt.0&"
                                           f"select=stage_id,event_id,driver_name,time_ms,time_penalty_ms,assist_mask")
        items = []
        for r in rows:
            mask = int(r.get("assist_mask") or 0)
            st = sts.get(r.get("stage_id")) or {}
            ev = evs.get(r.get("event_id")) or {}
            if not (mask & tm.ASSIST_FORBIDDEN) or st.get("is_liaison") or not r.get("driver_name"):
                continue
            if gs.is_dnf_ms(r.get("time_ms"), gs.stage_max_ms(st.get("distance_km"))):
                continue
            rnd = ev.get("round_number") or 0
            applies = rnd >= gs.ASSIST_PENALTY_FROM_ROUND
            items.append({"driver": r["driver_name"], "round": rnd, "event": ev.get("location") or ev.get("name"),
                          "stage_no": st.get("stage_number"), "route": st.get("route_name") or st.get("name"),
                          "assists": [a for a in tm.assist_labels(mask) if a != "ABS"],
                          "applies": applies,
                          "penalty_ms": tm.assist_penalty_ms(r.get("time_ms"), r.get("time_penalty_ms"), mask) if applies else 0})
        items.sort(key=lambda i: (i["driver"].lower(), i["round"], i["stage_no"] or 0))
        return jsonify({"items": items, "penalty_from_round": gs.ASSIST_PENALTY_FROM_ROUND})
    except Exception as e:
        return jsonify({"error": f"{e} (assists.sql ausgefuehrt?)"}), 500


# ── Manuelle Strafen (Gesamtzeit): Tabelle time_penalties (time_penalties.sql), oeffentlich angezeigt ─────────────
def _time_recompute_champ(champ_id):
    import grf_sync as gs
    gs.sync_time_mode(gs.SupabaseClient(SUPABASE_URL, SUPABASE_SVC_KEY), only=champ_id, force=True)


@app.route("/time/penalties", methods=["GET"])
@auth
def time_penalties_list():
    """?championship_id= → Strafen + Auswahl fuer das Formular (Events mit Stages, Fahrernamen aus den Ergebnissen)."""
    champ_id = request.args.get("championship_id", "")
    if not valid_id(champ_id):
        return jsonify({"error": "invalid championship_id"}), 400
    try:
        evs = sb_get_all("events", f"championship_id=eq.{champ_id}&select=id,location,name,round_number&order=round_number.asc")
        sts = sb_get_all("stages", f"championship_id=eq.{champ_id}&select=id,event_id,stage_number,route_name,name&order=stage_number.asc")
        pens = sb_get_all("time_penalties", f"championship_id=eq.{champ_id}&select=id,event_id,stage_id,driver_name,seconds,is_max,reason,created_at&order=created_at.asc")
        names = sorted({r["driver_name"] for r in sb_get_all("event_results", f"championship_id=eq.{champ_id}&select=driver_name") if r.get("driver_name")},
                       key=str.lower)
        ev_by = {e["id"]: e for e in evs}
        st_by = {s["id"]: s for s in sts}
        return jsonify({
            "events": [{"id": e["id"], "round": e.get("round_number"), "name": e.get("location") or e.get("name"),
                        "stages": [{"id": s["id"], "no": s["stage_number"], "route": s.get("route_name") or s.get("name")}
                                   for s in sts if s["event_id"] == e["id"]]} for e in evs],
            "drivers": names,
            "items": [{"id": p["id"], "driver": p["driver_name"], "seconds": p.get("seconds") or 0, "is_max": bool(p.get("is_max")),
                       "reason": p.get("reason"), "round": (ev_by.get(p["event_id"]) or {}).get("round_number"),
                       "event": (ev_by.get(p["event_id"]) or {}).get("location") or (ev_by.get(p["event_id"]) or {}).get("name"),
                       "stage_no": (st_by.get(p.get("stage_id")) or {}).get("stage_number"),
                       "route": (st_by.get(p.get("stage_id")) or {}).get("route_name") or (st_by.get(p.get("stage_id")) or {}).get("name"),
                       "created_at": p.get("created_at")} for p in pens]})
    except Exception as e:
        return jsonify({"error": f"{e} (time_penalties.sql ausgefuehrt?)"}), 500


@app.route("/time/penalties/add", methods=["POST"])
@auth
def time_penalties_add():
    """Body: {championship_id, event_id, stage_id?, driver_name, seconds?, is_max?, reason}
    Sekunden (1..3600) werden ohne CR-Teilung addiert; is_max setzt die Zeit der (Pflicht-)Stage auf deren Maximalzeit.
    Rechnet danach die Gesamtzeit der Championship neu. Der Grund wird oeffentlich angezeigt."""
    b = request.json or {}
    champ_id, ev_id, stage_id = b.get("championship_id"), b.get("event_id"), b.get("stage_id") or None
    driver = str(b.get("driver_name") or "").strip()
    reason = str(b.get("reason") or "").strip()
    is_max = bool(b.get("is_max"))
    try:
        seconds = 0 if is_max else int(b.get("seconds"))
    except (TypeError, ValueError):
        return jsonify({"error": "seconds must be a number"}), 400
    if not valid_id(champ_id) or not valid_id(ev_id) or (stage_id is not None and not valid_id(stage_id)):
        return jsonify({"error": "invalid id"}), 400
    if not driver or len(driver) > 60:
        return jsonify({"error": "driver_name required"}), 400
    if not reason or len(reason) > 120:
        return jsonify({"error": "reason required (max 120 characters)"}), 400
    if is_max and not stage_id:
        return jsonify({"error": "Maximalzeit braucht eine Stage"}), 400
    if not is_max and not (1 <= seconds <= 3600):
        return jsonify({"error": "seconds must be between 1 and 3600"}), 400
    try:
        ch = sb_get("championships", f"id=eq.{champ_id}&select=scoring_mode")
        if not ch or not (SCORING_MODES.get(ch[0].get("scoring_mode")) or {}).get("time_based"):
            return jsonify({"error": "Championship nutzt nicht den Modus Gesamtzeit"}), 400
        if not sb_get("events", f"id=eq.{ev_id}&championship_id=eq.{champ_id}&select=id"):
            return jsonify({"error": "event not in this championship"}), 400
        if stage_id and not sb_get("stages", f"id=eq.{urllib.parse.quote(stage_id, safe='')}&event_id=eq.{ev_id}&select=id"):
            return jsonify({"error": "stage not in this event"}), 400
        if not sb_get("event_results", f"event_id=eq.{ev_id}&driver_name=eq.{urllib.parse.quote(driver, safe='')}&select=id&limit=1"):
            return jsonify({"error": f"{driver}: no result in this event (check the spelling)"}), 400
        row = sb_post("time_penalties", {"championship_id": champ_id, "event_id": ev_id, "stage_id": stage_id,
                                         "driver_name": driver, "seconds": seconds, "is_max": is_max, "reason": reason})
        _time_recompute_champ(champ_id)
        return jsonify({"ok": True, "id": (row[0] if isinstance(row, list) and row else {}).get("id")})
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.route("/time/penalties/delete", methods=["POST"])
@auth
def time_penalties_delete():
    """Body: {championship_id, id} — loescht die Strafe und rechnet die Gesamtzeit neu."""
    b = request.json or {}
    champ_id, pid = b.get("championship_id"), b.get("id")
    if not valid_id(champ_id) or not valid_id(pid):
        return jsonify({"error": "invalid id"}), 400
    try:
        sb_delete("time_penalties", f"id=eq.{pid}&championship_id=eq.{champ_id}")
        _time_recompute_champ(champ_id)
        return jsonify({"ok": True})
    except Exception as e:
        return jsonify({"error": str(e)}), 500
# <<< TOTAL-TIME END


@app.route("/rules/save", methods=["POST"])
@auth
def rules_save():
    """
    Speichert die globalen Championship-Regeln (championship_rules) für
    eine BEREITS EXISTIERENDE Championship. War bisher nur beim initialen
    /championship/create moeglich, nicht nachtraeglich fuer eine schon
    angelegte (z.B. "upcoming") Championship editierbar.
    Loescht bestehende Regeln zuerst, dann neu anlegen (gleiches Muster wie
    /teams/save und /cr/manual-save).
    Body: { championship_id, rules: [{rule_type, is_active, points, description}, ...] }
    """
    body     = request.json or {}
    champ_id = body.get("championship_id")
    rules    = body.get("rules", [])
    if not champ_id:
        return jsonify({"error": "championship_id required"}), 400
    if not valid_id(champ_id):
        return jsonify({"error": "invalid championship_id"}), 400
    try:
        sb_delete("championship_rules", f"championship_id=eq.{champ_id}")
        if rules:
            for r in rules:
                r["championship_id"] = champ_id
            sb_post("championship_rules", rules)
        return jsonify({"ok": True, "saved": len(rules)})
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.route("/rules/<champ_id>", methods=["GET"])
@auth
def rules_get(champ_id):
    """
    Bestehende Regeln einer Championship laden — ueber den service_role-Key
    (nicht den anon-Key), da championship_rules aktuell keine SELECT-Policy
    fuer public hat (gleiches Muster wie /teams/<champ_id>).
    """
    if not valid_id(champ_id):
        return jsonify({"error": "invalid championship_id"}), 400
    try:
        rules = sb_get("championship_rules", f"championship_id=eq.{champ_id}&select=rule_type,is_active,points,description")
        return jsonify(rules)
    except Exception as e:
        return jsonify({"error": str(e)}), 500


# ── Teams ─────────────────────────────────────────────────────────────────────

@app.route("/teams/save", methods=["POST"])
@auth
def teams_save():
    """
    Speichert Teams + Fahrerzuordnungen für eine Championship.
    Löscht bestehende Teams zuerst, dann neu anlegen.
    Body: { championship_id, teams: [{name, color, members: [driver_name,...]}, ...] }
    """
    body    = request.json or {}
    champ   = body.get("championship_id")
    teams   = body.get("teams", [])
    if not champ:
        return jsonify({"error": "championship_id required"}), 400
    if not valid_id(champ):
        return jsonify({"error": "invalid championship_id"}), 400
    try:
        # Bestehende Teams löschen (cascade löscht team_members)
        sb_delete("teams", f"championship_id=eq.{champ}")

        created_teams = []
        for t in teams:
            team_row = sb_post("teams", {
                "championship_id": champ,
                "name":  t.get("name","").strip(),
                "color": t.get("color",""),
            })
            team_id = team_row[0]["id"] if isinstance(team_row, list) else team_row["id"]

            members = [m.strip() for m in t.get("members",[]) if m.strip()]
            if members:
                # HINWEIS: team_members hat KEINE championship_id-Spalte
                # (bestätigt per Railway-Log: PGRST204) — braucht sie auch
                # nicht, haengt schon ueber team_id an einer Championship.
                sb_post("team_members", [{
                    "team_id":     team_id,
                    "driver_name": m,
                } for m in members])

            created_teams.append({"id": team_id, "name": t.get("name"), "members": members})

        return jsonify({"teams": created_teams})
    except Exception as e:
        return jsonify({"error": _err_detail(e)}), 500


@app.route("/teams/<champ_id>", methods=["GET"])
@auth
def teams_get(champ_id):
    """Teams + Mitglieder einer Championship laden."""
    if not valid_id(champ_id):
        return jsonify({"error": "invalid championship_id"}), 400
    try:
        teams = sb_get("teams", f"championship_id=eq.{champ_id}&select=id,name,color,team_members(driver_name)")
        return jsonify(teams)
    except Exception as e:
        return jsonify({"error": str(e)}), 500


# ── Drivers ───────────────────────────────────────────────────────────────────

@app.route("/drivers/search", methods=["GET"])
@auth
def drivers_search():
    """
    Teilstring-Suche gegen die kanonische `drivers`-Tabelle (dieselbe
    Namensbasis, die auch ELO/Standings/event_results verwenden). Genutzt
    fuer die Team-Mitglieder-Zuordnung im Championship Setup, wo man
    Fahrernamen sonst nicht auswaehlen koennte bevor sie in der Championship
    Ergebnisse haben.
    Query: ?q=<teilname>  (mind. 2 Zeichen, sonst leeres Ergebnis)
    Gibt mehrere Treffer zurueck falls der Teilname mehrdeutig ist — die
    Auswahl der richtigen Person passiert im Admin selbst, kein Auto-Match.
    """
    q = request.args.get("q", "").strip()
    if len(q) < 2:
        return jsonify([])
    try:
        # PostgREST ilike-Wildcard: %text% -> muss selbst URL-encoded werden,
        # requests uebernimmt das ueber params.
        r = requests.get(
            f"{SUPABASE_URL}/rest/v1/drivers",
            headers=SB,
            params={
                "name": f"ilike.*{q}*",
                "select": "name",
                "order": "name.asc",
                "limit": "20",
            },
            timeout=10,
        )
        r.raise_for_status()
        return jsonify([row["name"] for row in r.json()])
    except Exception as e:
        return jsonify({"error": str(e)}), 500


# ── Manual Bonuses ────────────────────────────────────────────────────────────

@app.route("/bonus/add", methods=["POST"])
@auth
def bonus_add():
    body = request.json or {}
    for f in ["championship_id","event_id","driver_name","bonus_type","points"]:
        if not body.get(f): return jsonify({"error": f"{f} required"}), 400
    if not valid_id(body["championship_id"]) or not valid_id(body["event_id"]):
        return jsonify({"error": "invalid championship_id or event_id"}), 400
    try:
        sb_post("manual_bonuses", {
            "championship_id": body["championship_id"],
            "event_id":        body["event_id"],
            "driver_name":     body["driver_name"],
            "bonus_type":      body["bonus_type"],
            "bonus_name":      body.get("bonus_name",""),
            "points":          int(body["points"]),
            "note":            body.get("note",""),
        })
        # event_results bonus_points aktualisieren
        driver = body["driver_name"]
        ev_id  = body["event_id"]
        pts    = int(body["points"])
        rows   = sb_get("event_results",
                        f"event_id=eq.{ev_id}&driver_name=eq.{requests.utils.quote(driver)}&select=id,bonus_points,cr_points")
        if rows:
            r = rows[0]
            new_bonus = (r.get("bonus_points") or 0) + pts
            new_total = (r.get("cr_points") or 0) + new_bonus
            sb_patch("event_results", f"id=eq.{r['id']}",
                     {"bonus_points": new_bonus, "total_points": new_total})
        return jsonify({"ok": True})
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.route("/bonus/delete/<bonus_id>", methods=["DELETE"])
@auth
def bonus_delete(bonus_id):
    if not valid_id(bonus_id):
        return jsonify({"error": "invalid bonus_id"}), 400
    try:
        sb_delete("manual_bonuses", f"id=eq.{bonus_id}")
        return jsonify({"deleted": bonus_id})
    except Exception as e:
        return jsonify({"error": str(e)}), 500


# ── Narratives ────────────────────────────────────────────────────────────────

@app.route("/narrative/championship", methods=["POST"])
@auth
def narrative_championship():
    body = request.json or {}
    champ_id = body.get("championship_id")
    if not champ_id: return jsonify({"error": "championship_id required"}), 400
    if not valid_id(champ_id): return jsonify({"error": "invalid championship_id"}), 400
    try:
        sb_patch("championships", f"id=eq.{champ_id}", {"narrative": body.get("narrative","")})
        return jsonify({"ok": True})
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.route("/narrative/event", methods=["POST"])
@auth
def narrative_event():
    body = request.json or {}
    ev_id = body.get("event_id")
    if not ev_id: return jsonify({"error": "event_id required"}), 400
    if not valid_id(ev_id): return jsonify({"error": "invalid event_id"}), 400
    try:
        sb_patch("events", f"id=eq.{ev_id}", {"narrative": body.get("narrative","")})
        return jsonify({"ok": True})
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.route("/event/alter", methods=["POST"])
@auth
def event_alter():
    """
    Erlaubt das nachtraegliche Umbenennen eines Events (z.B. wenn der
    auto-generierte "Rd.N — Location"-Name nicht passt). Gab es bisher
    nirgends, nur /narrative/event existierte fuer Events.
    Body: { event_id, name }
    """
    body  = request.json or {}
    ev_id = body.get("event_id")
    name  = (body.get("name") or "").strip()
    if not ev_id or not name:
        return jsonify({"error": "event_id and name required"}), 400
    if not valid_id(ev_id):
        return jsonify({"error": "invalid event_id"}), 400
    try:
        sb_patch("events", f"id=eq.{ev_id}", {"name": name})
        return jsonify({"ok": True})
    except Exception as e:
        return jsonify({"error": str(e)}), 500


# ── CR MANUAL SAVE ───────────────────────────────────────────────────────────

@app.route("/cr/manual-save", methods=["POST"])
@auth
def cr_manual_save():
    """
    Speichert manuell eingegebene CR-Werte für eine Championship direkt in car_ratings.
    Body: { championship_id, ratings: [{vehicle, cr_value}, ...] }
    """
    body    = request.json or {}
    champ   = body.get("championship_id","").strip()
    ratings = body.get("ratings", [])
    if not champ or not ratings:
        return jsonify({"error": "championship_id and ratings required"}), 400
    if not valid_id(champ):
        return jsonify({"error": "invalid championship_id"}), 400
    try:
        # Alte manuelle CR-Werte fuer diese Championship löschen.
        # HINWEIS: car_ratings hat KEINE cr_set_id-Spalte (bestätigt per
        # Railway-Log: "column car_ratings.cr_set_id does not exist") — das
        # ganze cr_set_id-Konzept fehlt im echten Schema. Fuer die manuelle
        # Direkteingabe pro Championship wird es auch nicht gebraucht, daher
        # hier komplett entfernt statt zu versuchen es nachzubilden.
        sb_url = f"{SUPABASE_URL}/rest/v1/car_ratings"
        r_del = requests.delete(
            sb_url,
            headers=SB,
            params={"championship_id": f"eq.{champ}"},
        )
        if not r_del.ok:
            print(f"[cr_manual_save DELETE ERROR] {r_del.status_code}: {r_del.text}")
            r_del.raise_for_status()
        # Neue einfügen
        rows = [
            {"championship_id": champ, "vehicle": r["vehicle"],
             "cr_value": float(r["cr_value"])}
            for r in ratings if r.get("vehicle") and r.get("cr_value") is not None
        ]
        if rows:
            r_post = requests.post(sb_url, headers=SB, json=rows)
            if not r_post.ok:
                print(f"[cr_manual_save POST ERROR] {r_post.status_code}: {r_post.text}")
                r_post.raise_for_status()
        # (Frühere sb_patch("championships", ..., {"cr_set_id": None}) hier
        # entfernt — championships hat ebenfalls keine cr_set_id-Spalte, war
        # ohnehin wirkungslos/unnötig für die manuelle Eingabe.)
        # /cr/assign hat ein separates, tieferes Problem (siehe Chat) — dort
        # absichtlich nicht mitgefixt, da unklar ob das CR-Set-Feature aktiv
        # genutzt wird und wie es eigentlich funktionieren soll.
        return jsonify({"ok": True, "saved": len(rows)})
    except Exception as e:
        return jsonify({"error": _err_detail(e)}), 500


@app.route("/cr/vehicles", methods=["GET"])
@auth
def cr_vehicles():
    """
    Gibt alle Fahrzeuge (distinct) für eine Championship zurück.
    Query: ?championship_id=xxx
    """
    champ = request.args.get("championship_id","").strip()
    if not champ:
        return jsonify({"error": "championship_id required"}), 400
    if not valid_id(champ):
        return jsonify({"error": "invalid championship_id"}), 400
    try:
        # Fahrzeugliste aus BEIDEN Quellen: stage_results (schon gefahren)
        # UND car_ratings (schon zugewiesen, ggf. VOR Saisonstart ohne
        # Ergebnisse). Nur stage_results allein lässt CR-Zuweisungen für noch
        # nicht gestartete Championships unsichtbar werden, obwohl sie korrekt
        # in car_ratings gespeichert sind — das war der eigentliche Bug hinter
        # "Assign Set tut nichts, Werte bleiben leer/Platzhalter".
        # Multiclass: Fahrzeuge der verknüpften Partner-Championships gehören mit in
        # DIESELBE CR-Liste (ein gemeinsames CR-Set für alle Klassen). Ihre
        # stage_results tragen noch die eigene championship_id (Rohdaten).
        mc_rows = sb_get("championships", f"id=eq.{champ}&select=multiclass_partners")
        partners = [p for p in ((mc_rows[0].get("multiclass_partners") if mc_rows else None) or []) if valid_id(p)]
        ids = ",".join([champ] + partners)
        sr_rows = sb_get_all("stage_results", f"championship_id=in.({ids})&select=vehicle&order=id.asc") if partners \
                  else sb_get("stage_results", f"championship_id=eq.{champ}&select=vehicle")
        cr_rows = sb_get("car_ratings",   f"championship_id=eq.{champ}&select=vehicle,cr_value")
        cr_map  = {r["vehicle"]: r["cr_value"] for r in cr_rows}
        vehicles = sorted({r["vehicle"] for r in sr_rows if r.get("vehicle")} | set(cr_map.keys()))
        return jsonify([{"vehicle": v, "cr_value": cr_map.get(v)} for v in vehicles])
    except Exception as e:
        return jsonify({"error": str(e)}), 500


# ── Vehicle Classes (statische Referenzliste, siehe vehicle_classes_data.py) ──

@app.route("/vehicles/classes", methods=["GET"])
@auth
def vehicles_classes():
    """
    Statische Klasse->Fahrzeug-Liste (vehicle_classes_data.py, aus
    vehicles_by_class.csv). Genutzt im Championship Setup, damit CR-Werte
    ueber ein Dropdown ausgewaehlt statt frei getippt werden (verhindert
    Namens-Mismatches gegenueber echten RaceNet/stage_results-Werten).

    Ohne Query-Param: gibt alle Klassennamen zurueck (fuer das Klassen-Dropdown).
    Mit ?class=<Name>: gibt nur die Fahrzeuge dieser einen Klasse zurueck.

    HINWEIS: einige Fahrzeuge tauchen absichtlich in mehreren Klassen auf
    (z.B. Rally2 + WRC2/WRC3/WRC4, siehe vehicle_classes_data.py-Docstring) —
    kein Bug, noch nicht dedupliziert, betrifft nur aktuell ungenutzte
    moderne Klassen.
    """
    cls = request.args.get("class", "").strip()
    if cls:
        if cls not in VEHICLE_CLASSES:
            return jsonify({"error": f"unknown class '{cls}'"}), 404
        return jsonify(VEHICLE_CLASSES[cls])
    return jsonify(sorted(VEHICLE_CLASSES.keys()))


# ── ELO CLUBS ────────────────────────────────────────────────────────────────

@app.route("/elo/clubs", methods=["GET"])
@auth
def elo_clubs():
    """
    Lädt alle Clubs des verknüpften RaceNet-Dummy-Accounts.
    Gibt [{id, name}] zurück — wird im Admin-Tab für die ELO-Club-Auswahl genutzt.
    Fallback: distinct club_ids aus der championships-Tabelle in Supabase.
    """
    racenet_error = None
    result = []

    # Versuch 1: RaceNet live
    try:
        client = RacenetClient()
        clubs  = client.get_active_clubs()
        for c in clubs:
            club_id   = str(c.get("clubID") or c.get("id") or "")
            club_name = (c.get("clubSettings") or c.get("settings") or {}).get("name") \
                        or c.get("clubName") or c.get("name") or f"Club {club_id}"
            if club_id:
                result.append({"id": club_id, "name": club_name})
    except Exception as e:
        racenet_error = str(e)

    # Fallback: club_ids aus Supabase championships
    if not result:
        try:
            rows = sb_get("championships", "select=club_id,name&order=start_date.desc")
            seen = {}
            for r in rows:
                cid = str(r.get("club_id") or "")
                if cid and cid not in seen:
                    seen[cid] = r.get("name", f"Club {cid}")
            # Nutze club_id als ID, championship-Name als Hinweis
            for cid, cname in seen.items():
                result.append({"id": cid, "name": f"Club {cid}", "note": cname})
        except Exception as e2:
            if not result:
                err = racenet_error or str(e2)
                return jsonify({"error": f"RaceNet: {err}"}), 500

    return jsonify(result)


# ── ELO UPDATE ───────────────────────────────────────────────────────────────

def _maybe_refresh_driver_stats_summary(log):
    """
    Berechnet beste Platzierung / DNF-Rate / Club-Zugehörigkeit pro Fahrer
    neu und schreibt sie in driver_stats_summary — aber NUR, wenn das heute
    noch nicht passiert ist (Egress-Fix, Session 10, nach Owner-Meldung
    ~160MB/Tag Gesamt-Egress: diese Zahlen wurden bisher bei JEDEM
    ELO-Rankings-Seitenbesuch live aus der kompletten, unbegrenzten
    event_results-Historie im Frontend berechnet — der eigentliche Hebel
    ist nicht "weniger Daten pro Abruf", sondern "ein Abruf pro Tag statt
    ein Abruf pro Website-Besuch").

    Bewusst ALLE event_results (kein 90-Tage-Fenster wie beim normalen
    Delta-Sync weiter oben in elo_update()) — "beste Platzierung
    jemals"/"DNF-Rate insgesamt"/"je gefahrene Clubs" sollen die komplette
    Fahrer-Historie widerspiegeln, nicht nur die letzten 90 Tage. Läuft
    trotzdem nur 1x/Tag, nicht bei jedem der alle-10-Minuten-Sync-Läufe.
    """
    existing = sb_get("driver_stats_summary", "select=updated_at&order=updated_at.desc&limit=1")
    today_str = datetime.now(timezone.utc).date().isoformat()
    if existing and str(existing[0].get("updated_at", ""))[:10] == today_str:
        log("Driver stats summary already refreshed today, skipping.")
        return

    log("Refreshing driver stats summary (once-daily, full history scan)...")
    all_results = sb_get_all("event_results", "select=driver_name,event_id,position,is_dnf,is_invalid")
    all_events  = sb_get_all("events", "select=id,club_id,championship_id")
    # Fallback: aeltere Events haben evtl. kein club_id -> ueber die Championship zuordnen
    champ_club  = {c["id"]: c.get("club_id") for c in sb_get_all("championships", "select=id,club_id")}
    event_club  = {e["id"]: (e.get("club_id") or champ_club.get(e.get("championship_id"))) for e in all_events}

    stats = {}
    for r in all_results:
        name = r.get("driver_name")
        if not name or r.get("is_invalid"):   # Multiclass: nicht zählender Doppelstarter-Lauf
            continue
        s = stats.setdefault(name, {"best": None, "dnf": 0, "total": 0, "clubs": set()})
        s["total"] += 1
        if r.get("is_dnf"):
            s["dnf"] += 1
        else:
            pos = r.get("position")
            if pos is not None and (s["best"] is None or pos < s["best"]):
                s["best"] = pos
        club_id = event_club.get(r.get("event_id"))
        if club_id:
            s["clubs"].add(str(club_id))

    now_iso = datetime.now(timezone.utc).isoformat()
    rows = [{
        "driver_name":   name,
        "best_position": s["best"],
        "dnf_count":     s["dnf"],
        "total_starts":  s["total"],
        "club_ids":      ",".join(sorted(s["clubs"])),
        "updated_at":    now_iso,
    } for name, s in stats.items()]

    if rows:
        sb_upsert_all("driver_stats_summary", rows, on_conflict="driver_name")
    log(f"Driver stats summary refreshed: {len(rows)} driver(s).")


@app.route("/elo/update", methods=["POST"])
@auth
def elo_update():
    """
    Führt echten ELO-Update durch.
    Body: { club_ids: ["23799", "23834"], force_reset: false }

    Liest event_results aus Supabase (chronologisch nach event start_date),
    baut RawEvent-Objekte und verarbeitet sie mit elo_pipeline.
    Speichert Ergebnisse in elo_ratings Tabelle.
    """
    import json, sys, os
    sys.path.insert(0, os.path.dirname(__file__))

    body       = request.json or {}
    club_ids   = body.get("club_ids", [])
    force      = body.get("force_reset", False)

    if not club_ids:
        return jsonify({"error": "club_ids required"}), 400

    # Egress-Diagnose: pro Aufruf zurücksetzen, damit die Aufschlüsselung am
    # Ende nur DIESEN Lauf zeigt, nicht die Lebensdauer des Prozesses.
    _read_log.clear()

    try:
        from elo_engine   import Rating
        from elo_pipeline import RawEvent, process_racenet_events, summarize_track
        from elo_state    import EloState
        from elo_categories import build_lookups

        log_lines = []
        def log(msg):
            log_lines.append(msg)

        log(f"Starting ELO update for clubs: {', '.join(club_ids)}")

        # Surface (Location) + Vehicle (Drivetrain/Era) Lookups — statische
        # Dateien, EA WRC bekommt keine Updates mehr, Autos/Locations ändern
        # sich nie wieder. Liegen neben elo_categories.py.
        lookup_dir     = os.path.dirname(os.path.abspath(__file__))
        surface_path   = os.path.join(lookup_dir, "category_lookups_surface.json")
        vehicle_path   = os.path.join(lookup_dir, "category_lookups_vehicles.json")
        lookups = build_lookups(surface_path, vehicle_path)
        log(f"Lookups geladen: {len(lookups.surface_by_location)} Locations, "
            f"{len(lookups.vehicle_meta)} Fahrzeuge")

        # State aus Supabase laden
        state_rows = sb_get("elo_state", "select=*&limit=1")
        if state_rows and not force:
            state = EloState.from_dict(json.loads(state_rows[0]["state_json"]))
            log(f"Loaded existing ELO state ({len(state.processed_event_ids)} events already processed)")
        else:
            state = EloState(profile_name="grf")
            log("Starting fresh ELO state")

        # ── Championships chronologisch laden ─────────────────────────────
        # Session 8 (Egress-Notfall, 83%+ verbraucht): bei Delta-Syncs
        # (force=False, der absolute Regelfall — force_reset läuft nur
        # manuell) NUR Championships der letzten RECENT_WINDOW_DAYS laden,
        # statt jedes Mal die KOMPLETTE Historie (243 Championships/857
        # Events/829 Result-Sets). Bereits verarbeitete Events werden über
        # state.processed_event_ids ohnehin übersprungen — sie bei jedem
        # 15/30/60-Minuten-Takt erneut aus Supabase zu laden, nur um sie
        # dann zu ignorieren, war der dominante, unnötige Egress-Posten.
        # 90 Tage Fenster ist bewusst großzügig über der 6-Wochen-
        # Inaktivitätsschwelle (INACTIVE_WEEKS weiter unten) gewählt: jeder
        # Fahrer, der die Schwelle überschreitet, fällt erst nach 90 Tagen
        # aus dem Fenster — und wird garantiert VORHER schon von einem der
        # vielen Läufe dazwischen korrekt auf inaktiv gesetzt, bevor er aus
        # dem Fenster rausfällt. force_reset (explizite Neuaufbau-Anfrage)
        # lädt weiterhin ausnahmslos ALLES, unverändert wie bisher.
        from datetime import date, timedelta
        RECENT_WINDOW_DAYS = 90

        champ_params = "select=id,club_id,name,start_date,end_date&order=start_date.asc"
        if not force:
            cutoff = (date.today() - timedelta(days=RECENT_WINDOW_DAYS)).isoformat()
            champ_params += f"&end_date=gte.{cutoff}"

        champ_rows = sb_get("championships", champ_params)
        champ_rows = [c for c in champ_rows if str(c.get("club_id","")) in club_ids]
        log(f"Found {len(champ_rows)} championships across clubs"
            + ("" if force else f" (delta sync, last {RECENT_WINDOW_DAYS}d only)"))

        # ── Events laden: pro Championship chronologisch nach round_number ─
        # Wir speichern (champ_start_date, round_number, RawEvent) für globale Sortierung
        raw_events_with_date = []
        # driver_last_event_date kommt seit dem Egress-Fix (Session 10) NICHT
        # mehr aus einem Rescan von event_results, sondern aus state (siehe
        # elo_state.py — wird von process_racenet_events()/mark_driver_seen()
        # pro Event mitgepflegt, sobald es einmal verarbeitet wurde).

        # ── Events + Ergebnisse in Batches bulk-laden statt N+1 Einzel-Reads ──
        # Vorher: 1 sb_get() pro Championship (Events) + 1 sb_get() pro
        # abgeschlossenem Event (Results) — bei 822 Events across alle Clubs
        # bis zu ~1064 sequenzielle HTTP-Roundtrips, dominanter Grund für die
        # 120s-Timeouts trotz des Bulk-Upsert-Fixes auf der Schreibseite.
        # Jetzt: gebündelt über PostgREST's `in.()`-Filter in Batches von 100
        # IDs (URL bleibt bei den kurzen ID-Strings dieses Schemas komfortabel
        # unter jedem Längenlimit), sb_get_all() paginiert innerhalb jedes
        # Batches automatisch falls >1000 Zeilen zurückkommen.
        BATCH = 100

        champ_ids_list = [c["id"] for c in champ_rows]
        all_events = []
        for i in range(0, len(champ_ids_list), BATCH):
            id_list = ",".join(str(x) for x in champ_ids_list[i:i + BATCH])
            all_events.extend(sb_get_all(
                "events",
                f"championship_id=in.({id_list})&select=id,championship_id,name,"
                f"location,status,start_date,end_date,round_number&"
                f"order=championship_id.asc,round_number.asc"
            ))
        log(f"Found {len(all_events)} events across {len(champ_rows)} championships")

        events_by_champ: dict = {}
        for ev in all_events:
            events_by_champ.setdefault(ev["championship_id"], []).append(ev)

        # Composite raw event_id + Event-Datum lassen sich schon aus den
        # (billigen) Events-Metadaten ableiten, ganz OHNE event_results.
        # Damit kann VOR dem teuren event_results-Fetch gefiltert werden,
        # welche Events überhaupt noch unverarbeitet sind.
        ev_meta_by_id: dict = {}   # {ev["id"]: (raw_event_id, ev_end, champ, ev)}
        for champ in champ_rows:
            champ_id    = champ["id"]
            champ_start = champ.get("start_date") or ""
            for ev in events_by_champ.get(champ_id, []):
                if ev.get("status", 0) != 2:
                    continue
                ev_id = ev["id"]
                raw_event_id = f"{champ['club_id']}:{champ_id}:{ev_id}"
                ev_end = (ev.get("end_date") or ev.get("start_date") or
                          champ.get("end_date") or champ_start or "")
                ev_meta_by_id[ev_id] = (raw_event_id, ev_end, champ, ev)

        # ── Egress-Fix (Session 10) ─────────────────────────────────────────
        # Vorher: ALLE Completed-Events im (bei Delta-Syncs: 90-Tage-)Fenster
        # wurden bei JEDEM Lauf komplett neu aus event_results geladen — der
        # Skip bereits verarbeiteter Events passierte erst intern in
        # process_racenet_events() (elo_pipeline.py), also NACHDEM das
        # Egress schon verbraucht war. Jetzt: state.is_event_processed()
        # bereits hier prüfen, VOR dem Fetch. Im Regelfall (kein neues Event
        # seit dem letzten 10-Minuten-Lauf) ist completed_event_ids dadurch
        # leer — 0 Zeilen event_results statt der kompletten Fenster-Historie.
        completed_event_ids = [
            ev_id for ev_id, (raw_id, _, _, _) in ev_meta_by_id.items()
            if force or not state.is_event_processed(raw_id)
        ]

        results_by_event: dict = {}
        for i in range(0, len(completed_event_ids), BATCH):
            id_list = ",".join(str(x) for x in completed_event_ids[i:i + BATCH])
            rows = sb_get_all(
                "event_results",
                f"event_id=in.({id_list})&select=event_id,driver_name,position,"
                f"vehicle,is_dnf&order=event_id.asc,position.asc"
            )
            for r in rows:
                results_by_event.setdefault(r["event_id"], []).append(r)
        log(f"Loaded event_results for {len(completed_event_ids)} new/unprocessed "
            f"events (of {len(ev_meta_by_id)} completed in window) in "
            f"{-(-len(completed_event_ids) // BATCH) if completed_event_ids else 0} batch(es)")

        for ev_id, (raw_event_id, ev_end, champ, ev) in ev_meta_by_id.items():
            if ev_id not in completed_event_ids:
                continue  # bereits verarbeitet (state.processed_event_ids) — nichts zu tun

            results = results_by_event.get(ev_id, [])
            if not results:
                continue

            finishers = []
            dnf_list  = []
            for r in results:
                driver  = r.get("driver_name","")
                rank    = r.get("position")
                vehicle = r.get("vehicle","Unknown")
                is_dnf  = r.get("is_dnf", False)
                if not driver:
                    continue
                if is_dnf:
                    dnf_list.append((driver, vehicle, driver))
                elif rank:
                    finishers.append((driver, rank, vehicle, driver))

            if not finishers and not dnf_list:
                continue

            raw_event = RawEvent(
                event_id=raw_event_id,
                location=ev.get("location") or ev.get("name",""),
                finishers=finishers,
                dnf_drivers=dnf_list,
                event_date=ev_end,
            )
            champ_start = champ.get("start_date") or ""
            raw_events_with_date.append((champ_start, ev.get("round_number", 0), raw_event))

        # Global chronologisch sortieren: erst nach Championship-Startdatum, dann Round
        raw_events_with_date.sort(key=lambda x: (x[0] or "", x[1]))
        raw_events = [x[2] for x in raw_events_with_date]
        log(f"Loaded {len(raw_events)} completed events to process (chronological order)")

        # ── ELO berechnen ─────────────────────────────────────────────────
        if force:
            state = EloState(profile_name="grf")
            # Sequenziell + chronologisch (nicht Batch) für Force Reset
            logs = process_racenet_events(state, raw_events, lookups)
            log(f"Sequential fit complete: {len(logs)} events processed")
        else:
            logs = process_racenet_events(state, raw_events, lookups)
            log(f"Delta update: {len(logs)} new events processed")

        drivers_updated = len(state.ratings.get("overall", {}))
        log(f"Processed {drivers_updated} drivers")

        # ── Inaktivitäts-STATUS setzen (KEIN Zahlen-Verfall mehr) ──────────
        # Bis Session 6: hier lief zusätzlich ein mu/sigma-"Decay" (mu Richtung
        # 1500, sigma bis auf 350 aufgeblasen). ENTFERNT in dieser Session,
        # aus zwei Gründen:
        #   1) Echter Bug gefunden: die Sigma-Formel (sigma *= 1.02**weeks_inactive)
        #      wurde bei JEDEM /elo/update-Lauf auf den bereits vom letzten Lauf
        #      inflierten Wert erneut angewendet, nicht wiederholungssicher
        #      (nicht idempotent). Da grf_sync.py /elo/update bei JEDEM
        #      Sync-Durchlauf aufruft (auch ohne neue Events, absichtlich, siehe
        #      Kommentar dort), potenziert sich der Fehler bei einem 10-Minuten-
        #      Cron: sigma erreicht die 350er-Obergrenze binnen ~5 Läufen (unter
        #      einer Stunde!), selbst wenn ein Fahrer erst wenige Wochen inaktiv
        #      ist. Ergebnis: JEDER ausreichend lange inaktive Fahrer landet
        #      irgendwann exakt beim selben Conservative Rating (975 bei
        #      mu-Baseline=1500), unabhängig von seinem früheren Karriere-Niveau
        #      — ein Top10-Allzeit-Fahrer sah am Ende identisch aus wie ein
        #      mittelmäßiger Fahrer nach derselben Pausenlänge.
        #   2) Eigentlich unnötig: die Standard-Ansicht ist ohnehin "Active
        #      Only" — ein reines an/aus-Flag reicht aus, damit inaktive Fahrer
        #      aus der Standardansicht verschwinden, ohne dass ihre Zahl
        #      dafür aktiv kaputtgehen muss. Bei Rückkehr eines Fahrers bleibt
        #      sein Rating jetzt an der Stelle, wo er es verlassen hat, statt
        #      künstlich Richtung Baseline gewandert zu sein.
        from datetime import date
        INACTIVE_WEEKS  = 6     # final entschieden (Session 7). Der ältere,
                                 # separate 20-Events-Mechanismus in
                                 # elo_state.py (update_inactivity()) wurde
                                 # in dieser Session komplett entfernt —
                                 # driver_inactive wird jetzt AUSSCHLIESSLICH
                                 # hier gesetzt.
        today = date.today()

        overall_ratings = state.ratings.get("overall", {})
        # Nur Übergänge loggen (aktiv→inaktiv oder umgekehrt), nicht mehr alle
        # ~2219 Fahrer bei jedem Lauf. Der vorherige Fix (ein print() statt N)
        # hat das Problem NICHT gelöst — Railway zählt vermutlich Zeilen im
        # Ausgabestrom (newline-getrennt), nicht Python-print()-Aufrufe, daher
        # blieb die tatsächliche Zeilenzahl identisch. Diesmal wird die Zahl
        # der Zeilen selbst reduziert: im Normalfall ändern pro Lauf nur eine
        # Handvoll Fahrer ihren Status, nicht alle. Zähler für alle Kategorien
        # bleiben trotzdem vollständig sichtbar (no_date/active/inactive-Summe).
        transition_log = []
        no_date_count = 0
        for driver_name in overall_ratings.keys():
            last_date_str = state.driver_last_event_date.get(driver_name)
            if not last_date_str:
                no_date_count += 1
                continue
            try:
                last_date = date.fromisoformat(last_date_str[:10])
            except Exception:
                continue
            days_inactive   = (today - last_date).days
            weeks_inactive  = days_inactive / 7.0
            is_now_inactive = weeks_inactive >= INACTIVE_WEEKS
            was_inactive    = state.driver_inactive.get(driver_name, False)

            if is_now_inactive != was_inactive:
                transition_log.append(
                    f"  {driver_name}: last={last_date_str[:10]} days={days_inactive} "
                    f"{'active → INACTIVE' if is_now_inactive else 'INACTIVE → active'}"
                )
            state.driver_inactive[driver_name] = is_now_inactive
            # KEIN mu/sigma/k_sigma-Zugriff mehr hier -- Ratings bleiben exakt
            # so eingefroren, wie sie beim letzten echten Event des Fahrers
            # waren, bis er wieder fährt. Gilt automatisch für ALLE Tracks
            # (overall + surface:*/era:*/drivetrain:*), weil an deren
            # Zahlen gar nichts mehr angefasst wird.

        print(f"\n[INACTIVITY LOG] {len(overall_ratings)} drivers checked, "
              f"{no_date_count} no date, {len(transition_log)} status change(s)")
        if transition_log:
            print("\n".join(sorted(transition_log)))

        # Summaries nach Decay neu berechnen (inkl. inaktive)
        summaries = summarize_track(state, "overall", include_inactive=True)
        if summaries:
            top = [s for s in summaries if not s.is_inactive]
            if top:
                log(f"Top rated (active): {top[0].display_name} ({top[0].conservative_rating:.0f})")
            log(f"Top rated (overall): {summaries[0].display_name} ({summaries[0].conservative_rating:.0f})")

        inactive_count = sum(1 for s in summaries if s.is_inactive)
        log(f"Inactive drivers (>{INACTIVE_WEEKS}w): {inactive_count}")

        # ── State in Supabase speichern ───────────────────────────────────
        state_json = json.dumps(state.to_dict())
        existing   = sb_get("elo_state", "select=id&limit=1")
        if existing:
            sb_patch("elo_state", f"id=eq.{existing[0]['id']}", {"state_json": state_json})
        else:
            requests.post(
                f"{SUPABASE_URL}/rest/v1/elo_state",
                headers=SB, json={"state_json": state_json}
            )

        # ── Ratings in drivers Tabelle schreiben (Bulk-Upsert statt N PATCHes) ──
        driver_names_in_db = {r["name"] for r in sb_get_all("drivers", "select=name")}
        matched   = 0
        unmatched = []
        upsert_rows = []
        for summary in summaries:
            elo_val = round(summary.conservative_rating, 1)
            if summary.display_name not in driver_names_in_db:
                unmatched.append(summary.display_name)
                continue
            upsert_rows.append({
                "name":            summary.display_name,
                "elo":             elo_val,
                "elo_mu":          round(summary.mu, 2),
                "elo_sigma":       round(summary.sigma, 2),
                "elo_k_sigma":     round(summary.k_sigma, 2),
                "elo_events":      summary.events_played,
                "elo_provisional": summary.is_provisional,
                "elo_inactive":    summary.is_inactive,
            })
            matched += 1
        sb_upsert_all("drivers", upsert_rows, on_conflict="name")
        log(f"ELO written: {matched} matched, {len(unmatched)} unmatched")
        if unmatched:
            log(f"Unmatched (not in drivers table): {', '.join(unmatched[:10])}")

        # ── Package 4: alle ANDEREN Tracks (surface:*/era:*/drivetrain:*) in
        # driver_track_ratings schreiben — "overall" bleibt wie bisher in
        # der drivers-Tabelle, das hier ist zusätzlich, kein Ersatz. ─────────
        track_upsert_rows = []
        for track_name in state.all_tracks():
            if track_name == "overall":
                continue   # bleibt exklusiv in der drivers-Tabelle, wie bisher
            track_summaries = summarize_track(state, track_name, include_inactive=True)
            for summary in track_summaries:
                if summary.display_name not in driver_names_in_db:
                    continue   # gleiche Matching-Logik wie beim "overall"-Sync oben
                track_upsert_rows.append({
                    "driver_name":     summary.display_name,
                    "track":           track_name,
                    "elo":             round(summary.conservative_rating, 1),
                    "elo_mu":          round(summary.mu, 2),
                    "elo_sigma":       round(summary.sigma, 2),
                    "elo_k_sigma":     round(summary.k_sigma, 2),
                    "elo_events":      summary.events_played,
                    "elo_provisional": summary.is_provisional,
                    "elo_inactive":    summary.is_inactive,
                })
        if track_upsert_rows:
            sb_upsert_all("driver_track_ratings", track_upsert_rows, on_conflict="driver_name,track")
        log(f"Track ratings written: {len(track_upsert_rows)} rows across "
            f"{len(state.all_tracks()) - 1} tracks (excl. overall)")

        # ── Tages-Snapshot für "Delta 7 Tage" schreiben ─────────────────────
        # EIN Eintrag pro Fahrer pro Tag (on_conflict auf driver_name+
        # snapshot_date) — bei mehreren Läufen am selben Tag überschreibt der
        # neueste den Tageswert, kein Duplikat, keine unnötig wachsende
        # Tabelle. Nutzt dieselben bereits berechneten Werte wie der
        # drivers-Upsert oben, keine zusätzliche Berechnung nötig.
        today_str = date.today().isoformat()
        history_rows = [
            {"driver_name": r["name"], "elo": r["elo"], "elo_mu": r["elo_mu"],
             "snapshot_date": today_str}
            for r in upsert_rows
        ]
        sb_upsert_all("elo_history", history_rows, on_conflict="driver_name,snapshot_date")
        log(f"ELO history snapshot written: {len(history_rows)} drivers, date={today_str}")

        # Egress-Fix (Session 10): beste Platzierung/DNF-Rate/Club-
        # Zugehörigkeit werden hier mit erledigt statt live im Frontend —
        # intern selbst wieder auf einmal-pro-Tag gegated, s. Funktion oben.
        _maybe_refresh_driver_stats_summary(log)

        # Egress-Diagnose (Owner-Meldung, ~140MB/Tag trotz vorheriger Fixes):
        # echte Aufschlüsselung nach Tabelle statt Schätzung — steht in den
        # Railway-Logs von grf_sync.py (das die /elo/update-Response
        # protokolliert), zeigt für DIESEN Lauf, welche Tabelle wie viele
        # Bytes/Zeilen tatsächlich verursacht hat.
        by_table: dict = {}
        for table, nbytes, nrows in _read_log:
            e = by_table.setdefault(table, {"bytes": 0, "rows": 0, "calls": 0})
            e["bytes"] += nbytes
            e["rows"]  += nrows
            e["calls"] += 1
        total_bytes = sum(e["bytes"] for e in by_table.values())
        log(f"📊 Egress this run: {total_bytes/1024:.1f} KB total")
        for table, e in sorted(by_table.items(), key=lambda x: -x[1]["bytes"]):
            log(f"     {table}: {e['bytes']/1024:.1f} KB ({e['rows']} rows, {e['calls']} calls)")

        log(f"✓ ELO update complete. {drivers_updated} drivers updated.")
        return jsonify({
            "ok": True, "log": log_lines, "drivers": drivers_updated,
            "egress_kb": round(total_bytes / 1024, 1),
            "egress_by_table": {t: {"kb": round(e["bytes"]/1024, 1), "rows": e["rows"], "calls": e["calls"]}
                                 for t, e in by_table.items()},
        })

    except Exception as e:
        import traceback
        return jsonify({"error": str(e), "trace": traceback.format_exc()}), 500


# ── Team Sign-up + Wünsche (Teamed) ───────────────────────────────────────────
# Eigenes Modul team_signup.py (liegt neben dieser Datei), s.
# claude/team_lottery_concept.md und team_signup.sql.
import team_signup
team_signup.register_routes(app, {
    "sb_get": sb_get, "sb_post": sb_post, "sb_patch": sb_patch, "sb_delete": sb_delete,
    "auth": auth, "err_detail": _err_detail,
})

# ── Team-Auslosung (Teamed): Vorschau + Speichern ─────────────────────────────
# Eigenes Modul team_draw.py (nutzt team_lottery.py + team_signup.py, alle drei muessen
# neben dieser Datei liegen), s. team_draw.sql fuer die Protokoll-Tabelle.
import team_draw
team_draw.register_routes(app, {
    "sb_get": sb_get, "sb_post": sb_post, "sb_delete": sb_delete,
    "auth": auth, "err_detail": _err_detail,
})

# ── Diagnose: RaceNet-Rohdaten eines Events (nur lesen) ───────────────────────
# Eigenes Modul raw_inspect.py (neben dieser Datei). Zeigt, welche Stage-Felder RaceNet liefert.
import raw_inspect
raw_inspect.register_routes(app, {"auth": auth, "err_detail": _err_detail})

# Einmaliger Nachtrag route_id/route_name/distance_km fuer bestehende Stages (route_backfill.py,
# Spalten per route_columns.sql).
import route_backfill
route_backfill.register_routes(app, {"auth": auth, "err_detail": _err_detail,
                                     "sb_get_all": sb_get_all, "sb_patch": sb_patch})

# ── Start ─────────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    app.run(host="0.0.0.0", port=port)

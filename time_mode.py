"""
time_mode.py — Wertung "Gesamtzeit" (Paris–Dakar). Reine Rechenfunktionen, keine DB, keine Netzwerk-Aufrufe.

Regeln (Owner, Stand 16.12.2026):
  * Niedrigste Gesamtzeit gewinnt, keine Eventpunkte.
  * SS: (Zeit − Strafe) ÷ CR + Strafe.  Die Spielstrafe wird NICHT durch das CR geteilt.
  * Liaison (L): Fahrzeit zaehlt nicht. Gewertet wird Strafe + Ueberschreitung des Limits
    (Zeit − Strafe − Limit, sekundengenau, mind. 0), hoechstens die Maximalzeit der Stage-Laenge.
    Die Spielstrafe zaehlt NICHT zum Limit, wird aber addiert.
  * Ausfall-Eintrag (Zeit = Maximalzeit) oder fehlender Eintrag (SS und L): Maximalzeit, ohne CR.
  * Neues Auto +10 min (erstes frei, Rueckkehr zu einem schon genutzten Auto frei).
  * Doppelstarter (Event in beiden Clubs/Klassen gefahren): Regel worst/best/both, Standard worst.
  * Fahrhilfen (ab einer Runde, die grf_sync festlegt): Automatikgetriebe oder TC auf einer SS = +10 % der
    Fahrzeit (Zeit − Spielstrafe) auf diese Stage, einmal pro Stage, NICHT durch das CR geteilt. ABS ist erlaubt.
    Keine Strafe auf Liaisons und auf Ausfall-/Maximalzeit-Eintraegen.
  * Manuelle Strafen (Admin, Tabelle time_penalties): Sekunden werden ohne CR-Teilung zur Event-Zeit addiert (auf
    ein Event oder eine Stage bezogen); "Maximalzeit" setzt die Zeit EINER Stage auf deren Maximalzeit (nie besser als
    der gewertete Lauf, Finisher-Status und Autos bleiben unveraendert). Gelten fuer alle Laeufe des Fahrers im Event.
"""
from __future__ import annotations

CAR_CHANGE_MS = 10 * 60 * 1000

# RaceNet-Codes im Feld "assists" (Bitmaske, gemessen 21.12.2026): 1 = Automatik, 2 = TC, 4 = ABS
ASSIST_AT, ASSIST_TC, ASSIST_ABS = 1, 2, 4
ASSIST_FORBIDDEN = ASSIST_AT | ASSIST_TC
ASSIST_PENALTY_PCT = 0.10
ASSIST_NAMES = {ASSIST_AT: "AT", ASSIST_TC: "TC", ASSIST_ABS: "ABS"}


def assists_to_mask(assists) -> int:
    """RaceNet "assists" (Liste von Codes, z.B. [1,4]) → Bitmaske. Leer/ungueltig → 0."""
    mask = 0
    if isinstance(assists, (list, tuple)):
        for a in assists:
            if isinstance(a, int) and not isinstance(a, bool) and 0 < a <= 0x4000:
                mask |= a
    return mask


def assist_labels(mask) -> list:
    """Bitmaske → Namen der gesetzten Hilfen ('AT', 'TC', 'ABS'; unbekannte Bits als '?<code>')."""
    m = int(mask or 0)
    out = [n for bit, n in ASSIST_NAMES.items() if m & bit]
    rest = m & ~(ASSIST_AT | ASSIST_TC | ASSIST_ABS)
    b = 1
    while rest:
        if rest & 1 and b not in ASSIST_NAMES:
            out.append(f"?{b}")
        rest >>= 1
        b <<= 1
    return out


def assist_penalty_ms(time_ms, penalty_ms, assist_mask) -> int:
    """Strafe fuer verbotene Hilfen auf EINER SS: 10 % der Fahrzeit (Zeit − Spielstrafe), einmal, ohne CR.
    0, wenn keine verbotene Hilfe (Automatik/TC) gesetzt ist."""
    if time_ms is None or not (int(assist_mask or 0) & ASSIST_FORBIDDEN):
        return 0
    t = int(time_ms)
    pen = max(0, min(int(penalty_ms or 0), t))
    return int(round((t - pen) * ASSIST_PENALTY_PCT))


def penalty_to_ms(value) -> int:
    """RaceNet timePenalty ("00:00:06", "00:01:40", evtl. mit Millisekunden) → ms. Leer/ungueltig → 0."""
    if value in (None, ""):
        return 0
    try:
        t = str(value).strip().lstrip("+")
        frac_ms = 0
        if "." in t:
            t, frac = t.split(".", 1)
            frac_ms = int(round(float("0." + frac) * 1000))
        sec = 0
        for part in t.split(":"):
            sec = sec * 60 + int(part)
        return sec * 1000 + frac_ms
    except (TypeError, ValueError):
        return 0


def scored_stage_ms(time_ms, penalty_ms, cr, is_liaison, limit_ms, max_ms, is_max_entry=False):
    """Gewertete Zeit einer Stage → (scored_ms | None, real).
    real=False: kein echter Lauf (fehlender Eintrag oder Ausfall-Eintrag → Maximalzeit).
    scored_ms=None nur, wenn die Maximalzeit gebraucht wird, aber unbekannt ist (keine Streckenlaenge)."""
    if time_ms is None:
        return max_ms, False
    if is_max_entry:
        return (max_ms if max_ms is not None else time_ms), False
    pen = max(0, min(int(penalty_ms or 0), int(time_ms)))
    if is_liaison:
        over = 0 if limit_ms is None else max(0, int(time_ms) - pen - int(limit_ms))
        scored = pen + over
        if max_ms is not None:
            scored = min(scored, max_ms)
        return scored, True
    cr = cr if cr and cr > 0 else 1.0
    return int(round((int(time_ms) - pen) / cr)) + pen, True


def compute_event_runs(stages: list, results: list, cr_of, rule: str = "worst", assist_penalty: bool = False,
                       penalties: list | None = None) -> list:
    """Ergebnis eines Events in der Gesamtzeit-Wertung.

    stages:  [{no, max_ms, is_liaison, limit_ms}, ...] in Stage-Reihenfolge
    results: [{stage_no, driver_name, src, vehicle, time_ms, time_penalty_ms, driver_id, platform, is_max}, ...]
             is_max = True, wenn der Eintrag RaceNets Ausfall-/Maximalzeit ist (Zeit = Maximalzeit der Strecke)
    cr_of:   Funktion vehicle -> CR (Standard 1.0)
    rule:    worst | best | both (Doppelstarter)
    assist_penalty: True → Automatik/TC auf einer SS kostet +10 % (results[].assist_mask), s. assist_penalty_ms
    penalties: manuelle Strafen [{driver_name, stage_no | None, seconds, is_max}, ...] (Admin), s. Modul-Doku

    Stages, auf denen NIEMAND einen Eintrag hat (noch nicht gefahren), zaehlen nicht; fehlt einem Fahrer der
    Eintrag auf einer Stage, auf der andere gefahren sind, zaehlt dort die Maximalzeit.
    → Liste von Runs (ein Lauf je Fahrer und Herkunft), mit position (gleiche Zeit = gleicher Platz)."""
    by_stage: dict = {}
    keys = []
    for r in results:
        k = (r["driver_name"], r.get("src"))
        by_stage.setdefault(r["stage_no"], {})[k] = r
        if k not in keys:
            keys.append(k)
    active = [st for st in stages if by_stage.get(st["no"])]
    last_no = active[-1]["no"] if active else None

    pens_by_driver: dict = {}
    for p in (penalties or []):
        pens_by_driver.setdefault(p.get("driver_name"), []).append(p)

    runs = []
    for k in keys:
        pens = pens_by_driver.get(k[0], [])
        manual_ms = 0
        total = done = 0
        cars: list = []
        vehicle = driver_id = platform = ""
        unknown_max = 0
        finished = False
        assist_ms = assist_n = 0
        for st in active:
            r = by_stage[st["no"]].get(k)
            if r is not None:
                vehicle = r.get("vehicle") or vehicle
                driver_id = r.get("driver_id") or driver_id
                platform = r.get("platform") or platform
            scored, real = scored_stage_ms(
                r.get("time_ms") if r else None, r.get("time_penalty_ms") if r else 0,
                cr_of(r.get("vehicle")) if r else 1.0,
                st.get("is_liaison"), st.get("limit_ms"), st.get("max_ms"),
                bool(r and r.get("is_max")))
            if scored is None:
                unknown_max += 1
            else:
                total += scored
            stage_total = scored or 0
            if real and assist_penalty and r is not None and not st.get("is_liaison"):
                ap = assist_penalty_ms(r.get("time_ms"), r.get("time_penalty_ms"), r.get("assist_mask"))
                if ap:
                    total += ap
                    stage_total += ap
                    assist_ms += ap
                    assist_n += 1
            for p in pens:
                if p.get("stage_no") != st["no"]:
                    continue
                if p.get("is_max"):
                    if st.get("max_ms") is not None:
                        extra = max(0, int(st["max_ms"]) - stage_total)   # nie besser machen als der gewertete Lauf
                        total += extra
                        stage_total += extra
                        manual_ms += extra
                else:
                    extra = int(p.get("seconds") or 0) * 1000
                    total += extra
                    stage_total += extra
                    manual_ms += extra
            if real:
                done += 1
                v = r.get("vehicle")
                if v and v not in cars:
                    cars.append(v)
                if st["no"] == last_no:
                    finished = True
        for p in pens:                                   # Event-Strafen (ohne Stage): Sekunden, nur wenn der Fahrer gefahren ist
            if p.get("stage_no") is None and not p.get("is_max") and done:
                extra = int(p.get("seconds") or 0) * 1000
                total += extra
                manual_ms += extra
        runs.append({"key": k, "name": k[0], "src": k[1], "driver_id": driver_id, "platform": platform,
                     "vehicle": vehicle, "scored_ms": total, "cars": cars, "done": done,
                     "is_dnf": not finished, "unknown_max": unknown_max, "invalid": False,
                     "assist_ms": assist_ms, "assist_stages": assist_n,
                     "manual_ms": manual_ms, "penalty_ms": manual_ms + assist_ms})

    # Doppelstarter: pro Fahrer zaehlt nur ein Lauf (worst = der mit der laengeren gewerteten Zeit)
    if rule in ("worst", "best"):
        by_name: dict = {}
        for run in runs:
            by_name.setdefault(run["name"], []).append(run)
        for group in by_name.values():
            if len(group) < 2:
                continue
            keep = (max if rule == "worst" else min)(group, key=lambda x: x["scored_ms"])
            for run in group:
                run["invalid"] = run is not keep

    valid = sorted((r for r in runs if not r["invalid"]), key=lambda r: r["scored_ms"])
    pos = 0
    prev = None
    for i, run in enumerate(valid, start=1):
        if run["scored_ms"] != prev:
            pos = i
            prev = run["scored_ms"]
        run["position"] = pos
    for run in runs:
        if run["invalid"]:
            run["position"] = None
    return runs


def build_standings(events: list, rows: list) -> list:
    """Zeit-Standings aus den GESCHLOSSENEN Events.

    events: [{id, status, missed_ms}, ...] in Reihenfolge der Runden (alle Events der Championship)
    rows:   gueltige Event-Ergebnisse [{driver_name, event_id, scored_ms, cars, is_dnf}, ...]
    Ein Fahrer erscheint, sobald er in irgendeinem Event (auch einem offenen) Ergebnisse hat. Fehlt ihm ein
    geschlossenes Event, zaehlt dafuer missed_ms (Summe aller Maximalzeiten, Spaetstarter inklusive).
    Autowechsel: +10 min je neues Auto ueber alle geschlossenen Events (erstes frei, Rueckkehr frei).
    → [{driver_name, rank, total_time_ms, car_penalty_ms, events_counted, finisher}] sortiert nach Rang."""
    closed = [e for e in events if e.get("status") == 2]
    if not closed:
        return []
    by_driver: dict = {}
    for r in rows:
        by_driver.setdefault(r["driver_name"], {})[r["event_id"]] = r
    out = []
    all_closed = len(closed) == len(events)
    for name, per_ev in by_driver.items():
        total = 0
        counted = 0
        cars: list = []
        incomplete = False
        for e in closed:
            r = per_ev.get(e["id"])
            if r is not None:
                total += int(r["scored_ms"] or 0)
                counted += 1
                for c in (r.get("cars") or []):
                    if c not in cars:
                        cars.append(c)
            elif e.get("missed_ms") is not None:
                total += int(e["missed_ms"])
            else:
                incomplete = True
        car_pen = max(0, len(cars) - 1) * CAR_CHANGE_MS
        last = per_ev.get(events[-1]["id"]) if all_closed else None
        out.append({"driver_name": name, "total_time_ms": total + car_pen, "car_penalty_ms": car_pen,
                    "events_counted": counted, "incomplete": incomplete,
                    "finisher": (not last["is_dnf"]) if last is not None else (False if all_closed else None)})
    out.sort(key=lambda x: x["total_time_ms"])
    rank = 0
    prev = None
    for i, x in enumerate(out, start=1):
        if x["total_time_ms"] != prev:
            rank = i
            prev = x["total_time_ms"]
        x["rank"] = rank
    return out

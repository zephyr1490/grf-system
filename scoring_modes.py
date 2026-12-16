"""
scoring_modes.py — benannte Punktesysteme (Custom Scoring) für einzelne Championships.

Eine Championship nutzt ein Punktesystem aus SCORING_MODES, wenn
  1. championships.scoring_mode gesetzt ist ("standard" = GRF-Standard), oder
  2. scoring_mode leer ist und ihr Club einen Club-Standard hat
     (system_config, Schlüssel "scoring_default:<club_id>") UND die Championship
     noch keine event_results hat — der Sync schreibt den Standard dann fest in
     championships.scoring_mode (laufende/alte Championships ändern sich nie), oder
  3. sonst die alte Regel aus grf_sync.CUSTOM_SCORING_CLUBS ("ab Championship X").

Die Zahlen hier müssen mit SCORING_MODES in index.html übereinstimmen (Anzeige).

Modi:
  per_stage = False  → Positionspunkte nach dem Event-Gesamtergebnis (Summenzeit),
                       DNF = dnf_points, + stage_bonus_points pro Stage-Sieg.
  per_stage = True   → jede Stage wird einzeln gewertet: Platz auf der Stage →
                       position_points; die LETZTE Stage des Events (Power Stage) zählt
                       × power_stage_multiplier. Keine Punkte auf einer Stage ohne Zeit
                       oder mit Maximalzeit (DNF). Event-DNF behält die Stage-Punkte.
                       Gleiche Zeit = gleicher Platz.
"""

STANDARD = "standard"

_RALLY2_POINTS = [20, 16, 14, 12, 10, 8, 6, 5, 4, 3, 2, 1, 0]

SCORING_MODES = {
    # Gesamtzeit-Wertung (Paris-Dakar): keine Punkte, niedrigste Gesamtzeit gewinnt. Die Regeln stehen in
    # time_mode.py, die Berechnung in grf_sync.sync_time_mode(). Die Punktefelder sind nur Platzhalter.
    "total_time": {
        "label": "Total time — lowest time wins (SS ÷ CR + penalties + max times, no points)",
        "per_stage": False,
        "time_based": True,
        "position_points": [0],
        "dnf_points": 0,
        "stage_bonus_points": 0,
        "power_stage_multiplier": 1,
    },
    "rally2_event": {
        "label": "Rally2 — event result + stage wins (20-16-14…, +1 per stage win)",
        "per_stage": False,
        "position_points": _RALLY2_POINTS,
        "dnf_points": 0,
        "stage_bonus_points": 1,
        "power_stage_multiplier": 1,
    },
    "rally2_stage": {
        "label": "Rally2 — points per stage (20-16-14…), power stage ×2",
        "per_stage": True,
        "position_points": _RALLY2_POINTS,
        "dnf_points": 0,
        "stage_bonus_points": 0,
        "power_stage_multiplier": 2,
    },
}


def valid_mode(mode) -> bool:
    return mode == STANDARD or mode in SCORING_MODES


def position_points(cfg: dict, pos: int) -> int:
    table = cfg["position_points"]
    if pos <= 0:
        return 0
    return table[pos - 1] if pos <= len(table) else table[-1]


def stage_points_detail(cfg: dict, stages: list) -> dict:
    """Wie stage_points(), aber {key: [punkte je Stage]} (Länge = Anzahl Stages)."""
    out: dict = {}
    n = len(stages)
    for idx, entries in enumerate(stages):
        mult = cfg.get("power_stage_multiplier", 1) if idx == n - 1 else 1
        timed = sorted(t for _k, t, dnf in entries if t is not None and not dnf)
        for k, t, dnf in entries:
            row = out.setdefault(k, [0] * n)
            if t is None or dnf:
                continue
            rank = 1 + sum(1 for t2 in timed if t2 < t)   # gleiche Zeit = gleicher Platz
            row[idx] = position_points(cfg, rank) * mult
    return out


def stage_points(cfg: dict, stages: list) -> dict:
    """
    stages: Liste in Stage-Reihenfolge (letzte = Power Stage), je Stage eine Liste von
            (key, time_ms, is_dnf) — nur WERTUNGSBERECHTIGTE Einträge (bei Multiclass ohne
            ungültige Läufe). Leere Stages zählen für die Position der Power Stage mit.
    → {key: punkte} (Summe über alle Stages, ganze Zahlen)
    """
    return {k: sum(v) for k, v in stage_points_detail(cfg, stages).items()}


def hyp_stage_points(cfg: dict, stages: list, own: list) -> int:
    """Hypothetische Stage-Punkte eines NICHT zählenden Laufs (Multiclass): own[i] =
    (time_ms, is_dnf) oder None auf Stage i; stages wie bei stage_points() (nur zählende)."""
    total = 0
    n = len(stages)
    for idx, entries in enumerate(stages):
        mine = own[idx] if idx < len(own) else None
        if not mine or mine[0] is None or mine[1]:
            continue
        mult = cfg.get("power_stage_multiplier", 1) if idx == n - 1 else 1
        rank = 1 + sum(1 for _k, t, dnf in entries if t is not None and not dnf and t < mine[0])
        total += position_points(cfg, rank) * mult
    return total

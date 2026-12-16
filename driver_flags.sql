-- ─────────────────────────────────────────────────────────────────────────────
--  Flags ("gelbe Karte") für Teamed: wer als Teammitglied zu viele Events verpasst
--  Idempotent, im Supabase SQL-Editor in einem LEEREN Tab ausführen.
--
--  driver_flags         — eine Zeile je (Championship, Fahrer): verpasste Events, Gratis-Events, Flags.
--                         Berechnet von grf_sync.py nach dem letzten Event einer Saison.
--                         cleared_by = Championship, in der der Fahrer alle Events gefahren ist -> Flags erledigt.
--  team_signup_holds    — Anmeldungen mit >= 2 aktiven Flags: gehen durch, sind aber "on hold", bis sie im
--                         Admin-Panel freigegeben werden (admitted = true). Nicht freigegebene fehlen in der Auslosung.
--  Beide Tabellen sind GEHEIM: keine Policy, kein Grant für anon (nur service_role / Backend).
-- ─────────────────────────────────────────────────────────────────────────────

CREATE TABLE IF NOT EXISTS driver_flags (
  championship_id TEXT        NOT NULL,
  driver_name     TEXT        NOT NULL,
  events_total    INTEGER     NOT NULL,
  missed          INTEGER     NOT NULL,
  free            INTEGER     NOT NULL,
  flags           INTEGER     NOT NULL,
  cleared_by      TEXT,
  computed_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
  PRIMARY KEY (championship_id, driver_name)
);
ALTER TABLE driver_flags ENABLE ROW LEVEL SECURITY;
GRANT SELECT, INSERT, UPDATE, DELETE ON public.driver_flags TO service_role;

CREATE TABLE IF NOT EXISTS team_signup_holds (
  championship_id TEXT        NOT NULL,
  driver_name     TEXT        NOT NULL,
  admitted        BOOLEAN     NOT NULL DEFAULT false,
  created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
  PRIMARY KEY (championship_id, driver_name)
);
ALTER TABLE team_signup_holds ENABLE ROW LEVEL SECURITY;
GRANT SELECT, INSERT, UPDATE, DELETE ON public.team_signup_holds TO service_role;

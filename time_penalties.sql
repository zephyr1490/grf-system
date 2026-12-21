-- Manuelle Strafen fuer die Gesamtzeit-Wertung (z. B. Cutting) + Anzeige-Spalte "penalty_ms" in den Event-Ergebnissen.
-- Supabase -> SQL Editor -> LEEREN Tab -> Run. Zuerst ausfuehren, dann Backend (Railway), dann Frontend (Vercel).
-- Idempotent (mehrfach ausfuehrbar).
--
-- time_penalties: eine Zeile je Strafe. Schreiben nur ueber das Backend (service_role).
--   Lesen darf die Website (anon): Strafen werden oeffentlich angezeigt, der Grund ("reason") ist also oeffentlich.
--   seconds  = Strafzeit in Sekunden (ohne CR-Teilung zur Event-Zeit addiert)
--   is_max   = true: die Zeit dieser Stage wird auf die Maximalzeit der Stage gesetzt (dann ist stage_id Pflicht)
--   stage_id = optional (nur bei Sekunden): Strafe gehoert zu dieser Stage, sonst zum ganzen Event
-- IDs sind bewusst TEXT ohne Fremdschluessel (wie driver_flags), damit das SQL nicht vom Typ der Ziel-Spalten abhaengt.

CREATE TABLE IF NOT EXISTS public.time_penalties (
  id              UUID        PRIMARY KEY DEFAULT gen_random_uuid(),
  championship_id TEXT        NOT NULL,
  event_id        TEXT        NOT NULL,
  stage_id        TEXT,
  driver_name     TEXT        NOT NULL,
  seconds         INTEGER     NOT NULL DEFAULT 0 CHECK (seconds >= 0 AND seconds <= 86400),
  is_max          BOOLEAN     NOT NULL DEFAULT false,
  reason          TEXT        NOT NULL CHECK (char_length(reason) BETWEEN 1 AND 120),
  created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
  CONSTRAINT time_penalties_has_effect CHECK (is_max OR seconds > 0),
  CONSTRAINT time_penalties_max_needs_stage CHECK (NOT is_max OR stage_id IS NOT NULL)
);
CREATE INDEX IF NOT EXISTS time_penalties_event_idx ON public.time_penalties (event_id);
CREATE INDEX IF NOT EXISTS time_penalties_champ_idx ON public.time_penalties (championship_id);

ALTER TABLE public.time_penalties ENABLE ROW LEVEL SECURITY;
GRANT SELECT ON public.time_penalties TO anon;
GRANT SELECT, INSERT, UPDATE, DELETE ON public.time_penalties TO service_role;
DROP POLICY IF EXISTS "public read" ON public.time_penalties;
CREATE POLICY "public read" ON public.time_penalties FOR SELECT TO anon USING (true);

-- Summe aller Strafen eines Fahrers im Event (manuelle Strafen + Automatik/TC-Strafe), nur zur Anzeige.
-- Gesamtzeit enthaelt sie bereits. Neue Spalte in bestehender Tabelle: Grants/RLS bleiben bestehen.
ALTER TABLE public.event_results ADD COLUMN IF NOT EXISTS penalty_ms integer;

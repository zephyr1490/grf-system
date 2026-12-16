-- Wertung "Gesamtzeit" (Paris-Dakar): Spalten fuer Strafzeit, Liaisons, Autowechsel und Zeit-Standings.
-- Supabase -> SQL Editor -> leerer Tab -> Run. Zuerst ausfuehren, dann Backend (Railway), dann Frontend (Vercel).
-- Nur neue Spalten in bestehenden Tabellen: Grants/RLS bleiben bestehen, kein GRANT noetig.

-- Strafzeit je Stage (RaceNet "timePenalty", ganze Sekunden; "time" enthaelt sie bereits)
alter table public.stage_results add column if not exists time_penalty_ms integer;

-- Liaison-Markierung + Zeitlimit (Referenzzeit +20 %) je Stage, wird im Admin-Panel gesetzt
alter table public.stages add column if not exists is_liaison boolean not null default false;
alter table public.stages add column if not exists liaison_limit_ms integer;

-- Event-Ergebnis in der Gesamtzeit-Wertung: Autos in Reihenfolge der ersten Fahrt (fuer die +10-min-Regel)
alter table public.event_results add column if not exists cars jsonb;

-- Summe aller Maximalzeiten eines Events (SS + L): so viel kostet ein ausgelassenes Event
alter table public.events add column if not exists missed_ms bigint;

-- Zeit-Standings (championship_standings wird in diesem Modus vom Sync selbst geschrieben)
alter table public.championship_standings add column if not exists total_time_ms bigint;
alter table public.championship_standings add column if not exists car_penalty_ms bigint;
alter table public.championship_standings add column if not exists events_counted integer;
alter table public.championship_standings add column if not exists finisher boolean;

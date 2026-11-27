-- Punktesystem pro Championship (scoring_modes.py). NULL = automatisch (Club-Standard / alte Regel).
-- Neue Spalte in bestehender Tabelle: Grants bleiben bestehen, kein GRANT nötig.
-- Club-Standards liegen in system_config (Schlüssel "scoring_default:<club_id>"), keine neue Tabelle.
alter table public.championships add column if not exists scoring_mode text;

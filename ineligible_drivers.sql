-- Nicht angemeldete Fahrer (Teamed): Markierung fuer "not eligible"-Zeilen in event_results.
-- Supabase -> SQL Editor -> leerer Tab -> Run. Zuerst ausfuehren, dann Backend (Railway), dann Frontend (Vercel).
alter table public.event_results add column if not exists ineligible boolean not null default false;

-- Fahrhilfen je Stage (RaceNet-Feld "assists"): Bitmaske aus den RaceNet-Codes
--   1 = Automatikgetriebe, 2 = Traktionskontrolle (TC), 4 = ABS   (gemessen am 21.12.2026, Clubs 20/12/118)
-- Beispiel: [1,2,4] -> 7, [4] -> 4, [] -> 0. Unbekannte weitere Codes werden mit gespeichert (ODER-verknuepft).
-- Supabase -> SQL Editor -> leerer Tab -> Run. Zuerst ausfuehren, dann Backend (Railway), dann Frontend (Vercel).
-- Nur eine neue Spalte in einer bestehenden Tabelle: Grants/RLS bleiben bestehen, kein GRANT noetig.

alter table public.stage_results add column if not exists assist_mask smallint;

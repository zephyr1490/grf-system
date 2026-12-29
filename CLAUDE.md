# GRF ELO-System

## Stand 2026-12-21 — hier zuerst lesen

Website **v1.9** (Changelog "Privateers & total time", 16.12.2026, Badge von Hand). **Ausgeliefert und vom Owner
deployt/gepusht (16.12.):** Teamed-Multiclass, Privateers, Flags, Gesamtzeit-Wertung (Reihenfolge SQL → Railway →
Vercel, s. Abschnitt "Stand 12/2026" ganz unten); später kamen v1.9-Text, Club 41112 und diese CLAUDE.md als
Einzeldateien. **Noch nie gegen die echte DB/RaceNet gelaufen** — nach den ersten echten Zeiten `GET /time/diag`
(Admin, Diagnose Strafzeit) und das Sync-Log prüfen. Die Angaben zur Teamed-Anmeldephase weiter unten (Stand 28.11.)
sind historisch.

**Teamed-Partnerclub:** Club **41112** (angelegt 16.12.2026, Dummy-Account ist Admin). Steht in `HIDDEN_CLUB_IDS` und in
den Club-Dropdowns des Championship Setup (`cs-nm-club`, `cs-rn-club`), wie 23834 beim Themed-Partner. Noch offen
(Owner): Championship im Club anlegen (gleiche Events/Runden wie Teamed), im Admin als Multiclass-Partner der
Teamed-Championship eintragen, Doppelstarter-Regel wählen, im Sync-Log auf "🔀 Multiclass" achten.

**Paris–Dakar 1984 (Themed, `scoring_mode = total_time`):** Start Di 5.1.2027 12:00 CET, **9 Wochen**: Leg 1 eine Woche,
Legs 2–5 je zwei Wochen. Jedes Leg öffnet/schließt Di 12:00 CET (Leg 1 5.–12.1., Leg 2 bis 26.1., Leg 3 bis 9.2., Leg 4
bis 23.2., Leg 5 bis 9.3.). Rulebook, Itinerary, Karte und Reddit-Text sind final (Details im Abschnitt "Paris–Dakar:
Stand 21.12.2026" unten). **Gebaut am 21.12. (noch nicht deployed):** Assist-Strafe (Automatik/TC, +10 % der Stage-Fahrzeit ab Leg 2) und
Admin-Liste der Verstöße. Ebenfalls gebaut am 21.12. (nicht deployed): Admin-Strafenwerkzeug für manuelle Strafen (`time_penalties.sql`).

**Änderungen 29.12.2026 (mit Owner-Auftrag, nicht deployed, nur Syntax geprüft):**
- **Championship-Daten:** `grf_sync.derive_champ_dates()` — Start = frühestes Event-Open, Ende = spätestes Event-Close
  aller Events; das eigene Datum der RaceNet-Championship gilt nur ohne Event-Daten. Gilt für Sync UND Setup-Liste
  (`/championship/racenet-list`). Anlass: Partnerclub zeigte das Ende genau einen Monat zu früh (= Close-Datum von Leg 3).
- **Loyalty Bonus abwählbar:** Setup-Zeile ist jetzt eine Checkbox (vorausgewählt), gespeichert als `championship_rules`
  mit `rule_type='loyalty_bonus'`, `is_active` true/false (immer mitgeschrieben). Ohne Zeile = an wie bisher. Bei einer
  Zeit-Wertung im Dropdown wird sie abgewählt und gesperrt. Öffentlich: `loyaltyEnabled(champId)` (index.html) blendet
  Spalte/Bonus in Themed, Teamed, Privateers und den Challenge-Karten aus.
- **CR-Liste bei Multiclass:** `csLoadCrForClass` zeigt die Fahrzeuge der eigenen Klasse UND der Klassen aller Partner
  (`championships.vehicle_class` der Partner, muss ein Schlüssel aus `/vehicles/classes` sein), getrennt nach Klasse;
  Speichern (`/cr/manual-save` ersetzt den ganzen Satz) enthält so beide Klassen.
- **Nachbesserung 29.12. abends:** Die Partner-Klasse wird jetzt je Partner-Zeile im Setup gewählt (beim Speichern per
  `/championship/alter` beim Partner abgelegt). Der Sync überschreibt ein vorhandenes `vehicle_class` nicht mehr
  (vorher leerte jeder Lauf die Wahl). Das CR-Set-Dropdown wird beim Öffnen des Setups befüllt (vorher nur über den
  CR-Rechner). **Offen:** Enddatum GrB-Championship stand trotz Deploy auf 9.2. — Sync-Log "📅 Championship dates" prüfen.

## Stand 2026-11-28 (historisch)

Website **v1.8** (Changelog-Eintrag "GRF Teamed" vom 21.11.2026). Letzter bekannter Stand auf `origin/main`:
Commit "teamed rules" (27.11.2026). Das **erste GRF-Teamed-Championship** (Club 39230) ist in der
**Anmeldephase** (Stand 20./21.11.: Anmeldung offen bis Mo 30.11. 08:00, 4 Events, Start 8.12., Event 1
Rallye Monte-Carlo, "Best 3 of 4"; 16 Anmeldungen, 2 weiche und 5 ungültige Wünsche, keine
gegenseitigen).

**Offene To-dos (Reihenfolge ≈ Wichtigkeit):**
1. **Auslosung durchführen** (Admin → Team Sign-up): "Preview draw" (ggf. mehrfach, anderer Seed), "Save
   teams", danach Reveal-Zeitpunkt setzen. Ein manuelles **ELO-Update vorher ist nur nötig**, wenn seit dem
   letzten automatischen Lauf (1x/Tag, s. "Architektur") ein Event zu Ende ging, das noch nicht verarbeitet ist
   — die Auslosung nimmt den Stand aus `elo_state` zum Zeitpunkt der Vorschau. Details s. Abschnitt
   "GRF Teamed".
2. **Placement:** getestet und **bestätigt (28.11.2026)** — der Testfahrer mit den drei aktuellen Stages wird
   erkannt, im Admin ebenfalls (`/admin/placement/rating`). (Anfangs hatte er die alten Stages gefahren.)
   Offen bleibt nur ein Test mit einem echten neuen Spieler im Draw.
3. **Erledigt (Owner, 28.11.2026):** `teamed-test` gelöscht; Club-Namen-Fix (`getMulticlassLabelMap`) und
   Best-of-Regel in der Themed-Box "Championship Rules" sind im Repo/deployt; echter CR-Lauf über ~60
   Leaderboards mit dem Hintergrundjob getestet; GRF Daily hängt am RaceNet-Account (ELO läuft dafür mit).
4. `team_lottery_concept.md` wurde entfernt — **diese CLAUDE.md ist die einzige Dokumentation** zu Teamed
   (kein eigenes Konzept-Dokument mehr nötig).

**Arbeitsweise mit diesem Projekt (wichtig):**
- Repo: GitHub `zephyr1490/grf-system`. Die Sandbox-Kopie unter `/home/claude/zephyr1490/grf-system` ist
  oft veraltet/verschmutzt → immer `git fetch origin` und eine **saubere Kopie** ziehen:
  `git archive origin/main | tar -x -C /tmp/arbeit`. Nie aus dem Gedächtnis rekonstruieren.
- Änderungen werden als **fertige Datei(en) bzw. kleines ZIP** geliefert (nur geänderte Dateien), der Owner
  pusht selbst. **Deploy-Reihenfolge: erst Backend (Railway: `admin_api.py`, `team_*.py`,
  `placement_resolve.py`), dann `index.html` (Vercel)**. Das Frontend ist so gebaut, dass es einen älteren
  Server toleriert.
- Vor jeder Lieferung: JS-Syntax prüfen (`node --check` auf die extrahierten `<script>`-Blöcke), Logik
  mit kleinen Node-/Python-Tests oder Mock-Datenbank absichern. **Echte RaceNet-/Supabase-Zugriffe sind
  aus der Sandbox nicht möglich** (Netz-Allowlist) – Live-Prüfungen macht der Owner (Konsole/SQL-Editor).
- Der Owner schreibt **Deutsch**, Website-Texte/Changelog sind **Englisch**, knapp und sachlich
  ("niemand will eine Wall of Text lesen"). Keine Hacks, keine manuellen Einzelkorrekturen pro Fahrer.
- Admin-API-Aufrufe aus der Browser-Konsole der Seite (eingeloggt im Admin):
  `await fetch(ADMIN_API_URL + '/pfad', {method:'POST', headers:{'Content-Type':'application/json','X-Admin-Password':_adminPassword}, body: JSON.stringify({...})}).then(r=>r.json())`
  (Header heißt **`X-Admin-Password`**, das Passwort steht in `_adminPassword`; Helper `sb(table, query)`
  für Supabase-Lesezugriffe existiert ebenfalls).
- Supabase-SQL-Editor schließt Klammern automatisch → mehrzeilige Abfragen mit Klammern in einen leeren Tab
  einfügen bzw. als eine Zeile; Abfragen ohne Klammern bevorzugen. Anfragen durch Railway/Proxy müssen
  kurz bleiben (Verbindung wird nach ~30 s gekappt – deshalb der CR-Hintergrundjob).
- Passwort für den Admin sollte der Owner ändern (stand im Chat).

**Historischer Vorfall (RaceNet-Refresh-Token, Sommer 2026) — erledigt:** Der automatische Sync lief ~3 Tage
nicht, weil der Refresh-Token (24 h gültig, Rotation über `system_config.racenet_refresh_token`)
ungültig wurde. `racenet_client.py` hat inzwischen Debug-Logging und eine Retry-Schleife
(`_supabase_save_refresh_token`, 3 Versuche) und ist deployt; der Sync läuft nachweislich (Events vom
November wurden verarbeitet). Die Recovery-Prozedur steht weiter unter "Bekannte Stolperfallen"
(wichtig: ZWEI Railway-Services nutzen `racenet_client.py`; `RACENET_TOKEN_RESET=1` immer nur bei EINEM).
**Nicht umgesetzt:** Discord-Alert bei Sync-Ausfall (Plan: Env `ADMIN_ALERT_WEBHOOK_URL`, Alert an den drei
`sys.exit(1)`-Stellen in `grf_sync.py main()`, Gate alle 6 h über einen `system_config`-Schlüssel).

---

Rating-/Ranking-System für eine WRC-Rally-Liga (GRF). Frontend + Backend +
periodischer Sync gegen RaceNet-Daten, Speicherung in Supabase. Ursprünglich
für einen einzelnen Club (GRF Themed) gebaut, seit Session 10 ein
vollwertiges Multi-Club-Portal (~11 Clubs) mit generischem Club-Template,
Club-übergreifenden Stats, optionalem Custom-Punktesystem pro Club und einer
Stage-Interview-/Kommentarfunktion mit Discord-Anbindung.

## Architektur

- **Frontend:** `index.html` (statisch, kein Framework), deployt über
  **Vercel** per Git-Push. Domain: `grf-system.vercel.app`.
- **Backend:** `admin_api.py` (Flask), läuft dauerhaft auf **Railway**
  (**Hobby-Plan**, seit 2026-07 — vorher Free/Trial, die Trial-Phase lief
  aus und der Service wurde deshalb gestoppt).
- **Datenbank:** **Supabase** (extern, nicht auf Railway). Railway hostet
  nur die API, kein eigenes DB-Hosting nötig.
- **Sync:** `grf_sync.py` / `racenet_client.py` ziehen Daten von RaceNet.
  Drei Modi:
  - **Normal** (Cron, alle 10 Min, `*/10 * * * *`) — nur die jeweils
    aktuelle Championship jedes Clubs.
  - **`--full`** — alle Championships (aktuell + historisch) jedes Clubs,
    inkl. Events/Stages/Results. Schwer, nur bei Bedarf manuell laufen
    lassen (z.B. nach Aufnahme eines neuen Clubs mit Altdaten).
  - **`--standings-only`** (Session 10, neu) — lädt NUR
    `championship_standings` (RaceNet-eigener Punktestand) für JEDE
    Championship jedes Clubs nach, ohne Events/Stages/Results anzufassen.
    Deutlich leichter als `--full`. Gedacht für den Fall, dass
    `sync_championship_standings()` nachträglich eingeführt wurde und
    historische Championships ihre Standings nachträglich brauchen.
  - `grf_sync.py` triggert die ELO-Neuberechnung (`/elo/update` in `admin_api.py`) **nur 1x pro Tag**
    (Gate über `system_config.last_elo_update_at`, UTC-Kalendertag; die ELO kann also bis zu 24 h hinter den
    Ergebnissen herhinken, die Ergebnisse selbst kommen alle 10 Min). Kein separater Cron. Der manuelle
    "ELO Update"-Knopf im Admin-Panel ist vom Gate unabhängig und jederzeit sofort möglich (mit
    `force_reset`-Option für kompletten Neuaufbau).
- **Discord-Integration** (Session 10, neu): `admin_api.py` postet über
  club-spezifische Discord-Webhooks (Tabelle `club_discord_webhooks`,
  Fallback auf die Umgebungsvariable `DISCORD_WEBHOOK_URL`). Kein
  laufender Bot-Prozess — reine HTTP-POST-Webhooks, ausgelöst on-demand
  vom Backend.
- **~11 Clubs** werden synchronisiert; größere Clubs haben Events mit
  ~80-100+ Teilnehmern, manche Championships über 100 Fahrer insgesamt.

**Wichtig für Hosting-Entscheidungen:** `/elo/update` ([admin_api.py:1121](admin_api.py:1121))
ist kein leichter CRUD-Call, sondern lädt im `force_reset`-Fall die
komplette Historie (mehrere hundert Championships/Events/Result-Sets) und
rechnet die ELO-Pipeline komplett neu. Das schließt Plattformen mit hartem
Function-Timeout (z.B. Vercel Serverless, 10s/60s) für diesen Endpoint aus
— Railway (oder ein anderer Dauerprozess-Host) ist hier Voraussetzung,
solange dieser Endpoint nicht umgebaut wird.

## Aktuelle ELO-Formel (unverändert seit Session 8, live)

- `BASE_K = 55`
- `SIGMA_DECAY = 0.94` (Anzeige-Sigma)
- `K_SIGMA_DECAY = 0.99` (Momentum-kσ, treibt nur den K-Faktor, öffentlich
  sichtbar als "Momentum (kσ)"-Spalte)
- Gewichtete Duelle nutzen **Anzeige-Sigma**, nicht Momentum-kσ
- Angezeigtes "ELO" = `mu − 1,5×sigma` (konservatives Rating), nicht rohes mu
- **Inaktivität:** rein kalenderbasiert, `INACTIVE_WEEKS = 6`, ändert das
  Rating NICHT mehr (kein Decay), nur ein Flag (`elo_inactive`), das die
  Standardansicht ausblendet. Das Datum "letztes Rennen" pro Fahrer wird
  in `elo_state.state_json.driver_last_event_date` gepflegt, ausschließlich
  monoton nach oben (neueres Datum überschreibt älteres, nie umgekehrt) —
  ein `--full`- oder `--standings-only`-Lauf, der alte Historie
  nachverarbeitet, kann einen Fahrer daher nie fälschlich wieder als aktiv
  markieren (per Test verifiziert, Session 10).
- **Track-Ansichten (Package 4):** Era (Historic/Modern), Surface
  (Gravel/Tarmac/Snow), Drivetrain (AWD/RWD/FWD) — je komplett unabhängige
  Rating-Berechnung, gespeichert geprefixt in `elo_state.state_json.ratings`
  (`era:historic`, `surface:gravel`, ...). Keine Kombination mehrerer
  Tracks, keine Quervergleiche (andere Skala).

### Δ 7 Tage (elo_history) — Mechanik + Session-9-Fix

- **Kein wöchentliches Ereignis** — rollierender Vergleich, bei jedem
  Seitenaufruf neu berechnet: `ELO jetzt − ELO von vor genau 7 Tagen`. Dafür
  braucht's täglich (nicht nur einmal pro Woche) einen Snapshot in
  `elo_history` — der wird bei JEDEM Cron-Lauf (alle 10 Min) für den
  aktuellen Tag überschrieben (`on_conflict="driver_name,snapshot_date"`).
- **Gefixt (Session 9):** `fetchEloDeltaMap()` im Frontend nutzte `sb()`
  statt `sbAll()` — bei der Fahrerzahl übers Gesamtsystem kam die
  Tages-Abfrage über `elo_history` in die Nähe von Supabase/PostgRESTs
  ~1000-Zeilen-Cap, wodurch zufällige Fahrer beim Δ7 nicht angezeigt wurden
  (Daten in `elo_history` selbst waren immer korrekt, reines
  Anzeige-/Pagination-Problem). **Vorsicht bei jeder neuen Abfrage gegen
  potenziell große Tabellen: `sb()` cappt bei ~1000 Zeilen, `sbAll()`
  paginiert vollständig — im Zweifel `sbAll()` nutzen.**
- **Erwartetes Verhalten nach `--full`/`--standings-only`-Läufen:** wenn
  ein solcher Lauf viele bisher fehlende historische Ergebnisse auf einen
  Schlag nachträgt, verschiebt das die aktuellen Ratings spürbar an einem
  einzigen Tag — Δ7D vergleicht das aber gegen eine 7 Tage alte
  Momentaufnahme mit dem ALTEN, unvollständigen Datenstand. Für bis zu 7
  Tage können dadurch unrealistisch hohe Δ7D-Werte auftreten — das ist
  Daten, die aufholen, kein Bug, und pendelt sich von selbst ein, sobald
  der 7-Tage-Vergleichspunkt selbst hinter den Lauf zurückfällt.
- **Bekannte, nicht gefixte Eigenheit:** `date.today()` im Backend
  (`admin_api.py`, Snapshot-Schreibstelle) läuft ohne explizite Zeitzone —
  nutzt die Server-Zeit des Railway-Containers, vermutlich UTC. Der
  Tageswechsel für den Snapshot passiert dadurch um Mitternacht UTC =
  1–2 Uhr CET/CEST, nicht um Mitternacht bei der Community. Owner-Wunsch
  (noch nicht umgesetzt): Snapshot-Tag an CET/Club-Wochenrhythmus
  ausrichten statt reiner Kalendertage.

## Car-Rating-System (Session 9, komplett überarbeitet)

- **Algorithmus** (`admin_api.py`, `_compute_stage_factors` + `_compute_cr`) ist
  1:1 nach dem Original-Tool `points_auto_fixed_28.py` (Desktop-App,
  Owner-lokal, **nicht im Repo**) portiert:
  1. Pro Strecke einzeln normalisieren (jedes Auto bekommt seine EIGENE
     Top-`top_pct`%-Zeit als Referenz)
  2. `min_n` gilt PRO STRECKE, nicht global über alle Strecken summiert
  3. Gewichteter Durchschnitt über alle Strecken (Gewicht = Teilnehmerzahl)
  4. Doppelte Normierung (nach Mittelung UND nach Exponent) — garantiert,
     dass das schnellste Auto in JEDER Berechnung exakt CR=1.0 bekommt
- **CR Sets** sind bewusst championship-unabhängig speicherbar (`car_ratings`
  mit `championship_id IS NULL` + `set_name`), Zuweisung zu einer konkreten
  Championship über `/cr/assign`.
- **Bekannter Stolperstein, gefixt:** `/cr/vehicles` baute seine Fahrzeug-
  liste früher NUR aus `stage_results` — für eine Championship OHNE
  Ergebnisse blieb die Liste leer. Jetzt Vereinigung aus `stage_results`
  UND `car_ratings`. **Vorsicht bei ähnlichen Endpoints:** jeder Endpoint,
  der eine Liste nur aus tatsächlichen Renn-Ergebnissen baut, hat
  potenziell dasselbe Problem für noch nicht gestartete Championships.
- **Gilt NICHT für jeden Club** — nur GRF Themed/Teamed nutzen das
  klassische `base_points × CR`-System. Die generischen Clubs (s.u.) haben
  standardmäßig kein CR, außer explizit über `CUSTOM_SCORING` konfiguriert.

### CR-Berechnung als Hintergrundjob (CR-JOB-V2, 2026-11-18)

Problem: Die Berechnung über ~60 Leaderboards dauert 5–11 Min (RaceNet ist zeitweise sehr langsam); der
NDJSON-Stream wurde nach ~30 s von Railway/Proxy gekappt ("Network error: Error in input stream").
Lösung (`admin_api.py`, Block `# >>> CR-JOB-V2 BEGIN … END`, und `index.html`, Block `CR-JOB-V2`):
- `POST /cr/calculate` mit `job=true` → `202 {job_id,total}` (oder `409 {job_id}`, falls schon einer läuft);
  die Berechnung läuft im Daemon-Thread. `GET /cr/job/<job_id>` → `{state: running|done, done, total,
  elapsed, status, data}`. Jobs liegen **im Speicher** (`_CR_JOBS`, max. 6 fertige, nach 45 Min verworfen).
- Frontend pollt alle 3 s, toleriert 20 Fehlversuche in Folge, merkt den Job in `localStorage`
  (`grf_cr_job`) → Button **"RESUME LAST RUN"** nach Reload. Schalter `CR_USE_JOB` (`false` = alter
  Stream-Modus, weiter unterstützt).
- **Rollback:** `CR_USE_JOB=false` im Frontend, notfalls `git revert` des Commits "new background CR calc"
  (Anker/Tag `cr-before-job` = `cb0c1bd`). Deploy-Reihenfolge `admin_api.py` zuerst.
- Neustart des Railway-Services während eines Jobs verliert ihn (im Speicher). Zeitmessung steht im Log
  (`⏱ CR-Berechnung: 60 Leaderboards in 665s …`).

### CR-Erkenntnisse (Auswertungen 2026-11)

- CR = (gewichteter Faktor / bester)^Exponent; Zeitabstand % = CR^(1/Exp) − 1. Referenzzeit = Rang
  `max(min_rank, round(top%/100·N))` der Zeiten **des Autos** pro Stage. Leaderboards = ein Eintrag pro
  Fahrer und Klasse (beste Zeit) → keine Vergleiche zwischen gleichen Fahrern in derselben Klasse.
- **Pool-Effekt** (Feldzusammensetzung verzerrt CR): `cr_pool_effect_findings.md`.
- Konkrete Entscheidung (Themed, Klasse WRC 1997–2011, 13 Autos): berechnetes Ranking weitgehend übernehmen
  (Set "thresh10exp3"); Exponent liegt zwischen 2 und 3 (bei mehr Teilnehmern eher höher), das Auto mit
  CR 1.0 (C4) wird erfahrungsgemäß kaum gewählt und kann aus der Rechnung bleiben. Manuelle CR-Werte sind im
  Championship Setup immer möglich.

## Club-Stats-System (Session 10)

Jeder Club (nicht nur Themed/Teamed) hat einen Stats-Tab mit einem
3-fach-Umschalter — wichtig für zukünftige Änderungen, da hier schon
zweimal Missverständnisse zu echten Bugs geführt haben (s. Stolperfallen):

- **Current Championship** — 4 Kennzahlen, alle auf die aktuell
  laufende/zuletzt geöffnete Championship des Clubs beschränkt: Event
  Wins (Platz 1 im Gesamtergebnis), Event Podiums (Platz 1-3), Stage Wins
  (schnellste Stage-Zeit), Stage Podiums (Top-3-Stage-Zeit).
- **Championships Overall** — wer hat wie viele Championships insgesamt
  gewonnen (Rang 1 in `championship_standings`) bzw. auf dem
  Championship-Podium gestanden (Rang 1-3), über die komplette
  Club-Historie.
- **Events Overall** — dieselben Event Wins/Podiums wie bei "Current
  Championship", aber über ALLE Events der kompletten Club-Historie
  summiert, nicht nur die aktuelle Saison.

**Sechs Postgres-Funktionen** liefern die Daten (alle mit optionalem
`p_championship_id`-Parameter für Current/Overall-Unterscheidung, außer den
Championship-Funktionen, die immer club-weit sind):
`club_event_win_stats`, `club_podium_stats`, `club_stage_win_stats`,
`club_stage_podium_stats`, `club_championship_wins`,
`club_championship_podiums`. Grund für DB-seitige Aggregation statt
Frontend-Queries: mehrere gescheiterte Vorgänger-Ansätze (Batch-IN-Listen
zu lang bei 300+ Championships, PostgREST-Embedded-Filter warfen
NetworkErrors) — s. Stolperfallen.

**`championship_standings`** (neue Tabelle) speichert RaceNets EIGENEN,
dynamischen (fahreranzahl-abhängigen) Punktestand pro Championship —
abgeholt über `racenet_client.get_championship_standings()`, eine Methode,
die schon vor Session 10 im Client existierte, aber nie aufgerufen wurde.
Wird von `sync_championship_standings()` befüllt (delete-then-insert pro
Championship, da RaceNets Antwort ein kompletter Snapshot ist).

## Custom-Punktesysteme pro Club (Session 10)

Manche Clubs wollen ein eigenes, von GRFs Standard-Punktetabelle
abweichendes Scoring. Aktuell konfiguriert: **Club 14317** — Positions-
Punkte `[20,16,14,12,10,8,6,5,4,3,2,1,0]`, DNF = 0 Positions-Punkte
(behält aber Stage-Bonus-Punkte für Stages, die vor dem Ausfall gewonnen
wurden), +1 Punkt pro Stage-Sieg on top.

- **Backend:** `CUSTOM_SCORING`-Dict in `grf_sync.py`, geschlüsselt nach
  **championship_id** (nicht club_id!) — gilt bewusst nur für die explizit
  eingetragene Championship, nicht automatisch für eine spätere Saison
  desselben Clubs.
- **Frontend:** `CLUB_SCORING_INFO` in `index.html`, geschlüsselt nach
  club_id, enthält dieselben Zahlen zur Anzeige (Standings-Tab, Rules-Tab).
  Beide Stellen müssen bei Änderungen manuell synchron gehalten werden —
  kein Admin-UI dafür (bewusste Owner-Entscheidung, kleine Community).
- **Wichtiger, bereits gefundener Bug (behoben):** "Championships Overall"
  für einen Custom-Scoring-Club darf NICHT pauschal die eigene
  `event_results.total_points`-Aggregation für ALLE Championships des
  Clubs verwenden — nur für die eine tatsächlich konfigurierte
  Championship gilt das Custom-System. Jede ANDERE (auch historische)
  Championship desselben Clubs muss stattdessen `championship_standings`
  (RaceNets echte Platzierung) nutzen, sonst weicht der angezeigte
  Sieger vom tatsächlichen RaceNet-Ergebnis ab (konkret aufgetreten und
  gefixt: Club 14317, Championship "nr2").

## Stage-Interview-Funktion (Session 10, komplett neu)

RBR-artiges "Stage-End Interview": Fahrer klickt sich nach dem ersten
Stage-Ergebnis durch alle Stages eines Events, hinterlässt optional pro
Stage einen Kommentar, sieht am Ende eine Zusammenfassung mit
Bearbeiten/Kopieren/Discord-Posten-Optionen. Erreichbar über einen
🎙️-Button in der aufgeklappten Stage-Zeiten-Ansicht jedes Ergebnisses
(Themed, Teamed, generische Clubs — alle drei Kontexte).

**Kein Login.** Identitätsschutz stattdessen über einen 4-stelligen PIN
pro Fahrer:
- **Kein Self-Signup** — PINs werden AUSSCHLIESSLICH vom Admin (aktuell:
  nur der Owner selbst, "zephyr") im Admin-Panel-Tab "Interviews" vergeben.
  Bewusste Entscheidung gegen ein sichereres, aber aufwendigeres System
  (Hash, Discord-OAuth) — bei ~20 Nutzern in einer vertrauten Community
  nicht nötig.
- PIN wird im **Klartext** gespeichert (`driver_pins`-Tabelle) — die
  eigentliche Absicherung ist, dass diese Tabelle NICHT über den
  `anon`-Key erreichbar ist (kein RLS-Grant), nur der Service-Role-Key im
  Backend kommt ran.
- Beim Vergeben/Nachschlagen eines PINs wird der eingegebene Fahrername
  case-insensitiv gegen die kanonische `drivers`-Tabelle abgeglichen
  (`_resolve_canonical_driver_name()`) und IMMER unter der korrekten
  RaceNet-Schreibweise gespeichert — sonst würde die spätere
  Kommentar-PIN-Prüfung (case-sensitiver Exakt-Vergleich) den PIN nie
  finden. Eingabefeld hat Autocomplete gegen `/drivers/search`.
- **PIN-Reset hat KEINE Auswirkung auf bereits gespeicherte Interviews** —
  `driver_pins` und `stage_comments` sind komplett getrennte Tabellen,
  der PIN wird nirgends mit einem Kommentar verknüpft gespeichert.
- Admin-Panel-Tab "Interviews" → "Registered PINs" zeigt alle vergebenen
  PINs im Klartext (schneller Überblick, wer schon registriert ist) mit
  Lösch-Option pro Fahrer (löscht nur den PIN, keine Kommentare).

**Discord-Anbindung:** einfache Webhooks (kein laufender Bot). Jeder Club
kann einen eigenen Kanal bekommen (`club_discord_webhooks`-Tabelle,
Admin-Panel-Verwaltung), Auflösung über `event_id → championship_id →
club_id`. Ohne club-spezifischen Eintrag: Fallback auf die globale
`DISCORD_WEBHOOK_URL`-Umgebungsvariable (Railway). **Stand Session 10:
nur ein Test-Webhook eingerichtet — für die anderen ~10 Clubs müssen die
jeweiligen Kanal-Webhooks noch nacheinander im Admin-Panel eingetragen
werden, sobald die jeweiligen Club-Admins Bescheid wissen.**

**Bekannte Einschränkung:** Kommentare werden aktuell NIRGENDS direkt auf
der Website angezeigt (weder inline in der Ergebnistabelle noch sonstwo)
— nur über "Kopieren" oder "An Discord posten" sichtbar zu machen, plus
(bewusst nicht mehr vorhanden, s.u.) im Admin-Panel. Falls das später
gewünscht wird, bräuchte es eine eigene Lese-Ansicht — noch nicht gebaut.

**Bewusst NICHT gebaut / wieder entfernt:** eine Kommentar-Moderations-
Ansicht (einzelne Kommentare auflisten + löschen können) wurde gebaut,
dann auf Owner-Wunsch wieder aus dem Admin-Panel entfernt — Begründung:
Löschen im Admin-Panel entfernt den Post NICHT aus Discord, und Fahrer
können dort ohnehin frei posten, der praktische Nutzen einer
Lösch-Funktion für einzelne Kommentare war zu gering. Die Backend-
Endpunkte (`GET/DELETE /admin/comments`) existieren noch (harmlos,
ungenutzt), falls das Feature später doch gebraucht wird.

**Mobile-Feinschliff** (mehrere Runden Nutzer-Feedback):
- Interview-Button war bei Themed/Teamed anfangs immer sichtbar statt nur
  bei aufgeklappter Zeile — CSS-Klassen-Fehler (`.slim-detail-extra`
  fehlte), gefixt.
- Bildschirmtastatur verdeckte den "Next"-Button — gelöst über die
  **VisualViewport-API**: Modal-Höhe/-Position wird live an
  `window.visualViewport` angepasst, reagiert auf `resize`/`scroll`-
  Events während die Tastatur auf-/zuklappt.
- Autofokus (Tastatur öffnet automatisch beim Erscheinen eines
  Eingabefelds) ging beim Viewport-Fix verloren — Ursache: `.focus()`
  wurde aufgerufen, BEVOR das Overlay auf `display:flex` gesetzt war;
  Elemente in einem noch `display:none`-Elternteil sind in echten
  Browsern grundsätzlich nicht fokussierbar (jsdom, die Test-Umgebung,
  erzwingt diese Regel NICHT so streng wie echte Browser — Vorsicht bei
  ähnlichen Fokus-Tests, jsdom kann hier falsch-positiv sein). Fix:
  Overlay zuerst sichtbar machen, dann erst rendern/fokussieren.
- Generische Clubs zeigten aufgeklappte Stage-Zeiten auf Mobile als
  starre `<table>`-Spalten (liefen seitlich aus dem Bild) — Themed/Teamed
  hatten das nie, weil sie für Mobile schon immer ein eigenes,
  umbrechendes Badge-Grid (`.slim-badge`) statt einer Tabelle nutzen.
  Generische Clubs haben jetzt dieselbe Zwei-Renderer-Aufteilung
  (Desktop: Tabelle, Mobile: Badge-Grid) wie Themed/Teamed.

**FAQ-Text für Stats + Interview-Funktion ist geschrieben (Session 10),
aber noch NICHT ins Handbook eingebettet — wartet auf Owner-Freigabe.**
Beim nächsten Mal: prüfen ob freigegeben, dann in den `page-handbook`-Block
in `index.html` einbauen (Muster: bestehende `.faq-card`-Einträge dort).

## Weitere Features seit v1.7 (Stand 2026-11)

- **Multiclass (v1.7, 24.10.2026, fertig):** `championships.multiclass_partners` (Liste von Partner-
  Championship-IDs) + `double_starter_rule` (`worst` | `best` | `both`). Zwei RaceNet-Clubs laufen parallel,
  die Website zeigt EIN gemeinsames Ergebnis unter dem Hauptclub (Namen "Club A + Club B", `mcJoinNames`);
  Partnerclub verschwindet aus Clubs-Tab/Statusleiste. Doppelstarter: nur ein Lauf zählt (Standard der
  schlechtere), der andere steht grau mit hypothetischem Platz/Punkten (`event_results.is_invalid`,
  `hyp_position`, `hyp_points`). Loyalty-Auto = Auto des zählenden Laufs im ersten Event. Schema:
  `multiclass_schema*.sql`. Setup: Championship Setup → Multiclass-Abschnitt.
  **Fix 28.11.2026 (noch nicht deployt):** `getMulticlassLabelMap` (Club-Übersicht) nahm bisher nur
  Championships MIT Partnern und deckte so eine neue Single-Club-Championship zu. Jetzt zählt pro Club die
  **neueste** Championship (`order=start_date.desc.nullslast`); nur wenn sie Partner hat und nicht länger als
  30 Tage beendet ist, bekommt der Club den "+"-Namen.
- **Rules-Boxen:** Themed → Tab "Challenges & Rules" → "Championship Rules" zeigt (neu, 28.11.) zuerst die
  Best-of-Regel (`_bestOfTitle`), dann Multiclass an/aus + Doppelstarter-Regel. Die dauerhaften Themed-Regeln
  (Punktetabelle, CR, DNF, Loyalty +50) stehen im Tab "Ruleset".
- **Fehlende Stage-Zeit (v1.8):** Hat ein Fahrer das Event beendet, aber auf einer Stage keine Zeit, rechnet
  der Sync die **Maximalzeit der Strecke** ein (`grf_sync.stage_max_ms`, Stufen nach Streckenlänge: ≤7 km
  8 Min, ≤15 km 16, ≤25 km 25, darüber 35; `STAGE_MAX_TIERS_KM`); das Frontend zeigt sie orange mit `*`
  (`stageMaxText`, Stufen müssen mit dem Sync übereinstimmen). DNF = exakt die Maximalzeit. Streckenlänge
  kommt aus `stages.distance_km` (Spalten via `route_columns.sql`, Nachfüllen `route_backfill.py`).
- **Stage Interview:** zusätzlich letzter Schritt "Rally Summary" für das ganze Event (leeren löscht).
- **Custom-Scoring / Punktemodi (28.11.2026, noch nicht deployt):** Modi stehen in `scoring_modes.py`
  (`SCORING_MODES`, gespiegelt als `SCORING_MODES` in `index.html` — synchron halten):
  `rally2_event` = bisherige Group-Rally2-Regel (Positionspunkte 20,16,14,12,10,8,6,5,4,3,2,1,0 nach
  Event-Gesamtzeit, DNF 0, +1 pro Stage-Sieg, auch bei DNF); `rally2_stage` = neue Regel (gleiche Punktefolge
  **pro Stage**, letzte Stage = Power Stage ×2, keine Punkte ohne gültige Zeit, Event-DNF behält Stage-Punkte,
  gleiche Zeit = gleicher Platz, kein Stage-Sieg-Bonus); `standard` = GRF-Standard.
  Auflösung je Championship (`grf_sync.resolve_scoring_mode`): `championships.scoring_mode` (SQL
  `scoring_mode.sql`) → Club-Standard (`system_config` `scoring_default:<club_id>`, gilt nur für
  Championships **ohne** `event_results`; der Sync schreibt ihn dann fest in `scoring_mode`) → alte Regel
  `CUSTOM_SCORING_CLUBS` (14317 ab `2pBfWYxRdRTDb1tCP` → `rally2_event`). Admin → Championship Setup →
  "Punktesystem": Dropdown, "ALS CLUB-STANDARD SETZEN", "PUNKTE NEU BERECHNEN" (`/scoring/recompute`, rechnet
  `event_results` einer Championship nur aus Supabase-Daten neu — nötig nach Moduswechsel, da der Sync fertige
  Events nicht neu verarbeitet). **"VORSCHAU"** (`POST /scoring/preview {championship_id, mode}`) rechnet
  dieselbe Logik (`_scoring_compute` in `admin_api.py`) OHNE zu speichern und zeigt neu vs. jetzt
  (Overlay, Stage-Details, Export "KOPIEREN (DISCORD)" und "EXCEL"). Excel-Export (`csPrevBuildWorkbook`)
  lädt ExcelJS 4.4.0 erst beim Klick vom jsDelivr-CDN; Blatt "Comparison" (je Event NEW/NOW, Summen, Platz
  jetzt, Δ) und "Stage points" (Power Stage orange, Stage-Sieg gelb); Events ohne Ergebnisse werden weggelassen.
  Endpunkte: `GET /scoring/config`, `POST /scoring/club-default`.
  Plan Group Rally2: aktuelle Championship läuft mit `rally2_event` zu Ende, Club-Standard `rally2_stage` für
  alle künftigen. `CLUB_SCORING_INFO` in `index.html` schaltet weiterhin pro Club die Tabs Standings/Rules frei.
- **Changelog:** `CHANGELOG`-Array in `index.html` (neueste zuerst), plus **Versions-Badge von Hand**
  (`#site-version-badge`). v1.8 (21.11.2026, "GRF Teamed"): knappe Einzeiler (Teamed, Placement,
  Loyalty-Anteil, Maximalzeit, Rally Summary, Rally2-Punkte, CR-Hintergrundjob). Stil: sachlich, kurz.

## Wichtige Tabellen (Supabase)

- `drivers` — Overall-Ratings + `elo_inactive`-Flag; auch kanonische
  Namensbasis für Fahrer-Autocomplete (`/drivers/search`)
- `driver_track_ratings` — Track-Ratings (Frontend liest Track-Daten
  aktuell aber aus `elo_state.state_json`, nicht direkt aus dieser Tabelle)
- `elo_state` — einzige Zeile, kompletter Rating-Stand als JSON (~1,5 MB)
- `elo_history` — tägliche Overall-Snapshots für Δ 7D
- `championship_standings` (Session 10) — RaceNets eigener Punktestand
  pro Championship, `(championship_id, driver_name)` PK. Öffentlich
  lesbar (anon SELECT), Schreiben nur über den Sync.
- `stage_comments` (Session 10) — Stage-Interview-Kommentare,
  `(event_id, stage_id, driver_name)` UNIQUE (editierbar statt Duplikate).
  Öffentlich LESBAR, aber NICHT über den anon-Key beschreibbar — Schreiben
  läuft ausschließlich über die Backend-Endpunkte (prüfen den PIN vorher).
- `driver_pins` (Session 10) — PIN pro Fahrer, Klartext. **Komplett vom
  anon-Key abgeschottet** (kein RLS-Grant), nur Service-Role-Key kommt ran.
- `club_discord_webhooks` (Session 10) — Discord-Webhook-URL pro Club.
  Ebenfalls **komplett vom anon-Key abgeschottet**, wie `driver_pins`.
- RLS: `drivers`, `elo_history`, `elo_state`, `driver_track_ratings`,
  `championship_standings`, `stage_comments` haben `"public read"`
  (`FOR SELECT USING (true)`) für den `anon`-Key. `driver_pins` und
  `club_discord_webhooks` bewusst NICHT.

## GRF Teamed (Club 39230) — Stand 2026-11-28

Erste Teamed-Saison: Spieler melden sich an, wünschen sich genau EINEN Partner, das Backend lost
ausgeglichene Teams aus (live aufgedeckt als "Team Reveal"). Alle Dateien: `team_signup.py` (Anmeldung,
Wünsche, Teamnamen, Reveal-Zeit, Admin), `team_lottery.py` (Rechenlogik), `team_draw.py` (Admin-Endpunkte
Vorschau/Speichern), `placement_resolve.py` (Placement), SQL: `team_signup.sql`, `team_draw.sql`,
`team_size.sql`, `team_reveal.sql` (Spalte `championships.reveal_at`), Selbsttest `teamed_selftest.js`.
Alle diese Python-Module liegen neben `admin_api.py` und MÜSSEN mit deployt werden.

### Daten / Tabellen
- `team_signups` (öffentlich lesbar = Anmelde-Pool), `team_wishes` (**GEHEIM**, nur service_role),
  `team_draw_runs` (Protokoll mit Seed). `team_signups`/`team_wishes`/`team_draw_runs` haben TEXT
  `championship_id` **ohne FK**; `teams`/`team_members`/`championship_rules` hängen per Cascade an
  `championships` (`team_members` hat KEINE championship_id, nur team_id + driver_name).
- `championships`: `signup_open`, `signup_deadline`, `team_size_pref` (2–8, Standard 3), `reveal_at`,
  `best_of_events`, `start_date`.
- Ein **"ohne RaceNet" angelegtes** Championship hat die id `manual-<12 hex>`; im RaceNet-Modus ist die
  RaceNet-id die Championship-id. Ein Wechsel erfordert Re-Key aller TEXT-Tabellen (Skript lag vor:
  `team_rekey.sql`); deshalb wurde das RaceNet-Club-Championship **zuerst** angelegt, dann die Anmeldung geöffnet.
- **Seitenauswahl:** Die Teamed-Seite nimmt die Championship mit einem Event im Status 1, sonst
  `order=start_date.desc` — **NULL-`start_date` sortiert dabei zuerst** (Problem mit `teamed-test`).
  Das echte Championship braucht deshalb immer ein gesetztes `start_date`.

### Anmeldung & Wünsche
- Identität über **Fahrer-PIN** (`driver_pins`, Klartext, abgeschottete Tabelle). Falsche PINs → pro IP
  Sperre (HTTP 429). Endpunkte: `/teamsignup/status|register|unregister|wish|wish/delete`; Admin:
  `/admin/team-signup/config|overview|remove`. Wünsche suchen den Partner in `drivers`. Neue Fahrer ohne
  ELO-Eintrag bekommen ihren PIN vom Admin "blind" über den exakten RaceNet-Namen (Admin → Interviews →
  PIN generieren), so hat es der Owner beim Testfahrer gemacht; der Name muss mit dem RaceNet-Anzeigenamen
  übereinstimmen.
- **Genau ein Wunsch**, kein Wunsch auf sich selbst, keine negativen Wünsche. Wunsch auf nicht Angemeldete
  erlaubt, zählt aber nur, wenn der Partner bis zur Deadline angemeldet ist (`analyze_wishes`:
  `firm_groups` = Kreise der Länge 2 … `pref+1`, `soft_wishes`, `void_wishes`, `free_players`).
- **Was der Spieler sieht (geändert 21.11.2026):** den Status seines EIGENEN Wunsches (`wish_state` in
  `team_signup.py`, `s.wish.state` im Frontend): `void` (Partner nicht angemeldet, gelbe Warnung),
  `mutual` (Partner hat zurückgewählt), `chain` (Kette schließt sich, mit Gruppengröße), `open` ("X is
  signed up but has not picked you (yet)"). Er sieht **nie, wer ihn selbst gewählt hat**. Texte
  bewusst ohne Zusicherung ("unless the balancing can't allow it") und ohne "süße" Zusätze.
- Anmeldedialog zeigt Placement-Status (s. unten) und die Regel "alle Events fahren, höchstens eines
  darf ausgelassen werden".
- Admin-Panel → Team Sign-up: Anmeldung öffnen/schließen + Deadline, Wunsch-Teamgröße, Übersicht mit
  Gruppenanalyse, Draw-Vorschau/Speichern, Reveal-Zeit ("Test: in 2 min" für Probeläufe).

### Placement (Spieler ohne ELO)
- Pflicht vor der Auslosung (Selbsteinschätzung verworfen). Fahrer setzt Zeiten auf **drei trockenen
  RaceNet-Time-Trial-Stages** (Autowahl frei, nur Rohzeiten, kein CR):
  1. **Central Europe Rally – Vítová – Rally3** (route 374, class 22)
  2. **Secto Rally Finland – Saakoski – F2 Kit Car** (route 206, class 11)
  3. **EKO Acropolis Rally Greece – Parnassós – Group B (RWD)** (route 304, class 5)
  (Konfiguration `PLACEMENT_STAGES` in `placement_resolve.py`. Ursprünglich am 10.11. andere Stages
  vorgesehen – Portugal/Celeiro, Iberia/Les Voltes, Oceania/Mangapai – inzwischen im Code ersetzt (die IDs
  der neuen stammen aus der Kandidatensuche). **Die Stages müssen in Guide-Text und Discord zum Code passen** (Guide in
  `index.html` Abschnitt 2 nennt sie jetzt).)
- Berechnung: Zeit → Quantil unter den ELO-Fahrern auf derselben Rangliste → μ an derselben Stelle der
  μ-Verteilung (gedeckelt auf das höchste Referenz-μ); Mittel der gefundenen Stages;
  `PLACEMENT_SIGMA = {3:200, 2:250, 1:300}`, keine Zeit → 1500/σ350 ("unrated"). Mindestens
  `PLACEMENT_MIN_REF = 20` ELO-Fahrer pro Stage als Referenz (aktuell 39 / 104 / 72).
- Der Name wird **exakt (casefold) gegen `displayName` der Rangliste** verglichen; Ranglisten werden
  **10 Min gecacht** (`LB_CACHE_SECONDS=600`, Aufruf nach Ablauf liefert zunächst den alten Stand und lädt
  im Hintergrund nach → Dialog ggf. zweimal öffnen). RaceNet zeigt neue Zeiten teils verzögert.
- Endpunkte (Admin): `POST /admin/placement/resolve` (Stage-Namen → IDs), `/admin/placement/candidates`
  (Kandidatensuche), `POST /admin/placement/rating {names:[…]}` → pro Fahrer `mu`, `sigma`, `stages:[{label,
  ref_n, time_s}]`. **Diagnose:** `time_s: null` = Name/Variante/Klasse/trocken passt nicht oder Zeit noch
  nicht in der Rangliste; `ref_n < 20` = Referenz zu klein. Der Draw nutzt `placement_ratings` automatisch
  für Unrated-Fahrer (Vorschau markiert sie; 2er-Teams sollen nur Fahrer mit gesichertem Rating bekommen).

### Auslosung (`team_lottery.py`, `team_draw.py`)
- **Erwartete Punkte aus dem Punktesystem** (nicht ELO-Summe): `expected_points()` simuliert 4000 Events
  (Rang = gauss(μ, σ) + Gumbel-Rauschen mit Skala 400/ln10) und bildet den Rang auf `POINTS = [50, 44, 40,
  38, 36, 34, 32, 30, 28, 26, 25, 24, 23, 22, 21, 20, 19, 18, 17, 16, 15, 14, 13, 12, 11, 10, 9, 8, 7, 6]`
  (danach 6) ab. **Keine** DNF-Raten, kein CR, keine Boni, keine Loyalty in der Auslosung. Unrated =
  (1500, 350). Es werden die **rohen μ/σ** (Overall) verwendet, nicht das konservative ELO (μ − 1,5σ).
- Teamwert = Summe der erwarteten Punkte; **Toleranz 10 %**. Teamgröße `pref ±1` normal, `±2` nur im Notfall
  (Warnung in der Vorschau), nie < 2. Teamanzahl ergibt sich aus der Teilnehmerzahl (kein Limit außer
  100 Anmeldungen wegen Rechenzeit). Feste Gruppen (Wunsch-Kreise) höchstens `pref+1`; lassen sie sich nicht
  in 10 % einordnen, werden sie aufgelöst und der Admin informiert. Mehrere Aufteilungen mit festem Seed,
  gewählt wird die mit den meisten erfüllten einseitigen Wünschen (nur ohne Verletzung des Ausgleichs).
- **Vorher berechnen, live aufdecken**, kein Live-Würfeln. Seed wird in `team_draw_runs` protokolliert.
  Backtest (4 S1600-Events): Auslosung so gut wie möglich; tatsächliche Abweichung 24–40 % (Rauschgrenze
  Median 23–28 %) → "gleich stark im **Erwartungswert**, nicht im Ergebnis" kommunizieren.
- Platzhalter-Teamnamen "Team [Farbe]" (25 Farben, danach "Team Pink 2"), Spieler können den Namen über
  "Show team" (PIN) ändern: 2–24 Zeichen, eindeutig pro Championship, **gesperrt ab dem ersten Event**
  (Status 1/2 oder Startzeit erreicht); Admin kann jederzeit überschreiben (`/admin/team-name/set`).
- **Reveal-Animation (abgestimmt 21.10.2026):** Live durch den Admin gestartet (läuft automatisch, Pause/Skip),
  später für alle als Wiederholung. Optik GRF/Win98 (VT323, anthrazit, Bevel-Rahmen, harte `steps()`-Bewegung).
  **Ein Bildschirm, nie Seiten-Scroll:** 1/3 Pool (alle Namen als Kacheln, gezogene wandern ans Ende und werden
  grau), 2/3 Teams, immer komplett sichtbar (Spalten und Schriftgröße aus Teamanzahl und Fläche berechnet);
  Banner mit dem Namen schwebt über dem Pool; Menü hinter Zahnrad. Ziehung: zufällige Reihenfolge der Spieler,
  Banner-Trommel → Name rastet ein → Rahmen springt zufällig über die Teams (nie zweimal dasselbe in Folge, die
  letzten 3 Sprünge langsam) → Name fliegt ins Team, Karte wächst; die letzten 3 Ziehungen bewusst langsamer.
  **Bewusst nicht:** "Wunsch erfüllt"-Banner/Hervorhebung von Gruppen (niemand soll sich als "zuletzt gewählt"
  fühlen), Live-Emoji-Reaktionen, Pflicht-Sound, Hash-Veröffentlichung; Plätze ohne Größenangabe (Karten wachsen).
- **Reveal-Zeit:** `/teamreveal/now` liefert die Serverzeit (alle sehen den Reveal gleichzeitig), Live-Popup
  10 Min vorher, danach Wiederholung. Server liefert nur so viele Zuordnungen, wie schon aufgedeckt sind.
  Bewusst ohne "Wunsch erfüllt"-Hervorhebung, ohne Sound als Pflicht.
- Selbsttest in der Browser-Konsole: `await teamedSelfTest()` (12 erfundene Fahrer `ZZ_selftest_*`, Option
  `keep:true` zum Nachsehen, `cleanupOnly:true` zum Aufräumen). Manueller Reveal-/Mobile-Test steht noch aus.

### Wertung (Frontend `loadTeamedStandings`, Abschnitt 7b in `index.html`)
- Punkte pro Fahrer und Event = `event_results.total_points` (Standard-Punktetabelle × CR; **DNF = 2
  Rangpunkte × CR**; Teamed hat kein Custom-Scoring). Runden-Totals werden gerundet (WYSIWYG).
- **Best-of-N (`championships.best_of_events`) gilt PRO FAHRER**: jeder Fahrer zählt seine N besten Events,
  das schwächste wird gestrichen — **vor** der Team-Summe. Geplant/eingestellt: 4 Events, "best 3 of 4".
  Alle Fahrer zählen für das Team (keine "beste 3 Fahrer"-Regel).
- **Loyalty (Teamed, geändert 21.11.2026):** Bonus-Topf = **50 × `team_size_pref`** (bei 3 → 150 Punkte pro
  Team). Jedes Mitglied, das die ganze Saison bei **genau einem Auto** bleibt (`vehicles.size === 1`), bringt
  dem Team seinen Anteil `Topf / Mitgliederzahl`; Team-Bonus = `round(Topf × loyalN / Mitglieder)`. Jeder
  entscheidet allein über sein Auto (keine Absprache), keine Alles-oder-nichts-Regel, Teamgröße ohne
  Vorteil. Anzeige "✓ +100 (2/3)" (`_teamLoyaltyHtml`). Alte Regel war +50 einmal pro Team nur wenn ALLE
  loyal waren. **Themed** nutzt weiter +50 pro Fahrer (eigener "TEMPORÄRE TEAM-STANDINGS"-Block, nicht
  angefasst). Ein Mitglied ohne Start zählt im Nenner, ist aber nicht loyal.
- Teamed-Tab **"Rules"** (vorher "Bonus Rules"): oben Grundregeln (Team score, Event points, DNF, "Best N of
  M events count" — live aus `best_of_events`/Eventzahl, "of M" nur wenn M > N —, Taking part), darunter
  die Bonus-Challenges (`championship_rules` + Loyalty).
- Guide-Tab "How It Works" (statisches HTML mit `g-pref`/`g-maxgroup`/`g-loyalpool`-Platzhaltern, die per JS
  aus `team_size_pref` gefüllt werden): Anmeldung, ELO/Placement mit den 3 Stages, Wünsche inkl.
  Status-Erklärung, Auslosung, Reveal, Teamname, Abschnitt 7 "Loyalty bonus".

### Entscheidungen / Hintergrund (nicht erneut aufrollen)
- **Starker Neuling vs. etablierter Fahrer** (Fall StoryVS_TTV vs. GTI_1990, 11/2026): Ein Neuling kann pro
  Event höchstens ≈ K an μ gewinnen (K = 55·kσ/350, für Neulinge ≈ 31), deshalb ist er die ersten ~10–15
  Events systematisch zu niedrig eingestuft, auch wenn er die Duelle klar gewinnt (6 von 8 gegen GTI, μ-Abstand
  nur 16 ≈ 0,5 erwartete Punkte von ~38). Owner lehnt manuelle Einzelkorrektur ausdrücklich ab. Mögliche
  prinzipielle Lösung (nicht gebaut): K für Fahrer mit hohem σ anheben (Glicko-Idee) und per Backtest mit
  einem `event_results`-Export prüfen; sonst "ELO-Update direkt vor der Auslosung".
- Bradley-Terry-Batch-Fit (`batch_fit_ratings`) existiert, wurde für Live-Ratings verworfen (Gewichtung auf
  das ganze Feld gewünscht).
- **2er-Teams** nur für gesichertes Rating; **ELO-Basis = Overall** (nicht klassenspezifisch) – Entscheidung
  steht formal noch aus.
- Offene Regel-Fragen: Nachmelder nach der Deadline, Abmeldung/Ausfall nach der Auslosung, Mindest-/Maximal-
  teilnehmer (technisch Min 2·max(2, pref−1), Max 100), Tie-Break.
- Bekannt: bereits geschlossene Events mit altem falschen `is_dnf` müssten einmal neu synchronisiert werden;
  für Teamed soll `best_of_events = Events − 1` gelten (bei 4 Events also 3).

## ⚠️ Supabase ändert ab 30.10.2026 die Data-API-Grants (Hinweis-Mail vom 20.10.2026)

Ab dem **30. Oktober 2026** gewährt Supabase für **neue** Tabellen im
`public`-Schema bei **bestehenden Projekten** nicht mehr automatisch
Data-API-Zugriff (supabase-js, PostgREST, GraphQL). **Bestehende Tabellen
sind NICHT betroffen** — sie behalten ihre Grants.

- **Gilt für jede Tabelle, die ab dem 30.10. neu angelegt wird** — auch über
  Migrationen, die das Schema neu aufbauen (neue Projekte, Preview-Branches,
  lokales `supabase db reset`). Ohne expliziten `GRANT` kommt von der API
  `permission denied` — die Fehlermeldung enthält das auszuführende
  Statement.
- **Regel für jede künftige `CREATE TABLE` (SQL-Dateien, Migrationen,
  Schema-Skripte):** im selben Skript direkt die Grants mitliefern:
  ```sql
  grant select on public.<tabelle> to anon;
  grant select, insert, update, delete on public.<tabelle> to authenticated;
  grant select, insert, update, delete on public.<tabelle> to service_role;
  ```
  Wichtig: **auch `service_role`** — das Backend (`admin_api.py`,
  `grf_sync.py`) schreibt über den Service-Role-Key und braucht den Grant
  künftig ebenfalls, RLS-Bypass ersetzt ihn nicht.
- **Abschottung beibehalten:** Tabellen, die bewusst NICHT über `anon`
  erreichbar sein sollen (`driver_pins`, `club_discord_webhooks`,
  `system_config`), bekommen **keinen** `anon`-Grant (und am besten auch
  keinen für `authenticated`) — nur `service_role`. Nicht pauschal die
  Vorlage oben kopieren.
- Bei bestehenden SQL-Dateien im Projekt (`supabase_schema.sql`,
  `driver_stats_summary.sql`, `club_narrative.sql`, ...) fehlen teils
  `service_role`-Grants (z.B. hat `driver_stats_summary.sql` nur
  `GRANT SELECT ... TO anon, authenticated`). Für bestehende Tabellen
  unkritisch; nur relevant, falls das Schema irgendwo neu aufgebaut wird
  (neues Projekt, Branch, `db reset`) — dann Grants ergänzen.
- Welche Tabellen die Data API überhaupt exponiert, steht in den
  Supabase-Projekteinstellungen unter "Data API settings".

## Bekannte Stolperfallen

- **RaceNet-Feldpfade NIE unabhängig neu raten** (Session 9): `grf_sync.py`s
  `extract_dates()` ist die einzige geprüfte, funktionierende Referenz für
  Datum/Location-Parsing — `admin_api.py` importiert sie
  (`from grf_sync import extract_dates, parse_date`) statt sie zu
  duplizieren. Bei jedem neuen RaceNet-Feldzugriff: erst in `grf_sync.py`/
  `racenet_client.py` nachsehen, ob's das schon gibt, bevor man rät.
- **"Klasse" (vehicle_class) kommt NICHT zuverlässig von RaceNet** — ist eine
  rein owner-gepflegte Taxonomie (`vehicle_classes_data.py`), RaceNet kennt
  sie nicht in nutzbarer Form. Bleibt bewusst manuelle Admin-Auswahl im
  Championship Setup, kein Bug.
- **Versions-Badge** im Seitenkopf (`#site-version-badge` in `index.html`)
  ist reines statisches HTML, wird NICHT automatisch aus dem
  `CHANGELOG`-Array gezogen — bei jedem neuen Changelog-Eintrag separat von
  Hand anpassen. `renderChangelog()` selbst nimmt automatisch
  `CHANGELOG[0]` für die Home-/Handbook-Anzeige, nur das Badge im Header
  ist der manuelle Teil.
- **"Code ist nachweislich korrekt, aber Seite zeigt's nicht"** → zuerst
  Vercel-Deployments-Tab prüfen (Branch + Commit-Hash des
  Production-Deployments vs. letzter GitHub-Commit), bevor im Code gesucht
  wird. War in Session 8 schon einmal die Ursache (Branch-Mismatch).
- **Supabase Free Plan, Egress-Limit 5GB/Monat:** `/elo/update` hat früher
  bei JEDEM Sync (auch Delta) die komplette Event-Historie neu geladen →
  Egress-Notfall (89% verbraucht). Fix: Delta-Syncs (`force=False`) laden
  seit Session 8 nur noch Championships der letzten 90 Tage. `force_reset`
  lädt weiterhin alles. **Bei Egress-Problemen zuerst hier nachsehen.**
- **`CREATE OR REPLACE FUNCTION` mit geänderter Parameterliste ersetzt
  NICHT die alte Funktion, sondern legt eine zweite, überladene Version
  an** (Session 10, tatsächlich aufgetreten): beim Erweitern von
  `club_podium_stats`/`club_stage_win_stats` um einen zusätzlichen
  optionalen Parameter entstanden zwei parallele Funktionen mit
  demselben Namen — PostgREST konnte beim Aufruf mit weniger Argumenten
  nicht mehr eindeutig entscheiden, welche gemeint ist (PGRST203-
  Mehrdeutigkeitsfehler), was sich im Frontend als leises "No Results
  Yet" tarnte, nicht als sichtbarer Fehler. **Fix: bei jeder Änderung an
  einer Postgres-Funktionssignatur immer erst `DROP FUNCTION IF EXISTS
  <name>(<alte Parameterliste>);` ausführen, dann erst neu anlegen.**
  Verifikation: `select proname, pronargs from pg_proc where proname =
  '...'` sollte danach genau eine Zeile pro Funktionsname zeigen.
- **RaceNet-Client-Methoden können eingebaute, stille Limits haben, auch
  wenn die Methode selbst Pagination unterstützt** (Session 10,
  tatsächlich aufgetreten): `get_championship_standings()` hatte einen
  `max_results=100`-Default-Parameter, der die (funktionierende!)
  Cursor-Pagination nach der ersten Seite abbrechen ließ — sichtbar nur
  als auffällig viele exakt gleiche "100 driver(s)"-Log-Zeilen bei
  größeren Championships. Fix: Aufrufer muss `max_results` explizit
  hoch genug setzen (aktuell 10000). **Bei jeder Nutzung einer
  RaceNet-Client-Methode mit einem `max_results`-artigen Parameter:
  Default-Wert im Client-Code prüfen, nicht blind vertrauen, dass "die
  Methode ja paginiert" automatisch bedeutet, dass sie auch alles holt.**
- **jsdom (Test-Sandbox) bildet nicht jede Browser-Eigenheit korrekt ab**
  (Session 10): `.focus()` auf ein Element innerhalb eines
  `display:none`-Elternteils schlägt in echten Browsern fehl (Element
  nicht fokussierbar), in jsdom aber nicht — ein entsprechender
  automatisierter Test wäre fälschlich grün, obwohl der Bug in echten
  mobilen Browsern real war. Bei fokus-/sichtbarkeitsbezogenen Bugs im
  Zweifel auf reales Geräte-Feedback verlassen, nicht nur auf jsdom-Tests.
- **RaceNet-Refresh-Token läuft bewusst nur 24h** (untypisch kurz für
  einen Refresh-Token — genau deshalb existiert der ganze
  Auto-Rotations-Mechanismus über `system_config.racenet_refresh_token`).
  Läuft die Rotation einmal aus (z.B. weil ein Sync länger fehlgeschlagen
  ist), braucht's eine einmalige manuelle Erneuerung. **Zwei Dinge dabei
  leicht übersehen (Session 10, tatsächlich passiert):**
  1. **ZWEI Railway-Services nutzen `racenet_client.py` und brauchen BEIDE
     den frischen Cookie-Wert in ihrer eigenen `RACENET_REFRESH_TOKEN`-
     Variable** — nicht nur `grf_sync.py`, auch `admin_api.py` (importiert
     `RacenetClient` direkt, für Admin-Panel-Funktionen wie den Car Rating
     Calculator). Nur eine der beiden Variablen zu aktualisieren reicht
     nicht.
  2. **`RACENET_TOKEN_RESET=1` darf immer nur bei EINEM der beiden
     Services gleichzeitig gesetzt sein, nie bei beiden.** Mit `RESET=1`
     ignoriert der Bootstrap bewusst Supabases bereits rotierten Token und
     erzwingt stattdessen den statischen Env-Var-Wert — haben beide
     Services das gleichzeitig aktiv, überschreibt sich das gegenseitig
     (wer zuletzt startet, wirft die frische Rotation des anderen wieder
     raus und erzwingt den alten, bei RaceNet schon "verbrauchten" Wert
     zurück). Vorgehen: `RESET=1` nur bei `grf_sync.py` setzen (läuft
     zuverlässig alle 10 Min), `admin_api.py` NICHT anfassen — holt sich
     den frisch rotierten Wert danach automatisch selbst aus Supabase.
     Sobald ein Lauf erfolgreich war: `RACENET_TOKEN_RESET` auch bei
     `grf_sync.py` wieder auf 0/löschen, sonst wird bei jedem künftigen
     Neustart wieder der alte statische Wert erzwungen statt der
     automatischen Rotation zu vertrauen.
  3. **Symptom bei falsch kopiertem/schon wieder rotiertem Cookie-Wert:
     HTTP 204 (nicht 400/401) beim Refresh-Versuch** — kam in der Praxis
     vor, wenn der Browser-Tab zwischen Kopieren und Einfügen noch im
     Hintergrund mit racenet.com kommuniziert und den Cookie dadurch
     bereits erneut rotiert hat, bevor Railway ihn verwenden konnte. Fix:
     alle anderen RaceNet-Sessions/Tabs/Geräte vorher schließen, dann
     kopieren → sofort einfügen → sofort redeployen, ohne Pause dazwischen.

  **Mutmaßliche Ursache des konkreten Vorfalls (zwei Theorien, beide
  plausibel, nicht zweifelsfrei unterscheidbar):** (a) die zeitgleiche
  Supabase-"Intermittent latency in Eastern US"-Störung ließ vermutlich
  einen routinemäßigen Token-Rotations-Schreibvorgang scheitern — da jeder
  Cron-Lauf in einem frischen, flüchtigen Container startet (kein lokaler
  Fallback, Supabase ist der EINZIGE Gedächtnis-Ort), macht ein einziger
  verpasster Schreibvorgang den in Supabase gespeicherten Token sofort
  wertlos (RaceNet rotiert bei jeder Nutzung, der alte Wert ist dann schon
  "verbraucht"). (b) Ein manueller Browser-Login desselben Owners in den
  automatisierten Account kann unabhängig davon ebenfalls eine Rotation
  ausgelöst haben, die dem Skript "den Boden unter den Füßen wegzieht".
  **Resilienz-Fix (Session 10):** `_supabase_save_refresh_token()` hatte
  bisher nur einen einzigen Versuch mit 5s Timeout — jetzt 3 Versuche mit
  Backoff (2s/4s) und 10s Timeout, plus eine unübersehbare
  "❌ ACHTUNG"-Logzeile, falls auch das scheitert. Macht das System robuster
  gegen genau solche kurzen Supabase-Latenzspitzen, behebt aber nicht
  Theorie (b) — ein manueller Login in den automatisierten Account bleibt
  ein Risiko, nach Möglichkeit vermeiden.

## Bewusst NICHT übernommene Ansätze

TrueSkill, Glicko-2, rollierendes Form-Fenster, kompletter Sigma-Verzicht
(getestet: führt zu Überreaktion/Instabilität statt mehr Fairness),
kombinierte Track-Filter gleichzeitig (Engine unterstützt das strukturell
nicht — jeder Track ist unabhängig). Für die Interview-Funktion: echtes
Login/OAuth (PIN-System reicht der Community-Größe), PIN-Hashing (Klartext
+ abgeschottete Tabelle reicht), voller Discord-Bot statt einfachem
Webhook (kein Bedarf an Zwei-Wege-Interaktion).

## Championship Setup — Zielbild: 3 Modi (Owner-Vorgabe, Session 9)

Admin → Championship Setup soll perspektivisch klar in drei Modi getrennt
sein, mit unterschiedlichen Untermenüs. Aktueller Bau-Status unverändert
seit Session 9:

1. **Classic** (normales Themed, ein Club) — größtenteils fertig: Name,
   Best-of, Klasse (manuell), CR-Set-Zuweisung, Bonus-Regeln, Narrative
   funktionieren.
2. **Teams** (wie Classic, plus Team-Erstellung, nur für den Teamed-Club) —
   Team-Erstellung funktioniert. **Nachträgliches Bearbeiten bestehender
   Teams ist noch nicht getestet worden** — offener Punkt.
3. **Multiclass** (zwei parallele Championships/Clubs, gemeinsame Wertung) —
   **seit v1.7 fertig**, s. "Weitere Features seit v1.7".

## Offene Punkte

1. **Δ 7 Tage für Track-Ansichten** existiert nicht — `elo_history` hat
   keine Track-Dimension.
2. **`/stats/pageview` wirft CORS-Fehler**, Seitenaufruf-Zähler zeigt "—".
   Vermutung: `ALLOWED_ORIGIN`-Env-Var auf Railway stimmt nicht exakt mit
   Produktions-Domain überein. Noch nicht verifiziert.
3. **Draft-basiertes Team-Format** für Team-Events — großes, in Session 8
   durchgesprochenes Vorhaben. Owner-Plan: erst ein analoger Testlauf mit
   den Captains, bevor irgendetwas gebaut wird. Noch nicht begonnen.
4. **Teams nachträglich bearbeiten** (Championship Setup, Teams-Modus) —
   Erstellung funktioniert, Bearbeiten noch nicht getestet.
5. ~~Multiclass-Modus~~ — erledigt in v1.7 (s. "Weitere Features seit v1.7").
6. **Δ7-Snapshot an CET/Club-Wochenrhythmus ausrichten** statt UTC-
   Kalendertag — Design-Entscheidung, noch nicht umgesetzt.
7. **Ressourceneffizienz beim 10-Minuten-Cron** — Owner will das
   irgendwann besprechen, noch keine Details.
8. **Hall of Fame** — eigener, gleichrangiger Top-Level-Nav-Punkt für
   statische/All-Time-Rekorde (Idee seit Session 10, bewusst
   zurückgestellt). Soll laut Owner auch club-spezifische Rekorde zeigen
   können, nicht nur ELO — passt deshalb vermutlich nicht als reiner
   Sub-Tab unter "ELO Rankings". Noch nicht begonnen, eigene
   Planungsrunde nötig.
9. **Discord-Webhooks für die restlichen Clubs eintragen** (Session 10) —
   Infrastruktur steht (`club_discord_webhooks`, Admin-Panel-Verwaltung),
   aber nur ein Test-Club hat aktuell einen eigenen Kanal konfiguriert.
   Für jeden weiteren Club: Webhook im jeweiligen Discord-Kanal anlegen,
   URL im Admin-Panel unter "Interviews" eintragen.
10. **FAQ-Text für Stats + Interview-Funktion** ist geschrieben, wartet
    auf Owner-Freigabe zum Einbetten ins Handbook (s. Abschnitt
    "Stage-Interview-Funktion" oben für Details/Fundstelle).
11. **Kommentar-Lese-Ansicht auf der Website** — aktuell landen Interview-
    Kommentare nirgends sichtbar auf der Seite selbst, nur über Kopieren/
    Discord. Kein aktiver Auftrag dafür, aber als mögliche künftige
    Ergänzung im Hinterkopf behalten, falls gewünscht.
12. **Status-Kacheln** (Supabase OK / RaceNet OK / Event Active) und die
    "LIVE"-Kachel oben rechts sind weiterhin reine Platzhalter ohne
    Funktion — unverändert seit Session 9, noch keine Entscheidung vom
    Owner, was damit passieren soll. (Die Fußleiste zeigt inzwischen "X of Y clubs live" und "Last synced".)
13. **Teamed:** siehe Stand-Überblick oben (Auslosung) und Abschnitt "GRF Teamed" (offene Regelfragen).
14. **K-Faktor für Neulinge** prüfen (Glicko-Idee, nur nach Backtest) — s. "Entscheidungen / Hintergrund".
15. **Discord-Alert bei Sync-Ausfall** (s. Stand-Überblick) — nicht umgesetzt.
16. **Handbook/Discord-Texte** für Teamed bei Bedarf angleichen (Placement-Stages, Loyalty-Anteil,
    Wunsch-Status).

## Multi-Club-Ausbau — Status: ABGESCHLOSSEN (Session 10)

Auslöser war ursprünglich ein anderer Club-Admin ("GRF Daily"), der um
Club-Statistiken gebeten hatte — daraus wurde ein großer, mehrteiliger
Umbau der gesamten Seite. Wichtige Klärung, die die ganze Architektur
prägt: **"GRF" (Global Rally Fans) ist die Community/der Discord-Server,
der alle ~11 Clubs (inkl. "GRF Themed" und "GRF Teamed") hostet — nicht
ein Club, der andere optional mit einbindet.** Alle Clubs sind technisch
gleichberechtigt.

Was gebaut wurde (in dieser Reihenfolge):

1. **PWA-Grundgerüst** — installierbar (Homescreen-Icon), kein Browser-
   Chrome. Bewusst kein Offline-Caching der Daten (Live-Ergebnisse/ELO
   sind per Definition aktuell).
2. **Hash-basiertes URL-Routing** — jede Seite/jeder Sub-Tab hat einen
   eigenen, teilbaren Link (`#clubs/<id>/<tab>`), domain-unabhängig.
3. **Club-Namen-API** — `/elo/clubs` liefert live Namen von RaceNet,
   Encoding-Sorgen unbegründet (kein Mapping-Tabelle nötig geworden).
4. **Navigations-Umbau** — "GRF Themed"/"GRF Teamed" haben keinen
   bevorzugten Platz mehr in der Top-Nav, neuer gleichrangiger
   "Clubs"-Einstiegspunkt für alle Clubs.
5. **Home-Redesign** — mobile-first, Club Directory statt alter,
   funktionsloser Kacheln, Most Improved auf 10 erweitert.
6. **Generisches Club-Template** — ein Renderer für alle ~9 schlanken
   Clubs (Live Results, Stats, Standings, optional Rules), Themed/Teamed
   behalten ihren eigenen, unangetasteten Code.
7. **Club-Stats** — s. eigener Abschnitt oben, deutlich über die
   ursprüngliche Anfrage hinausgewachsen (3-fach-Umschalter,
   Championship-Ebene, Custom-Scoring-Sonderfall).
8. **Custom-Punktesysteme pro Club** — s. eigener Abschnitt oben.
9. **Stage-Interview-Funktion** — s. eigener Abschnitt oben, größtes
   Einzelfeature dieser Session.

**Bewusst zurückgestellt, nicht Teil dieses Umbaus:** Hall of Fame (s.
Offene Punkte).

## Hosting-Historie (für Kontext, kein offener Punkt)

Backend lief zunächst auf Railway Trial → Trial lief nach 30 Tagen aus,
Service wurde automatisch gestoppt → auf Hobby-Plan ($5/Monat) umgestellt.
Ein Umbau auf eine andere Plattform (z.B. Google Cloud Run, wegen $0-Kosten
bei diesem Traffic-Volumen) ist nicht ausgeschlossen, aber nicht akut
geplant — siehe Einschränkung zu `/elo/update` oben, falls das jemals
angegangen wird.


## Stand 12/2026 — Teamed-Multiclass, Privateers, Flags, Gesamtzeit (v1.9)

**Reihenfolge beim Deploy:** SQL (`ineligible_drivers.sql`, `driver_flags.sql`, `total_time.sql`, alle idempotent, je in
leerem SQL-Tab) → Railway (`grf_sync.py`, `admin_api.py`, `scoring_modes.py`, `time_mode.py` NEU, `team_signup.py`,
`team_draw.py`) → Vercel (`index.html`). Der erste Sync danach rechnet fertige Teamed-Events einmalig neu.
**Nichts davon wurde gegen echte DB/RaceNet/Browser getestet** (nur Mock-Tests, `py_compile`, `node --check`); der Owner hat es am 16.12. deployt, ein Lauf mit echten Daten steht noch aus.

### Teamed Multiclass + Privateers
- Teamed nutzt dieselbe Multiclass-Mechanik wie Themed (`multiclass_partners`, `double_starter_rule`). Der
  Partner-Club 41112 steht in `HIDDEN_CLUB_IDS`.
- **Privateers:** Wer in keinem Team ist, kann jedes Event fahren. Gespeichert als `event_results`-Zeilen mit
  `ineligible = true` plus `hyp_position`/`hyp_points`; eigene Rangliste mit derselben Punktetabelle (P1 der Teams
  und ein eigenes P1 der Privateers). Nehmen Teams nie Plätze weg. Best-of gilt auch für sie, Loyalty (+50) ist
  persönlich. SQL: `ineligible_drivers.sql`.
- **CR:** Teamed-Multiclass läuft mit manuellem Override (205, Golf ≈ 1,14 — Empfehlung, nicht widersprochen).
- **Entscheidung:** Der Hybrid "Zeit÷CR → Platz → Punktetabelle" wird NICHT gebaut. Punkte × CR bleibt Standard für
  Club, Themed und Teamed (Vielfalt/Anreiz für schwächere Autos wichtiger; gute Fahrer würden sonst immer das
  Auto mit niedrigstem CR nehmen).

### Flags ("gelbe Karte", Teamed)
- `driver_flags` (je Championship+Fahrer: Events, verpasst, gratis, Flags, `cleared_by`) und `team_signup_holds`
  (`admitted`) — beide GEHEIM (nur service_role). SQL `driver_flags.sql`.
- Berechnung `grf_sync.update_driver_flags()` nach dem **letzten Event** einer Saison (alle Events Status 2): Gratis-
  Events = `Events − best_of` (ohne best_of: 1); Flags = `max(0, verpasst − gratis)`. Erledigt (`cleared_by`), wenn ein
  Fahrer in einer späteren Championship **alle** Events fährt. Privateers bekommen keine Flags.
- Ab **2 aktiven Flags** geht die Anmeldung durch, ist aber "on hold" (nicht in der Auslosung) bis zur Freigabe im Admin
  (`/admin/team-signup/admit`, Admin → Team Sign-up). Spieler sehen Hinweis bei 1 Flag, Wartehinweis bei 2+.

### Gesamtzeit-Wertung (`scoring_mode = total_time`, intern für Paris-Dakar gebaut, öffentlich nur allgemein benannt)
- **Modus** in `scoring_modes.py` (`time_based: True`, Punktefelder nur Platzhalter) und gespiegelt in `index.html`
  (`SCORING_MODES.total_time`, `timeBased`). Rechenlogik in **`time_mode.py`** (reine Funktionen, `test_time.py`),
  Orchestrierung `grf_sync.sync_time_mode()` (läuft in `main()` nach Multiclass + Flags, in try/except).
- **Regeln (Owner, final 16.12.):** niedrigste Gesamtzeit gewinnt, keine Eventpunkte, aber event-weise Wertung.
  SS: `(time − timePenalty) ÷ CR + timePenalty` (Spielstrafe NICHT durch CR). Liaison (L): Fahrzeit zählt nicht,
  Wertung = `min(Stage-Max der L, timePenalty + max(0, time − timePenalty − Limit))`, Limit = Referenzzeit +20 %
  (Spielstrafen zählen nicht zum Limit). Fehlender/unbeendeter Eintrag (SS und L) = Maximalzeit der Stage ohne CR
  (`stage_max_ms`: ≤7 km 8 min, ≤15 km 16, ≤25 km 25, sonst 35). Auto: erstes frei, jedes weitere neue +10 min,
  Rückkehr zu schon genutztem Auto frei. Doppelstarter: `worst` (Standard-Doppelstarter-Regel). Gleiche Zeit =
  gleicher Platz. Ausgelassenes Event = Summe aller Maximalzeiten (inkl. L) des Events (`events.missed_ms`).
  **Standings erst offiziell, wenn ein Event geschlossen ist** (offene Events zeigen nur das Event-Ergebnis);
  Nachmelder werden rückwirkend mit Maximalzeiten aufgefüllt. "Finisher" = letzte Stage gefahren.
- **RaceNet-Feld `timePenalty`** (`"00:00:06"`, ganze Sekunden) steckt in `time` bereits drin (Owner bestätigt).
  DNF-Eintrag: `leaderboardId`/`wrcPlayerId` null, `time` = `timePenalty` = Maximalzeit. Der Sync liest es nur bei
  vorhandener Spalte (`_has_penalty_col`) und speichert `stage_results.time_penalty_ms`.
- **SQL `total_time.sql`:** `stage_results.time_penalty_ms`; `stages.is_liaison`, `stages.liaison_limit_ms`;
  `event_results.cars` (jsonb); `events.missed_ms`; `championship_standings.total_time_ms|car_penalty_ms|events_counted|finisher`.
- **Schreibweise:** `event_results` bekommt `total_time_ms` (gewertete Zeit), `time` (Anzeige), `total_points = 0`.
  `sync_championship_standings` und `_mc_rebuild_standings` springen bei Zeit-Championships zurück; Standings
  schreibt nur `sync_time_mode`. Frisch beendete (≤3 Tage) und offene Events werden pro Lauf neu gerechnet, ältere nur
  einmal (Egress-Schutz). Pro-Stage-Zeit wird nicht gespeichert.
- **Admin** (Championship Setup, nur bei gespeichertem Modus "Total time"): STRECKEN LADEN (Liaison-Haken + Limit je
  Strecke, mit Dakar-Vorbelegung aus `DAKAR_L_DEFAULTS` per Streckenname), LIAISONS SPEICHERN (`POST /time/liaisons`,
  gilt für alle Stages mit diesem `route_name`; neue Events erneut speichern), GESAMTZEIT NEU BERECHNEN
  (`POST /time/recompute`), DIAGNOSE STRAFZEIT (`GET /time/diag`). `/scoring/recompute|preview` sind für diesen Modus
  gesperrt (würden Punkte schreiben).
- **Frontend:** `isTimeChamp`, `fmtHMS`, `timeStandingsHtml` (Themed, Club-Detail, Archiv); `scoringApplies` ist für
  Zeit-Championships `false`; Themed-Ergebnisse zeigen Zeit statt Punkte; Regeltext-Zweig für `timeBased`.
- **Dakar-Dokumente (Projekt):** `claude/paris_dakar_briefing.md` ist maßgeblich (Regeln, Itinerary, Zeitlimits, Wetter);
  `claude/paris_dakar_concept.md` ist VERALTET (nur noch als Historie, trägt einen Warnhinweis).

### Paris–Dakar: Stand 21.12.2026
- **Zeitplan:** 9 Wochen, Start Di 5.1.2027 12:00 CET; Leg 1 eine Woche, Legs 2–5 je zwei Wochen (Entscheidung Owner,
  weil eine Woche zu kurz und die Folgen verpasster Legs zu groß sind). Fenster: L1 5.–12.1., L2 12.–26.1., L3 26.1.–9.2.,
  L4 9.–23.2., L5 23.2.–9.3. (Di 12:00 CET). Beitritt jederzeit, verpasste Legs = Maximalzeiten.
- **Einstieg für Spieler:** keine Anmeldung. Discord-Beitritt (das volle Rulebook ist nur dort sichtbar) und dauerhafte
  Mitgliedschaft, RaceNet-Freundschaft mit ZephyR1490, RaceNet-Club der Klasse: Group B RWD = 23799, H2 FWD = 23834.
  Discord-Name = RaceNet-Name (so wird verknüpft, das erste Auto automatisch erkannt). Ergebnisse: Website, Tab Themed.
- **Regeln seit 16.12.:** keine Reifenregel mehr (die Anzahl Sätze gibt das Spiel vor); Fair Play: mindestens ein Reifen
  auf der Strecke, schweres Cutting kann vom Veranstalter bestraft werden, keine bekannten Exploits, Damage Hardcore,
  Absturz/Disconnect = Pech (keine Wiederholung). **Assists:** ABS erlaubt (Rücksicht auf Controller), TC und Automatik
  verboten. Der Owner will die Verbote durchsetzen: Mediterraneo (Leg 1) nur Verwarnung, ab Leg 2 gilt die Strafe für alle
  automatisch. Die Strafe ist noch NICHT definiert und im Rulebook steht nur "not allowed".
- **Assist-Erkennung (gebaut 21.12.2026, nicht deployed, nie gegen die echte DB gelaufen):** RaceNet-Feld `assists` = Liste
  von Codes, gemessen in den Clubs 20, 12 und 118: **1 = Automatik, 2 = Traktionskontrolle, 4 = ABS** (Zweierpotenzen, mehrere
  gleichzeitig möglich, z. B. `[1,2,4]`). Die Hilfen gehören zum gespeicherten besten Lauf der Stage. Auch Ausfall-Einträge
  (Zeit = Maximalzeit) und Einträge mit `leaderboardId: null` (echte Zeit, aber ohne Leaderboard-ID) kommen vor.
  - `assists.sql`: Spalte `stage_results.assist_mask` (smallint, Bitmaske). Zuerst ausführen.
  - `grf_sync.py`: schreibt `assist_mask` (nur wenn die Spalte existiert, `_has_assist_col`), auch beim Multiclass-Merge;
    `ASSIST_PENALTY_FROM_ROUND = 2`: in Runde 1 nur Warnung, ab Runde 2 Strafe.
  - `time_mode.py`: `assist_penalty_ms` = 10 % der Fahrzeit (Zeit − Spielstrafe) pro SS mit Automatik oder TC, einmal pro Stage,
    nicht durch das CR geteilt. ABS kostet nichts. Keine Strafe auf Liaisons und auf Maximalzeit-Einträgen. Der Lauf
    bekommt `assist_ms`/`assist_stages` (nur im Log, nicht in der DB).
  - `admin_api.py`: `GET /time/assists?championship_id=` (nur Admin), Liste der Stages mit Automatik/TC.
  - `index.html`: Button "ASSIST-VERSTÖSSE" im Gesamtzeit-Panel der Championship (Admin), Tabelle je Fahrer; "Warnung" in
    Runde 1, "+N s" ab Runde 2. Nach dem Deploy "GESAMTZEIT NEU BERECHNEN" drücken, damit alte Stages die Maske bekommen
    (der Sync schreibt sie erst bei der nächsten Aktualisierung der Stage).
- **Strafenwerkzeug (gebaut 21.12.2026, nicht deployed, nie gegen die echte DB gelaufen):**
  - `time_penalties.sql`: Tabelle `time_penalties` (id, championship_id, event_id, stage_id optional, driver_name, seconds,
    is_max, reason ≤ 120 Zeichen, created_at; IDs als TEXT ohne FK; RLS an, `anon` darf nur lesen, `service_role` alles) und
    Spalte `event_results.penalty_ms` (Summe aller Strafen, nur Anzeige). Der Grund ist ÖFFENTLICH sichtbar.
  - Rechnung (`time_mode.compute_event_runs(penalties=…)`): Sekunden ohne CR-Teilung auf die Event-Zeit (auf ein Event oder eine
    Stage bezogen); "Maximalzeit" setzt die Zeit EINER Stage auf deren Maximalzeit (nie besser als der gewertete Lauf),
    Finisher-Status und Autos bleiben. Die Strafe gilt für alle Läufe des Fahrers im Event (Doppelstarter). Ohne Lauf im
    Event passiert nichts. `grf_sync._load_manual_penalties` liest die Tabelle (fehlt sie, gibt es keine Strafen, der Sync
    läuft weiter), `event_results.penalty_ms` = manuell + Automatik/TC.
  - Admin (`admin_api.py`): `GET /time/penalties`, `POST /time/penalties/add` (prüft Championship-Modus, Event/Stage-Zugehörigkeit,
    Fahrer hat ein Ergebnis, Sekunden 1–3600, Grund Pflicht; rechnet danach die ganze Championship neu),
    `POST /time/penalties/delete`. Bearbeiten = löschen und neu eintragen. Button "STRAFEN" im Gesamtzeit-Panel
    (Event, Stage optional, Fahrer-Autocomplete, Sekunden oder Maximalzeit, Grund).
  - Öffentlich: Spalte PENALTY (statt der leeren BASE-Spalte) in den Themed-Zeitergebnissen, Tooltip mit Grund und
    Automatik/TC-Anteil; mobil im Tap-Detail. Rulebook-Skala (Vorschlag, unbestätigt): leicht +10 s, deutlich +30 s,
    grob +60 s, Wiederholung/Absicht = Maximalzeit der Stage. Cutting bleibt manuell (Meldung im Discord, Beleg per Replay).
- **Wetter:** pro Stage festgelegt (alle fünf Legs, im Itinerary), Schnee/Regen in Leg 1 und 2 vor Gravia/Parnassós, dann
  trocken; Leg 3 trocken; Leg 4 Sturm und Regen; Leg 5 wechselhaft. Technisch ohne Bedeutung im Code. Historisch teils nicht
  plausibel (Niger/Westafrika im Januar–März Trockenzeit), bewusst als Dramaturgie belassen.
- **Einrichtung (Owner, vor dem 5.1.):** Championship im Club 23799 mit Partner 23834 und Modus "Total time" anlegen;
  RaceNet-Events pro Leg mit den Terminen und dem Wetter pro Stage; im Admin STRECKEN LADEN, Liaison-Limits prüfen
  (`DAKAR_L_DEFAULTS` in `index.html` stimmt am 21.12. mit der finalen Tabelle überein), CR-Set zuweisen, neu berechnen;
  mit dem Dummy-Account Probezeiten fahren und `GET /time/diag` prüfen. El Mosquito: Limit 8:06 liegt über der Maximalzeit
  (8:00), das ist gewollt (Rulebook erklärt es).
- **Dokumente (alle final, vom Owner überarbeitet):** Rulebook (ODT, mit Abschnitt "Read this first"), Itinerary (ODT,
  Wettertabellen je Leg, Sektortabelle mit Reference rechts, "Finish" statt "Zieleinfahrt"), Karte (Titel "Paris – Dakar
  1984"), Reddit-Text (neun Wochen, Legs 2–5 je zwei Wochen). Die Docs-Artefakte im Claude-Konto sind älter als die ODTs.
  Teaser: Nachtbild (kalte Variante) möglich, Owner entscheidet.

### Versionierung
- v1.9 ("Privateers & total time", 16.12.2026): am 21.12. ein Punkt ergänzt (Strafen/Fahrhilfen in Gesamtzeit-Championships), Version
  und Datum blieben 1.9 / 16.12. Changelog-Eintrag öffentlich allgemein formuliert (kein Dakar-Bezug),
  knapp, nicht jedes Detail. Handbook ergänzt: allgemeine FAQ "Some championships have no points…", Teamed-FAQ
  "What is a yellow card?"; Privateers-FAQ stand schon.

- Ruleset-Tab (Themed): solange die aktuelle Championship am 5.1.2027 startet (Paris–Dakar), zeigt er ihr Rulebook (`themed-rules-dakar`) statt des Standardtexts (`themedRulesSwitch`). PDF: `GRF_Paris_Dakar_Rulebook.pdf` im Repo-Root. Änderungen am Rulebook an beiden Stellen nachziehen.
- Stage Interview: bei Liaison-Stages Hinweis mit Zeitlimit (bewusst OHNE Maximalzeit, Owner: verwirrt).

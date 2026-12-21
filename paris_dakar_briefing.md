# GRF Themed "Paris – Dakar 1984": Briefing (Stand 2026-12-22)

Owner: zephyr (RaceNet-Name ZephyR1490, GRF, EA SPORTS WRC, Club GRF Themed 23799 = Group B RWD, Partner 23834 = H2 FWD).
Mit dem Owner wird **Deutsch** gesprochen, alle öffentlichen/Spielertexte sind **Englisch**.
**Standing constraint: NICHTS NEUES am Code bauen (grf_sync.py, admin_api.py, index.html, SQL, scoring_modes.py, time_mode.py) ohne ausdrückliches OK des Owners.** Gebaut und deployt (16.12.): Gesamtzeit-Wertung. Am 21.12. mit OK des Owners gebaut und ausgeliefert (der Owner deployt selbst, nie gegen die echte DB getestet): Assist-Erkennung samt Strafe, Admin-Liste der Verstöße und Strafenwerkzeug (§7).

## 1. Idee
- Themen-Championship nach der Dakar 1984, Start **Di 5. Jänner 2027, 12:00 CET**, **9 Wochen**: Leg 1 eine Woche, Legs 2–5 je zwei Wochen (Owner-Entscheidung 21.12.: eine Woche ist zu kurz, die Folgen verpasster Legs sind zu groß, Motivationsverlust nach einem verpassten Leg wäre größer; alle Legs ab 2 gleich zu behandeln ist einfacher als nur die langen).
- Fenster (jeweils Di 12:00 CET): Leg 1 5.–12.1., Leg 2 12.–26.1., Leg 3 26.1.–9.2., Leg 4 9.–23.2., Leg 5 23.2.–9.3. Beitritt jederzeit, verpasste Legs zählen mit Maximalzeit.
- Motto: **Survival statt Zeitenjagd.** Auto schonen, knapper Service.
- Konzept: ca. 1/10 der echten Dakar (damals ca. 6000 SS-km, Gesamt ca. 12.000 km). Jede echte 1984-Etappe (20 Namen) ist bei uns eine "Etappe" (Name = A–B-Kette), Services heißen Bivouac/Roadside.
- Fakten 1984: 1.–20. Jänner, 20 Tage, kein Ruhetag, 427 Starter, Sieger Porsche 953 (911 SC/RS 4x4, Rothmans, Metge/Lemoyne). Länder: Frankreich, Algerien, Niger, Obervolta (Burkina Faso), Elfenbeinküste, Guinea, Sierra Leone, Senegal. Mauretanien nicht dabei.
- Wetter: pro Stage festgelegt (§9), Dramaturgie vor Historie.

## 2. Regeln (final, Stand 22.12.)
- **Niedrigste Gesamtzeit gewinnt.** Keine Eventpunkte. Kein Loyalty-Bonus (der ist ein Punktebonus); sein Gegenstück ist die Autowechsel-Strafe.
- **Gesamtzeit** = SS-Fahrzeit ÷ CR (Exponent 1) + Spielstrafen (NICHT durch CR geteilt) + Maximalzeiten (ohne CR) + Liaison-Wertung + Autowechsel + Strafen für Fahrhilfen + manuelle Strafen.
- Klassen: Group B RWD + H2 FWD in **einer gemeinsamen Wertung**, ausgeglichen über CR.
- **Doppelstarter** (Leg in beiden Clubs/Klassen gefahren): es zählt der **schlechtere Lauf** (`worst`), der andere wird ungültig. Gezählt werden für die +10 min nur die Autos der GEWERTETEN Läufe: Event 1 Opel, Event 2 Opel + VW mit VW schlechter → VW-Zeit zählt UND +10 min (Owner bestätigt 22.12., bleibt so). Die Loyalty-Car-Logik von Multiclass gilt hier nicht.
- **CR** (Threshold 5, alle Einträge, Exp 1, 51 Stages, 24.803 Einträge): Lancia 037 Evo 2 1.0000, BMW M1 Procar 1.0101, Porsche 911 SC RS 1.0462, VW Golf GTI 1.0476, Opel Manta 400 1.0501, Peugeot 205 GTI 1.0527, Peugeot 309 GTI 1.1019. Owner überlegt, evtl. manuell minimal anzupassen.
- Erstes Auto frei, jedes **neue** Auto +10 min, Rückkehr zu bereits genutztem Auto frei.
- **Liaisons (L):** müssen gefahren und beendet werden, Fahrzeit zählt nicht. Zeitlimit = Referenzzeit (Owner fährt gleichmäßig) **+20 %**, nicht gerundet, Spielstrafen zählen NICHT zum Limit.
  - Wertung einer L = `timePenalty` + Überschreitung, Überschreitung = `time` − `timePenalty` − Limit (mind. 0, sekundengenau).
  - **Deckel = Maximalzeit der Stage-Länge der L** (bis 7 km 8 min, bis 15 km 16 min). Nicht beendete oder fehlende L = Maximalzeit.
  - Wiederholen von SS oder L gibt es nicht. Grenzübergänge sind L-Stages.
- **DNF / ausgelassenes Leg:** Maximalzeit je nicht gefahrener Stage (**SS und L**, ohne CR): bis 7 km 8 min, bis 15 km 16, bis 25 km 25, darüber 35. Vergabe nach Event-Ende, rückwirkend für Späteinsteiger.
- **Missed-Leg-Kosten:** France 105 min, Algeria & Niger 193, Niger & Upper Volta 144, Ivory Coast/Guinea/Sierra Leone 197, West Africa 283.
- **Standings:** erst nach Ende jedes Legs (geschlossenes Event) offiziell.
- Service: **Bivouac** (lang, 30 oder 45 min) beendet einen Spieltag, nie am Leg-Ende. **Roadside** 15 oder 30 min. Überziehen erlaubt, Spiel addiert Strafzeit auf die nächste Stage. **Keine Reifenregel**: die Anzahl Reifensätze gibt das Spiel vor.
- **Fair Play:** mindestens ein Reifen muss immer auf der Strecke bleiben, schweres Cutting kann der Veranstalter bestrafen; keine bekannten Exploits; Damage Hardcore; Absturz/Disconnect ist Pech, die Stage wird nicht wiederholt.
- **Assists:** ABS erlaubt (Rücksicht auf Controller-Spieler), **TC und Automatik verboten** (im Rulebook steht nur "not allowed", die Strafe bleibt dort bewusst vage, Owner 22.12.). **Mediterraneo (Leg 1) nur Verwarnung**, ab Leg 2 gilt automatisch **+10 % der Stage-Fahrzeit** (Zeit − Spielstrafe) je SS mit TC oder Automatik, einmal pro Stage, nicht durch CR geteilt; keine Strafe auf Liaisons und auf Ausfall-/Maximalzeit-Einträgen. Die Strafe hängt am gespeicherten besten Lauf der Stage (RaceNet speichert nur die beste Zeit).
- **Manuelle Strafen** (z. B. Cutting): nur über das Admin-Werkzeug (§7). Rulebook bleibt vage, keine Skala.
- Ziel: letzte Stage fahren = **Dakar Finisher**. ELO wie immer.
- **Einstieg:** keine Anmeldung. Discord-Beitritt (das komplette Rulebook ist nur dort sichtbar) und dauerhafte Mitgliedschaft, RaceNet-Freundschaft mit ZephyR1490, Beitritt zum RaceNet-Club der Klasse (23799 Group B RWD, 23834 H2 FWD). Discord-Name = RaceNet-Name, so wird verknüpft und das erste Auto automatisch erkannt. Ergebnisse: Website, Tab Themed.

## 3. Itinerary (final, km = RaceNet-Werte, geprüft 16.12.)
Legende: L Liaison, SS Special Stage, RS Roadside, BV Bivouac, Min = Servicezeit. † = abgeleiteter Ort.
Summen: 553,8 SS-km, 79,9 L-km, 633,7 km gesamt, 12 Spieltage (Rundungsdifferenzen von 0,1 in den Leg-Summen sind normal).

| Leg | Location | Länder | SS km | L km | Gesamt km | Missed (min) |
|---|---|---|---|---|---|---|
| 1 | Mediterraneo | France | 46,5 | 16,1 | 62,7 | 105 |
| 2 | Greece | Algeria, Niger | 130,3 | 16,7 | 147,0 | 193 |
| 3 | Mexico | Niger, Upper Volta | 83,0 | 15,6 | 98,6 | 144 |
| 4 | Pacifico | Ivory Coast, Guinea, Sierra Leone | 120,4 | 11,7 | 132,1 | 197 |
| 5 | Kenya | Sierra Leone → Guinea → Senegal (Dakar) | 173,5 | 19,7 | 193,3 | 283 |

Name von Leg 5 in allen Texten: **West Africa to Dakar (Kenya)**.

**Leg 1 – France (Mediterraneo), 1 Tag:** L Poggiola 8,5 "Paris–Orléans†"; SS Moltifao 11,2 "Orléans†"; L Serra di Cuzzioli 7,7 "Orléans–Millau†"; RS 30; SS Monte Cinto 15,2 "Millau–Sète†"; SS Monte Alloradu 10,7 "Sète†"; SS Ravin de Finelio 9,5. Kein BV am Leg-Ende.

**Leg 2 – Algeria & Niger (Greece), 3 Tage**
- Tag 1 (Algeria): L Bauxites 5,6 "Alger–Chebaba†"; SS Harvati 14,1 + Mariolata 13,5 "Chebaba–In Salah"; SS Viniani 11,1 + Irini - Schinos 8,3 "In Salah–Tamanrasset"; BV Tamanrasset 45.
- Tag 2: SS Gravia 24,6 "Tamanrasset–In Azoua"; RS 15; L Parnassós 5,6 "In Azoua–Iferouane†" (Algeria→Niger); SS Drosopigi - Aghia Triada 8,8 + Lilea 10,4 "Iferouane–Chirfa"; BV Chirfa 30.
- Tag 3 (Niger): SS Pisia 14,2 + Delphi 11,1 "Chirfa–Dirkou"; RS 15; SS Harvati 14,1 "Dirkou–Agadez"; L Bauxites 5,6 "Agadez–Tahoua†".

**Leg 3 – Niger & Upper Volta (Mexico), 2 Tage**
- Tag 1: SS Las Minas 11,5, Guanajuatito 10,6; RS 15; SS El Brinco 10,5 "Tahoua–Talchot"; L El Mosquito 6,8 "Talchot–Grenze†" (Niger→Upper Volta); RS 30; SS Ibarrilla 12,9, Alfaro 8,0, San Diego 5,8 "Grenze–Ouagadougou†"; BV Ouagadougou 45.
- Tag 2: SS Ortega 13,1, Guanajuatito 10,6 "Ouagadougou–Kampti"; L Mesa Cuata 8,8 "Kampti–Bouna†" (Upper Volta→Ivory Coast).

**Leg 4 – Ivory Coast, Guinea & Sierra Leone (Pacifico), 3 Tage**
- Tag 1: L Abai 5,4 "Bouna–Agnibilékrou†"; SS Talanghilirair 32,4 "Agnibilékrou–Yamoussoukro"; RS 15; SS Kebun Raya Solok 8,7 + Loeboekmalaka 7,7 "Yamoussoukro–Séguéla"; BV Séguéla 45.
- Tag 2: SS Sangir Balai Janggo 15,5 + Bidaralam 7,7 "Séguéla–Touba"; SS Sungai Kunit 14,6 "Touba–Kissidougou"; RS 15; L Moearaikoer 6,3 (Ivory Coast→Guinea); SS Loeboekmalaka 7,7; BV Kissidougou 45.
- Tag 3: SS South Solok 16,9 "Kissidougou–Freetown"; RS 15 (Guinea→Sierra Leone); SS Gunung Tujuh 9,1.
- In der Datenbank heißt die Stage nur "Loeboekmalaka" (7,7 km), sie kommt in Pacifico zweimal vor.

**Leg 5 – West Africa to Dakar (Kenya), 3 Tage**
- Tag 1: L Moi North 5,5 "Freetown–Labé†" (Sierra Leone→Guinea); RS 15; SS Sugunoi 9,7, Kanyawa 10,7 "Labé–Kédougou"; L Kingono 4,4 (Guinea→Senegal); RS 30; SS Nakuru 10,0; SS Soysambu 20,7 + Wileli 4,9 "Kédougou–Tambacounda"; BV Tambacounda 45.
- Tag 2: SS Kanyawa - Nakura 10,7, Malewa 9,7, Tarambete 9,6 "Tambacounda–Koumpentoum"; L Moi North 5,5 "Koumpentoum–Saly Portudal†"; RS 30; SS Mbaruk 20,2, Marula 5,5, Sugunoi 9,7 "Saly Portudal–Thiès"; BV Thiès 45.
- Tag 3: SS Soysambu 20,7, Kanyawa 10,7 "Thiès–M'Boro"; RS 15; SS Nakuru 10,0, Kanyawa - Nakura 10,7 "M'Boro–Dakar"; L Kingono 4,4 (Finish).

## 4. L-Stage-Zeitlimits
Referenz = gefahrene Testzeit (gleichmäßig), Limit = Referenz +20 %, die **vier Sektorspalten sind Sektorlimits** (jede Sektorzeit +20 %), ihre Summe ergibt das Limit (±1 ms Rundung). Maximalzeit = Stage-Max nach Länge.
| L | km | Referenz | Limit (+20 %) | Maximalzeit | Sektorlimits |
|---|---|---|---|---|---|
| Poggiola | 8,5 | 6:34.068 | 7:52.882 | 16:00 | 2:11.671 / 1:57.775 / 1:46.423 / 1:57.012 |
| Serra di Cuzzioli | 7,7 | 5:13.577 | 6:16.292 | 16:00 | 1:51.050 / 1:33.632 / 1:28.362 / 1:23.248 |
| Bauxites (2x) | 5,6 | 6:37.658 | 7:57.190 | 8:00 | 1:50.651 / 1:56.626 / 2:21.990 / 1:47.923 |
| Parnassós | 5,6 | 6:20.212 | 7:36.254 | 8:00 | 1:45.318 / 2:20.989 / 1:49.631 / 1:40.316 |
| El Mosquito | 6,8 | 6:45.002 | 8:06.002 | 8:00 | 2:13.145 / 2:17.965 / 2:00.360 / 1:34.532 |
| Mesa Cuata | 8,8 | 9:05.870 | 10:55.044 | 16:00 | 3:15.376 / 2:28.110 / 2:48.449 / 2:23.110 |
| Abai | 5,4 | 4:42.138 | 5:38.566 | 8:00 | 1:22.306 / 1:27.222 / 1:25.957 / 1:23.081 |
| Moearaikoer | 6,3 | 5:51.227 | 7:01.472 | 8:00 | 1:35.891 / 1:39.734 / 1:33.906 / 2:11.941 |
| Moi North (2x) | 5,5 | 4:52.148 | 5:50.578 | 8:00 | 1:20.218 / 1:27.920 / 1:36.473 / 1:25.967 |
| Kingono (2x) | 4,4 | 4:29.414 | 5:23.297 | 8:00 | 1:21.385 / 1:23.276 / 1:21.014 / 1:17.621 |

Keine Rundung. Der Deckel gilt für die gewertete Zeit der L (Strafe + Überschreitung), nicht für die Fahrzeit. El Mosquito: Limit (8:06) liegt über der Maximalzeit (8:00); das ist technisch kein Widerspruch, das Rulebook erklärt es unter der Liaison-Tabelle. In `index.html` (`DAKAR_L_DEFAULTS`) stehen dieselben Limits in Millisekunden (am 21.12. verglichen).

## 5. Ergebnisse / Artefakte (alles final, vom Owner überarbeitet)
- **Rulebook** (ODT vom Owner, 21.12.): mit Abschnitt "Read this first" (Einstieg, Begriffe, Termine), Fair Play, Assists (ABS erlaubt, TC/Automatik "not allowed", Strafe bewusst vage), Liaison-Erklärung, Doppelstarter, Autowechsel. Kein Wetter, keine Reifenregel, keine Strafskala. Das Docs-Artefakt https://claude.ai/artifact/P7vF7zdo1MtXvSMs11oTRn ist älter als die ODT.
- **Itinerary** (ODT vom Owner, 21.12./22.12., Datei `GRF_Paris_Dakar_Itinerary_final.odt`): je Leg eine Wettertabelle (Stage, Tageszeit, Wetter, Nummerierung L und SS ohne RS/BV), Sektortabelle mit Reference rechts, "Finish" statt "Zieleinfahrt", Leg-5-Name "West Africa to Dakar (Kenya)", Spalte "Type" in den Leg-Tabellen auf 1,45 cm verbreitert (22.12., bricht nicht mehr um). Das Docs-Artefakt https://claude.ai/artifact/6KL25zgHkP5SFsbMFwovpo hat die Wettertabellen, aber noch nicht die Überarbeitung.
- **Karte** `GRF_Paris_Dakar_Map.png`: Titel `GRF Themed "Paris – Dakar 1984"`, SS = dicke Linie, L = hohle Linie, Bivouacs ▲, Legende mit 5 Legs; Skript `m4.py` (geopandas <1.0). Per Code gezeichnet, nicht KI-generiert.
- **Reddit-Post** (21.12. korrigiert): "nine weeks", Legs 2–5 je zwei Wochen, "West Africa to Dakar (Kenya)", "feel real"; Niger & Upper Volta 99 (83). Als einziges Bild die Karte.
- **Teaser-Bilder: gestrichen (22.12.).** Der Owner fand bei näherem Hinsehen eindeutige KI-Artefakte. Falls je ein Titelbild gewünscht ist, nur ein unbearbeitetes Original verwenden.

## 6. Offen
- Deploy durch den Owner (Reihenfolge: SQL `assists.sql` und `time_penalties.sql`, dann Railway `time_mode.py`, `grf_sync.py`, `admin_api.py`, dann Vercel `index.html`); danach im Admin einmal GESAMTZEIT NEU BERECHNEN.
- Einrichtung durch den Owner vor dem 5.1.: Championship in Club 23799 mit Partner 23834, Modus "Total time", Events und Wetter in RaceNet, Strecken laden, Liaison-Limits prüfen, CR-Set zuweisen, Probefahrten mit dem Dummy-Account (ein Lauf mit TC, einer mit ABS: ASSIST-VERSTÖSSE darf nur den TC-Lauf zeigen) und `GET /time/diag`. Danach prüfen, dass die Dakar-Championship vor der Ankündigung nicht schon öffentlich sichtbar ist.
- CR eventuell manuell leicht anpassen.
- Rulebook: "about 17 minutes" (CR 1.05 über ca. 6 h SS) ist mit 6 h gerechnet; bei abweichender SS-Zeit anpassen. Kleinigkeiten im Rulebook: Tippfehler "necessery", Satz "Signing up is not necessary" ist doppelt gemoppelt.
- Leg 5 Stage 3: Tageszeit "Morning" ist eine Annahme von mir (in der Liste des Owners fehlte sie).
- Historische Plausibilität: Regen/Schnee in Niger, Westafrika im Januar–März ist nicht realistisch (Trockenzeit), bewusst als Dramaturgie belassen.

## 7. Technik
- **Gebaut und deployt (16.12.):** Modus "Gesamtzeit" (`time_mode.py`, `sync_time_mode` in `grf_sync.py`, Admin-Endpunkte `/time/*`, Frontend `timeStandingsHtml`). Einzelheiten und Rechenregeln: CLAUDE.md, Abschnitt "Stand 12/2026". Nicht gegen echte Daten getestet.
- **Gebaut am 21.12. (noch nicht deployt, getestet nur mit Mock-/Beispieldaten):**
  - *Assist-Erkennung:* RaceNet-Feld `assists` = Liste von Codes, gemessen in den Clubs 20, 12 und 118: **1 = Automatik, 2 = Traktionskontrolle, 4 = ABS** (Zweierpotenzen, mehrere gleichzeitig, z. B. `[1,2,4]`). Gespeichert als Bitmaske `stage_results.assist_mask` (`assists.sql`). Auch Ausfall-Einträge und Einträge mit `leaderboardId: null` (echte Zeit, aber ohne Leaderboard-ID) können Hilfen tragen; DNF wird bei uns an der exakten Maximalzeit erkannt, nicht an diesem Feld.
  - *Strafe:* `time_mode.assist_penalty_ms` = 10 % der Fahrzeit (Zeit − Spielstrafe), nur Automatik/TC, einmal pro Stage, nicht durch CR geteilt, nicht auf Liaisons und Maximalzeit-Einträgen. `grf_sync.ASSIST_PENALTY_FROM_ROUND = 2`: Runde 1 nur Warnung, ab Runde 2 Strafe.
  - *Admin-Liste:* `GET /time/assists?championship_id=`, Button "ASSIST-VERSTÖSSE" im Gesamtzeit-Panel (Championship Setup, nur sichtbar bei gespeichertem Modus "Total time"): Tabelle je Fahrer mit Leg, Strecke, Hilfe und "Warnung" bzw. "+N s". Nur für Admins.
  - *Strafenwerkzeug:* Tabelle `time_penalties` (`time_penalties.sql`: IDs als TEXT ohne FK, RLS an, `anon` nur lesen, `service_role` alles, Grund ≤ 120 Zeichen, öffentlich sichtbar) und `event_results.penalty_ms` (Summe aller Strafen, nur Anzeige). Sekunden werden ohne CR-Teilung addiert (auf ein Event oder eine Stage bezogen); "Maximalzeit" setzt EINE Stage auf deren Maximalzeit (Finisher-Status und Autos bleiben). Gilt für alle Läufe des Fahrers im Event. Admin: `GET /time/penalties`, `POST /time/penalties/add`, `POST /time/penalties/delete` (Bearbeiten = Löschen + neu), Button "STRAFEN" (Event, Stage optional, Fahrer-Autocomplete, Sekunden oder Maximalzeit, Grund); jede Änderung rechnet die Championship neu. Öffentlich: Spalte PENALTY in den Themed-Zeitergebnissen mit Tooltip (Grund, Automatik/TC-Anteil), mobil im Tap-Detail.
  - *Changelog:* ein Punkt in v1.9 ergänzt (Zeitstrafen der Veranstalter, Fahrhilfen automatisch bestrafbar), allgemein, ohne Dakar; Version und Datum (16.12.) blieben.
- RaceNet-Eintrag: `time` (enthält die Strafe), `timePenalty` (`HH:MM:SS`), `timeAccumulated`, `vehicle`, `rank`, `displayName`, `platform`, `assists` (Codes s. o.). Ausfall: `leaderboardId` und `wrcPlayerId` null, `time` = `timePenalty` = Maximalzeit. Bei Rangliste mit Cursor liefert die Antwort `next`/`previous` (Seiten à 20).

## 8. Entscheidungen aus der Diskussion
- Punkte×CR bleibt der Standard für Club, Themed und Teamed. Der Hybrid "Platz nach Zeit÷CR, dann Punktetabelle" wird nicht gebaut. Der Modus "Gesamtzeit" gilt nur für diese Dakar-Meisterschaft.
- Der öffentliche Changelog nennt die Dakar nicht (allgemein formuliert, v1.9).
- Legs 2–5 je zwei Wochen (21.12.). Die Reifenregel ist gestrichen, weil das Spiel die Anzahl vorgibt.
- Assist-Strafe: +10 % der Stage-Zeit (nicht pauschal +60 s), Leg 1 nur Warnung (22.12.). Rulebook-Strafen bleiben vage, keine Skala; manuelle Strafen sind für den Notfall da, der Owner rechnet nicht damit, sie zu nutzen.
- Doppelstarter: schlechterer Lauf zählt, Autowechsel-Strafe nach den gewerteten Läufen (s. §2), bleibt bei `worst`.
- Teaser-Bilder gestrichen (KI-Artefakte).

## 9. Wetter pro Stage (Owner, 21.12.; Nummerierung = L und SS in Reihenfolge, ohne RS/BV)
- **Leg 1 (6):** 1 Nacht, bedeckt, Schnee auf der Straße; 2 Sonnenaufgang, ebenso; 3 Morgen, ebenso; 4 Nachmittag, nass, kein Schnee, etwas Sonne; 5 Nachmittag, sonnig, trocken; 6 Abendrot, wolkenlos, trocken.
- **Leg 2 (13):** 1 Tagesanbruch bewölkt nass; 2 Morgen bewölkt nass; 3 Nachmittag bewölkt trocken; 4 Abendrot teilweise bewölkt trocken; 5 Dämmerung bewölkt, Schnee auf der Straße; 6 Sonnenaufgang bewölkt, Schnee; 7 Morgen leichter Schneefall, Schnee; ab 8 trocken: 8 Nachmittag bewölkt, 9 Abendrot bewölkt, 10 Tagesanbruch teilweise bewölkt, 11 Sonnenaufgang teilweise bewölkt, 12 Nachmittag sonnig, 13 Dämmerung wolkenlos.
- **Leg 3 (10, alles trocken):** 1 Tagesanbruch bewölkt; 2 Sonnenaufgang teilweise bewölkt; 3 und 4 Nachmittag klar; 5 Abendrot klar; 6 Dämmerung klar; 7 Nacht klar; 8 Morgen bewölkt; 9 Nachmittag teilweise bewölkt; 10 Nachmittag klar.
- **Leg 4 (11):** 1 Sonnenaufgang Sturm; 2 Morgen starker Regen; 3 Nachmittag leichter Regen; 4 Abendrot leichter Regen; 5 Tagesanbruch bewölkt nass; 6 Sonnenaufgang bewölkt nass; 7 Nachmittag teilweise bewölkt nass; 8 Dämmerung bewölkt trocken; 9 Nacht teilweise bewölkt nass; 10 Morgen bewölkt trocken; 11 Abendrot teilweise bewölkt trocken.
- **Leg 5 (19):** 1 Tagesanbruch klar; 2 Sonnenaufgang klar; 3 (Morgen, von mir ergänzt) teilweise bewölkt; 4 Nachmittag bewölkt; 5 Abendrot starker Regen; 6 Dämmerung leichter Regen; 7 Nacht bewölkt nass; 8 Sonnenaufgang teilweise bewölkt nass; 9 Morgen bewölkt trocken; 10 Nachmittag teilweise bewölkt trocken; 11 Nachmittag klar; 12 Abendrot klar; 13 Dämmerung leichter Regen; 14 Nacht bewölkt nass; 15 Tagesanbruch teilweise bewölkt trocken; 16 Sonnenaufgang klar; 17 Morgen teilweise bewölkt; 18 Nachmittag starker Regen; 19 Abendrot teilweise bewölkt nass. (Außer wo "nass"/Regen steht, trocken.)

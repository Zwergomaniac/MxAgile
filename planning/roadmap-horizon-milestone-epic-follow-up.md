# Framework-Follow-up: Roadmap / Horizon / Milestone / Epic Semantics

## Auftrag und Aktivierungsgrenze

Autoritative Quelle: ausdruecklicher Maintainer-Auftrag vom 2026-11-28, Consumer-Reality-Test.
Dies ist ein erfasster **Framework-only Follow-up**, kein aktiviertes Work Package,
keine Wave, kein beschlossener Datenvertrag und keine Implementierungsfreigabe innerhalb
des aktuellen Canonical-Commit-Finalization-Checkpoints.

Reihenfolge:
1. Canonical Commit Finalization / Wave-Close Lifecycle Consistency abschliessen.
2. Diesen Follow-up als eigenen Framework-Checkpoint bearbeiten.

Waehrend einer grossen Finalization-Testsuite darf unabhaengige Roadmap-Analyse bereits
beginnen, sofern sie die Finalization-Kandidaten, deren Eingaben und Evidenz nicht aendert.
Design-/Implementierungsveraenderungen am gemeinsamen Lifecycle-, Schema-, Board- oder
Installationsvertrag bleiben bis zum Abschluss des Finalization-Strangs getrennt.
Keine Vermischung der Commits; keine Performance-Dateien uebernehmen; kein Push.

Consumer weder lesen noch veraendern. Keine automatische Consumer-Migration und keine neue
Consumer-Produktarbeit. Der Consumer-Ausgangszustand bleibt erhalten.

## Reality Case und Befundquelle

Die folgenden Consumer-Angaben stammen vom Nutzer und sind hier **nicht unabhaengig inspiziert**:

- Konkrete Execution-Waves setzen den aktuellen MVP um.
- Danach soll ein grosser stabiler `MVP CHECKPOINT` erreicht werden.
- Erst anschliessend kommt das risikoreiche Vorhaben
  `POST-MVP Architecture Refactoring / Domain Modularization` in Betracht.
- Dieses Vorhaben ist bewusst noch keine Wave und reserviert keine Wave-ID, insbesondere
  weder W29 noch irgendeinen numerischen ID-Bereich.
- Seine erste spaetere ausfuehrbare Aktivitaet soll Architecture Discovery sein.
- Anzahl und IDs der Refactoring-Waves, Zielmodule und Migrationseinheiten sind noch unbekannt.
- Erst die Discovery soll die notwendigen konkreten Refactoring-Waves ableiten.

Consumer hat den Consumer-Workaround in
`planning/architecture/post-mvp-domain-modularization.md` dokumentiert; der textuelle
POST-MVP-Ausblick in `execution-waves.md` verweist auf:

`MVP CHECKPOINT -> Architecture Refactoring -> Architecture Discovery -> spaetere Refactoring-Waves`.

Laut Reality-Befund bildet Process-State konkrete Waves und das Board zukuenftige Waves
als `not_started` ab, aber keine Initiative ohne Wave-ID und keine echte Roadmap-/Horizon-/
Milestone-Perspektive. Die vorhandene Board-Event-Klassifikation `milestone` ist kein
Produkt-Milestone. Diese Aussagen sind bei Aktivierung gegen Framework-Quellen zu pruefen,
nicht allein aufgrund des Consumer-Berichts als reproduziert zu behandeln.

## Ziel und unabhaengige Dimensionen

Kleine, robuste strategische Planung neben konkreter operativer Ausfuehrung; keine
Enterprise-Portfolio-Management-Plattform.

Folgende Dimensionen duerfen nicht implizit gleichgesetzt werden:

- Work Package / Wave-ID;
- Execution-Lifecycle;
- Dependency Graph;
- Product Horizon;
- Milestone / Checkpoint;
- Epic / Initiative;
- Task.

Eine Wave-ID identifiziert konkrete ausfuehrbare Arbeit, nicht Roadmapposition,
Produktreife oder Lebenszyklusstatus. Keine implizite Bereichssemantik wie
`W001-W099 = POC`, `W100-W199 = MVP`, `W200-W299 = POST-MVP`.
Eine solche Codierung darf vergleichend untersucht werden, ist nicht das bevorzugte Modell.
Spaeteres Einfuegen von Waves darf weder Umnummerierung noch ID-Vorabreservierung verlangen.

Die Darstellung `Horizon -> Milestone -> Epic / Initiative -> Wave / Work Package -> Task`
ist eine **Designhypothese**, keine festgelegte Hierarchie oder API. Nicht jedes Projekt
benoetigt alle Ebenen; Dependencies muessen quer dazu und parallel darstellbar bleiben.
Insbesondere ist `horizon: post_mvp` noch kein beschlossener Feldvertrag.

## Anforderungen fuer die spaetere Vertragsanalyse

### Horizons

Strategischer Ausfuehrungs-/Reifehorizont, getrennt vom Wave-Lifecycle.
Werte sollen projektdefinierbar, erweiterbar, sortierbar und darstellbar sein, ohne
festverdrahtete Core-Taxonomie. Beispiele: `poc`, `mvp`, `post_mvp`, `hardening`,
`operations` oder `prototype`, `pilot`, `production`, `phase_2`.
Projekte ohne Horizons muessen weiterhin funktionieren.

### Milestones / Checkpoints

Eigenstaendige Roadmap-Elemente ohne kuenstliche Wave-ID, zwischen Waves/Epics positionierbar.
Entry-/Exit-Bedingungen, vorhandene Gates und Evidence referenzierbar;
`reached` versus nicht erreicht muss eindeutig sein. Keine automatische Gleichsetzung
mit Git-Commit, Release oder `Wave = done`. Vorhandene Gate-Semantik referenzieren statt
als zweites konkurrierendes Gate-System zu duplizieren.
Beispiele: MVP CHECKPOINT, Architecture Baseline, Release Candidate, Production Readiness.

### Epics / Initiatives

Muessen ohne Wave-ID und vor Kenntnis konkreter Execution-Waves existieren koennen.
Optionaler Horizon, optionaler Entry-Milestone, explizite Entry Conditions und spaeter
materialisierte Wave-Referenzen. Eigene strategische Statussemantik, etwa
`planned`, `deferred`, `active`, `completed`, ohne den Wave-Lifecycle vorzutäuschen.
`Epic = planned` ist nicht `Wave = not_started` und keine Execution-Autorisierung.

Consumer-Beispiel: Architecture Refactoring / Domain Modularization, strategisch post-MVP,
planned/deferred, Entry ueber MVP CHECKPOINT. Beispielbedingungen:

- MVP fachlich abgeschlossen;
- relevante Runtime-/Rollenverifikation erfolgreich;
- sauberer Git-Checkpoint;
- Mendix-Metadata-Health geprueft;
- HEAD == Context Epoch;
- keine kritische offene Recovery-/Lifecycle-Situation;
- eindeutige Rollback-Baseline.

Diese Bedingungen sind Planungsinput, kein hier attestiertes Consumer-PASS.

### Waves, Tasks und Dependencies

Bestehende operative Wave-Lifecycle-Semantik erhalten. Optionale Zuordnung zu Horizon
und Epic, explizite Wave-/Milestone-Abhaengigkeiten und Milestone-Beitraege pruefen.
Tasks bleiben konkrete Arbeit und werden nicht aus blosser Epic-Sichtbarkeit erzeugt.
Numerische Reihenfolge ersetzt keine Dependency. Beispiele:

- Architecture Epic requires MVP CHECKPOINT;
- Refactor-Personnel Wave requires Architecture-Discovery Wave;
- Production Readiness requires mehrere Gates/Waves.

### Kanonische Datenhaltung

Mindestens vergleichen:

A. Erweiterung vorhandener Planning-Schemas.
B. Eigenes Roadmap-/Portfolio-Dokument mit Referenzen auf konkrete Waves.
C. Getrennte Definition und Runtime-/Lifecycle-State.
D. Deklarative Roadmap plus materialisierter Execution-State.

Nicht automatisch alles in `process-state.yaml` aufnehmen. Operativen Process-State
zuverlaessig halten; strategische Struktur nicht bei jedem Lifecycle-Schritt umschreiben.
Roadmap-/Epic-Planung versioniert und reviewbar; Board und Agenten verwenden dieselbe
kanonische Quelle. Bestehende Projekte muessen schrittweise adaptierbar bleiben.

### Board-Perspektiven

**Execution / Board:** aktuelle Wave, Tasks, Gates, Blocker, Lifecycle, Evidence.

**Roadmap:** Horizons, Milestones, Epics, geplante konkrete Waves, Dependencies,
Parallelitaet und noch nicht in Waves materialisierte Initiativen.

Gemeinsame Referenzen, aber keine erzwungene identische Visualisierung. Das Architecture
Epic muss ohne Wave-ID unter POST-MVP hinter dem MVP CHECKPOINT sichtbar sein.
Die vorhandene Event-Klassifikation `milestone` von echten Roadmap-Milestones unterscheiden.

### Agentenverhalten und Aktivierung

Roadmap-Sichtbarkeit erzeugt weder Scope, Mission-, Commit- noch Startautoritaet.
Ein planned/deferred Epic mit unerfuelltem Entry-Milestone ist kein automatisch
naechster Task. Bei Restarbeitsfragen getrennt darstellen:

`NOW / NEXT / LATER / DEFERRED / POST-MILESTONE / OBSOLETE / SUPERSEDED / FRAMEWORK-ONLY`.

Strategische Initiativen duerfen sichtbar bleiben, ohne in die operative Work Queue
gezogen zu werden. Erfuellte Entry-Bedingungen allein sind ebenfalls keine neue
Main-Agent-Autorisierung zur Ausfuehrung.

## Rueckwaertskompatibilitaet und Regressionen

Bei Aktivierung mindestens folgende Konstellationen pruefen:

- kein Roadmap-Dokument;
- nur vorhandene Waves;
- ausschliesslich textuelle Roadmap;
- Einfuehrung neuer Ebenen waehrend laufender Entwicklung;
- unbekannte/custom Horizon-Werte und eigene Sortierung;
- alte Board-Daten und bestehende `not_started` Waves;
- Epic ohne Wave-ID und ohne reservierte IDs;
- spaetere Materialisierung durch Architecture Discovery;
- querliegende Dependencies, mehrere Voraussetzungen und Parallelitaet;
- reached Milestone ohne automatische Wave-/Commit-/Release-Promotion;
- unerfuellter Entry-Milestone und fehlende Ausfuehrungsautoritaet;
- gleiche kanonische Interpretation durch Board und Agenten;
- verlustfreie, ausdruecklich optionale Uebernahme textueller Planung.

Keine kuenstliche Migration fuer Projekte, die diese Ebenen nicht nutzen.
Die bestehenden Finalization-, Gate-, Evidence-, Recovery- und Ownership-Vertraege
muessen erhalten bleiben; strategische Labels ersetzen keine dieser Pruefungen.

## Deliverables des separaten Checkpoints

A. Analyse bestehender Planning-/Process-State-/Board-Vertraege mit Quellenbelegen.
B. Begruendetes kanonisches Datenmodell fuer Horizon, Milestone, Epic, Wave, Task, Dependencies.
C. Rueckwaertskompatibilitaetsstrategie.
D. Board-UX-Konzept: Execution versus Roadmap.
E. Agent-/Lifecycle-Semantik und ausdrueckliche Aktivierungsgrenzen.
F. Schema-/Contract-Tests.
G. Board-Tests.
H. Migration-/Compatibility-Tests.
I. Consumer-Reality-Test- und verlustfreier Uebernahmeplan, ohne automatische Consumer-Migration.
J. Anschliessende Implementierung als eigener Framework-Checkpoint und eigener Commit-Scope.

Zuerst Unabhaengigkeit der Dimensionen und kleinstes vollstaendiges Modell untersuchen,
erst danach API, Dateiformat und Hierarchie festlegen. Das vorliegende Dokument selbst
ist keine Vorentscheidung fuer ein neues Roadmap-Schema.

# Framework-Follow-up: App Extension Authority / Retire Protection

## Auftrag und Aktivierungsgrenze

Autoritative Quelle: ausdrücklicher Maintainer-Auftrag vom 2026-11-29 aus der
Consumer REV-039-Reconciliation. Status: **erfasst, nicht aktiviert**.

Dies ist ein eigenständiger Framework-only Follow-up, keine neue Wave, kein
aktiviertes Work Package, keine Schema-/API-Entscheidung und keine
Implementierungsfreigabe. Jetzt wird ausschließlich dieser Fund kanonisch erfasst.
Die aktuell laufende Branch-/Worktree-/Integration-Closure wird weder unterbrochen
noch erweitert. Keine Änderungen an deren Kandidaten, Eingaben oder Evidenz.
Keine Branch-/Worktree-Erstellung, keine Framework-Implementierung, kein Push.

Keine Vermischung mit Finalization, Performance, Documentation oder dem
Roadmap-/Horizon-/Milestone-/Epic-Follow-up. Dieses Dokument ist die Erfassung des
Funds, keine Aktivierung eines Documentation-Workstreams. Die spätere Bearbeitung
braucht einen eigenen ausdrücklich autorisierten Framework-Scope.

Consumer wird jetzt weder gelesen noch verändert. Eine separate read-only
Bestandsaufnahme ist zulässig, wird durch diese Erfassung aber nicht gestartet.
Keine Consumer-Requirements, Decisions, UI-Inventar-Mutationen, Rollen-/Navigationsänderungen
oder Cleanup vor Nutzerbestätigung des tatsächlichen Bestands.

## Reality Case und Befundquelle

Die folgenden Consumer-Angaben stammen vom Nutzer und sind hier **nicht unabhängig
inspiziert oder runtime-verifiziert**:

- Consumer besitzt bewusst implementierte zusätzliche App-Seiten und Navigationspunkte,
  die im aktuellen REV-039-Mockup nicht dargestellt werden.
- Insbesondere Developer-, Administration- und Settings-Funktionen sind bewusst
  Bestandteil der Anwendung, keine versehentlich verbliebenen Artefakte.
- Ein Teil ist ausschließlich für Developer vorgesehen; ein anderer Teil zusätzlich
  für AppAdmin beziehungsweise andere ausdrücklich autorisierte Rollen.
- Diese autorisierten Funktionen sollen erhalten bleiben.

Der gemeldete generische Vertragsbefund: Die heutige Mockup-/UI-Reconciliation
scheint vor allem mockup-gesteuerte UI und `platform_boundary` abzubilden. Eine
bewusst produktseitig ergänzte, außerhalb des Mockups liegende Funktion ist jedoch
nicht automatisch Plattformfunktionalität. Ob und wo diese Unterscheidung im
Framework tatsächlich fehlt, ist bei Aktivierung mit Quellenbelegen zu untersuchen.
Der Nutzerbericht ist keine bereits reproduzierte Framework-Diagnose.

## Zentrale Invariante

**„Nicht im Mockup vorhanden“ bedeutet nicht automatisch unerwünscht,
nicht autorisiert, löschen, verstecken oder Parity-Fehler.**

Authority muss ausdrücklich bestimmt werden. Mockup-Abwesenheit allein begründet
weder eine App-Extension-Klassifikation noch eine Retirement-Entscheidung.
Ungeklärte Fälle bleiben UNKNOWN; sie sind kein impliziter Cleanup-Auftrag.

## Offene Modellhypothese

`app_extension` ist ein Arbeitsbegriff, kein festgelegter Schema-/API-Vertrag.
Mindestens folgende mögliche Authority-Klassen sind später zu untersuchen:

- MOCKUP_CONTROLLED
- PLATFORM_BOUNDARY
- APP_EXTENSION
- LEGACY_OR_RETIRE_CANDIDATE
- UNKNOWN

Diese Taxonomie darf nicht ungeprüft übernommen werden. Insbesondere ist zu
prüfen, ob Authority, Herkunft, Parity-Erwartung und Retirement-Status eigenständige
Dimensionen statt einer einzigen Klassenliste benötigen. Eine Retire-Kandidatur ist
noch keine Löschfreigabe. Keine Enum-Werte, Feldnamen, Dateiformate oder Defaults
werden mit diesem Follow-up festgeschrieben.

## Anforderungen an die spätere Vertragsanalyse

### 1. UI Inventory

Bewusst freigegebene App Extensions müssen kanonisch und nachvollziehbar erfassbar
sein, auch wenn kein Target-Mockup-Screen existiert. Zu prüfen sind Konzepte wie:

- Authority-Klasse und referenzierte Authority-Quelle;
- Audience beziehungsweise erwartete Rollen;
- Navigationserwartung;
- Parity-Erwartung;
- Schutz vor heuristischem oder automatischem Retirement.

Begriffe wie `authority_class`, `authority_ref`, `audience`, `expected roles`,
`navigation expectation`, `parity expectation` und `retire protection` sind
Analyseinput, keine festgelegten Feldnamen. Bestehendes mockup-screenbezogenes
Inventory und ein app-weites UI-/Navigationsinventar sind auf ihr Verhältnis zu
prüfen, nicht ungeprüft gleichzusetzen oder durch parallele Wahrheiten zu ersetzen.

### 2. Requirement / Decision Authority

App Extensions brauchen nachvollziehbare fachliche Authority, beispielsweise aus
Developer Decision, Requirement oder Project Policy. Ein Mockup ist für eine
App Extension nicht automatisch die führende Authority. Quellenreferenz,
Geltungsbereich, Nutzerbestätigung und widersprüchliche beziehungsweise fehlende
Authority sind explizit zu behandeln. Die bloße Existenz einer Seite oder eines
Page Grants belegt noch keine bestätigte Produkt-Authority.

### 3. Reconciliation und Parity

Die Reconciliation muss mindestens unterscheiden können zwischen:

- im Mockup erwartet und vorhanden;
- im Mockup erwartet und fehlend;
- bewusst außerhalb des Mockups vorhandener, bestätigter App Extension;
- Platform Boundary;
- ungeklärtem Überschuss;
- bestätigtem Legacy-/Retire-Kandidaten.

Eine bestätigte App Extension darf nicht allein wegen fehlender Mockup-Repräsentation
als Divergenz oder visueller Parity-FAIL gelten. Dies entbindet nicht von ihren
sonstigen UI-, Funktions-, Navigations- oder Security-Erwartungen. UNKNOWN ist als
Klärungsbedarf sichtbar zu halten, nicht automatisch als Extension, Parity-PASS
oder Retirement-Freigabe zu behandeln.

### 4. Cleanup / Retirement

Keine Ableitung `not_in_mockup == delete_candidate`.
Eine bestätigte App Extension muss gegen automatisches und heuristisches Retirement
geschützt sein. Retirement braucht einen eigenen nachvollziehbaren
Authority-/Decision-Pfad; Mockup-Abwesenheit reicht dafür nicht aus.
Zu prüfen sind sowohl explizite Cleanup-Werkzeuge als auch agentische
Reconciliation-/Bereinigungsempfehlungen. Schutz ist kein Verbot einer späteren
explizit autorisierten Entfernung, sondern eine Grenze gegen implizite Löschautorität.

### 5. Navigation und Security

App Extension bedeutet nicht „sichtbar für alle“. Erwartete Rollen, Page Grants
und Rollen-Sichtbarkeit bleiben explizit zu verifizieren. Consumer-Beispiele:
Developer-only oder Developer plus definierter AppAdmin-Teil; diese Beispiele
sind keine pauschale Rollenfreigabe für alle zusätzlichen Seiten.
Negative Tests für andere Rollen bleiben erforderlich. Versteckte Navigation
ersetzt weder Page Grants noch Server-Security.

### 6. Verification

Fehlende visuelle Mockup-Parity darf keinen falschen FAIL erzeugen; zugleich dürfen
App Extensions nicht aus der Verifikation verschwinden. Geeignete Nachweise sind:

- Navigation sichtbar beziehungsweise unsichtbar je Rolle;
- Page Grants und tatsächlicher Seitenzugriff;
- direkte URL-/Navigationszugriffe, positiv und negativ;
- Funktions-Smoke-Test;
- Server-Security;
- Retire Protection bei Reconciliation und Cleanup.

Modellinspektion allein ersetzt keine erforderliche Runtime-Verifikation.
Fehlende, fehlgeschlagene und erfolgreiche Evidence bleiben unterscheidbar.

### 7. DevBoard / UI Inventory

Prüfen, ob und wie Authority und ungeklärte Fälle sichtbar werden sollen, etwa
Mockup-controlled, App extension, Platform boundary, Unknown und Retire candidate.
Nutzer sollen erkennen können, warum ein Artefakt existiert, welche Quelle maßgeblich
ist und ob es entfernt werden darf. Dies soll insbesondere Cleanup vor größeren
Checkpoints sicherer machen. Board-Darstellung erzeugt selbst keine Authority
und darf keine zweite konkurrierende kanonische Datenhaltung schaffen.

### 8. Abgrenzung zu Roadmap / Horizon

Dieser Follow-up ist unabhängig von
`planning/roadmap-horizon-milestone-epic-follow-up.md`.

- Roadmap: Wann beziehungsweise in welchem strategischen Kontext erfolgt Arbeit?
- UI Authority: Warum existiert ein Artefakt, welche Quelle ist dafür maßgeblich,
  und darf es entfernt werden?

Strategische Zuordnung ersetzt keine Artefakt-Authority; Artefakt-Authority
aktiviert ihrerseits keine Wave oder Produktarbeit.

## Separates Consumer-Vorgehen

Vor weiterer Consumer-Produktarbeit soll Consumer separat read-only folgendes Inventar
ermitteln, ohne bereits Requirements, Decisions oder kanonische Inventare zu verändern:

`Navigation Entry -> Mendix Page -> Mockup/REV-039 Presence -> bestehende Page Grants
-> Rollen-Sichtbarkeit -> vorhandene Requirement-/Decision-Authority
-> vorgeschlagene Authority-Klasse`.

Ergebnisse und Vorschläge werden zunächst dem Nutzer zur Bestätigung vorgelegt.
Nicht jede außerhalb des Mockups vorhandene Seite wird automatisch App Extension.
Fehlende beziehungsweise widersprüchliche Authority bleibt UNKNOWN. Auch vorhandene
Grants und beobachtete Sichtbarkeit sind Ist-Befunde, keine automatisch bestätigten
Soll-Rechte. Erst nach Bestätigung des tatsächlichen Bestands dürfen separat
autorisierte Requirements, Decisions, UI-Inventar-Mutationen oder Cleanup folgen.
Die Erfassung dieses Follow-ups bestätigt keinen konkreten Consumer-Inventareintrag.

## Rückwärtskompatibilität und spätere Prüffälle

Bei Aktivierung mindestens prüfen:

- bestehende Projekte ohne neue Authority-Metadaten, ohne falsche automatische
  Extension-Zuordnung oder Retirement-Freigabe;
- bestehende Mockup-Parity und Platform-Boundary-Verträge ohne Bedeutungsverlust;
- bestätigte App Extension ohne Target-Mockup-Repräsentation;
- UNKNOWN bei fehlender oder widersprüchlicher Authority;
- erwarteter Mockup-Screen fehlt weiterhin als echter Reconciliation-Befund;
- Developer-only sowie Developer plus ausdrücklich autorisierter AppAdmin-Teil;
- negative Rollen-, Direktzugriffs- und Server-Security-Tests;
- geschützte Extension wird nicht heuristisch retired;
- explizit autorisiertes Retirement über eigenen Decision-Pfad;
- konsistente Interpretation durch Inventory, Agenten, Reconciliation und Board.

Keine automatische Consumer-Migration, Reklassifikation oder Cleanup-Aktion.
Bestehende Lifecycle-, Scope-, Ownership-, Security- und Evidence-Verträge erhalten.

## Deliverables des späteren separaten Framework-Scope

1. Quellenbelegte Analyse bestehender Mockup-/Authority-Semantik.
2. Begründetes generisches Authority-Modell mit geprüfter Taxonomie und Dimensionen.
3. Kanonischer UI-Inventory-Vertrag und Requirement-/Decision-Traceability.
4. Reconciliation- und Parity-Verhalten einschließlich UNKNOWN-Behandlung.
5. Retirement-/Cleanup-Schutz mit eigenem Authority-/Decision-Pfad.
6. Security-/Role-Verifikation einschließlich negativer Runtime-Tests.
7. Begründete Board-Darstellung auf derselben kanonischen Quelle.
8. Rückwärtskompatibilitätsstrategie und gezielte Contract-/Regressionstests.
9. Consumer-Reality-Test auf Basis des nutzerbestätigten read-only Inventars,
   ohne automatische Consumer-Änderung.

Erst die spätere Analyse entscheidet über Schema, API und Implementierung.
Dieses Dokument erfasst den Auftrag und seine Grenzen, nicht dessen Umsetzung.

# MxAgile — Einstieg für Menschen

**MxAgile ist ein Werkzeugkasten und eine Arbeitsorganisation für KI-gestützte Mendix-Entwicklung.** Du beschreibst ein Ziel; eine aktive KI-Sitzung untersucht das Projekt, klärt Fragen, plant Änderungen, setzt freigegebene Arbeit um und sammelt Prüfnachweise.

Es ist **kein fertiges Mendix-Produkt**, kein dauerhaft autonom laufender Entwicklungsserver und kein Ersatz für fachliche Entscheidungen, Freigaben oder Abnahmen. Werkzeuge und Automatisierung hängen von deiner Umgebung und dem verwendeten KI-Host ab; eine hinterlegte Regel beweist noch keine erfolgreiche Ausführung.

**Dieses Repository entwickelt das Framework.** In deinem Mendix-Projekt installiert das Setup dessen Core und passende Agenten-Anleitungen. Projektanforderungen und Projektfortschritt gehören dagegen zu deinem Projekt, nicht zum Framework-Quellstand. Kopiere nicht einfach dieses ganze Repository in eine bestehende App.

## Was bekommt mein Projekt?

- Einen Ablauf von **Discovery** (verstehen) über **Refinement** (klären) bis zu Umsetzung und Prüfung.
- Strukturierte **Requirements und Specifications**, Aufgaben, Checklisten und dokumentierte Entscheidungen.
- Ein gespeichertes Arbeitsziel (**Mission**) und zusammenhängende Umsetzungspakete (**Waves**).
- Regeln zur sicheren Wahl zwischen Studio-Pro-MCP, Concord MCP und `mxcli`.
- Verarbeitung von Mockups und Design Contracts sowie Vergleiche mit der tatsächlichen Oberfläche.
- Test Contracts, Verification Plans und **Evidence**: nachvollziehbare Belege statt bloßer „fertig“-Aussagen.
- Ein Projektgedächtnis für spätere Sitzungen und ein lokales **DevBoard** zum Lesen des Projektstands.

Drei Ebenen bleiben getrennt: **Core** liefert allgemeine Regeln, ein optionaler **Company Layer** Firmenstandards, der **Project Layer** deine Anforderungen, Entwürfe und Entscheidungen.

## Quickstart: vom Setup zum ersten Auftrag

### 1. Voraussetzungen und Installation

Du brauchst **PowerShell 7+ (`pwsh`)**, Git, Python mit pip und ein vorhandenes Mendix-Projekt mit genau einer `.mpr` im Projektstamm. Für die KI-Arbeit brauchst du einen geeigneten KI-Host, etwa Copilot, Claude Code oder Codex. Für Modell-/Runtime-Arbeit kommen die projektgebundenen Mendix-Werkzeuge und deren Voraussetzungen hinzu; für Browserprüfungen eine laufende App und ein verfügbarer Browser-/Playwright-Zugang.

Öffne ein Terminal in einer separat bereitgestellten MxAgile-Distribution. Ersetze den Beispielpfad durch dein Mendix-Projekt:

```powershell
pwsh -NoProfile -File .\mxagile-setup.ps1 -ProjectRoot "D:\Mendix\MeineApp"
```

Das Setup erkennt Installation oder Core-Update. Es richtet `mxcli` ein, wenn die Projekt-Binary fehlt, und erzeugt die MxAgile-Plattformanleitungen. Es garantiert **nicht** automatisch eine funktionierende MCP-Verbindung oder kompatible Projektartefakte. Lies das vollständige Ergebnis; bei Fehlern oder blockierender Kompatibilität nicht einfach mit Modelländerungen fortfahren.

Für einen optionalen Company Layer ist `mxagile-setup-company-layer.ps1` der öffentliche Einstieg; dessen Git-Quelle muss ausdrücklich gewählt werden. Alternative Quellen, Layer-Setup, Python-Abhängigkeiten und Update-Hinweise: [Installation und Update](docs/installation.md). Die Wrapper `install-mxagile.ps1` und `install-mxagile-company-layer.ps1` sind **deprecated**; verwende die oben genannten Setup-Einstiege.

### 2. Eine KI-Sitzung im Mendix-Projekt beginnen

Öffne **dein installiertes Projekt**, nicht das Framework-Repo, im KI-Host. Starte nach dem Setup eine frische Sitzung und lasse die vorhandenen Projektanweisungen laden. MCP-Zugänge müssen entsprechend deinem Host eingerichtet und mit dem richtigen Projekt verbunden sein; siehe [Werkzeuge und Operating Mode](#werkzeuge-und-operating-mode).

Beginne mit einem reinen Prüfauftrag:

```text
Prüfe die MxAgile-Installation und den Projektzustand read-only.
Zeige mir fehlende Voraussetzungen und den nächsten sicheren Schritt.
```

Der [System-Check](.mxagile/skills/system-check.md) untersucht Einrichtung und Kompatibilität, repariert aber nichts automatisch. Danach kannst du beispielsweise sagen:

```text
Kunden sollen Bestellungen anlegen und anzeigen können.
Untersuche zuerst das Projekt und die Quellen; kläre offene Fragen vor der Umsetzung.
```

Für spätere Sitzungen: „Setze den vorhandenen Auftrag fort“ oder „Zeige mir die Blockaden“. Neue fachliche Ziele und Umsetzung brauchen die entsprechenden Freigaben.

### 3. Das lokale DevBoard öffnen

Wechsle im Terminal in den Stamm deines **installierten Mendix-Projekts**:

```powershell
python -B .\.mxagile\tools\serve_project_board.py --project-root . --port 0 --open
```

`--port 0` wählt einen freien Port. Das Terminal zeigt `MxAgile Board: http://127.0.0.1:<Port>/`. `--open` versucht den Browser zu öffnen; falls das nicht klappt, öffne die ausgegebene URL selbst. Lass das Terminal während des Betriebs offen; **Strg+C** beendet den Server.

Das DevBoard ist lokal und **read-only gegenüber Projektartefakten**. Es startet nicht die Mendix-App, erteilt keine Freigaben und ist weder das externe Epics Board noch eine Control Plane. Es zeigt operative Projekt-/Lifecycle-Daten, keine vollständige strategische Roadmap oder projektübergreifende Portfolioverwaltung. Fehlende Daten sind nicht automatisch PASS oder FAIL.

Voraussetzungen, Ansichten, Refresh, Grenzen und Fehlerhilfe: [DevBoard-Anleitung](docs/devboard.md).

## Ein Auftrag von Anfang bis Ende

Beispiel: **„Kunden sollen Bestellungen anlegen und anzeigen können.“**

1. **Discovery:** Die KI liest das vorhandene Modell, Anforderungen und Mockups. Gibt es bereits Kunden, Bestellungen und passende Seiten? Sie hält Ergebnisse und fehlende Informationen fest.
2. **Refinement:** Du klärst beispielsweise, ob Kunden nur eigene Bestellungen sehen dürfen. Daraus entstehen Requirement, Spec und ein **Test Contract**: Was muss nachher nachgewiesen werden?
3. **Ready:** Zusammengehörige Änderungen werden als Wave mit Tasks und Checkliste geplant. Gates prüfen Voraussetzungen; die Umsetzung benötigt Entwicklerfreigabe.
4. **Implementing:** Der Agent bestätigt den aktuellen Auftrag, Projektstand und erlaubten Werkzeugweg. Er ändert Datenmodell, Zugriffsregeln, Abläufe und Seiten in ihrer Abhängigkeitsreihenfolge. Laufzeitfeedback hilft bei der Entwicklung, ist aber noch keine formale Abnahme.
5. **Verifying:** Ein **Verification Plan** bestimmt die nötigen Nachweise. Modell-/Konsistenzprüfung, erforderlicher Build, Runtime-/Browserprüfungen, Rollenprüfungen und Mockup-Vergleich werden getrennt ausgewertet.
6. **Evidence und Abnahme:** Ergebnisse, offene Lücken und relevante Screenshots werden gespeichert. Nutzerentscheidungen und erforderliche fachliche Abnahme bleiben ausdrücklich; ein gültiges Modell reicht nicht für „fertig“.
7. **Git:** Ein separat erlaubter lokaler Commit hält einen geprüften oder klar als Zwischenstand beschriebenen Umfang fest. Ein Checkpoint kann auch vor der formalen Verifikation liegen; er ersetzt sie nicht. **Push braucht immer eine eigene ausdrückliche Erlaubnis.**

Bei fehlendem Kontext oder Fehlern geht nur betroffene, noch laufende Arbeit in die nötige frühere Phase zurück. Eine bereits abgeschlossene Wave bleibt historisch erhalten; spätere Änderungen oder Reparaturen werden als neue Wave geplant.

## Werkzeuge und Operating Mode

| Bestandteil | Wofür er zuständig ist |
|---|---|
| **MxAgile** | Prozessregeln, Zuständigkeiten, Freigaben und Nachweise |
| **Main Agent** | Aktive KI-Sitzung: Auftrag einordnen, Lifecycle führen, Ergebnisse integrieren |
| **Subagent** | Begrenzter Worker mit eigenem Auftrag; kein selbstständiger Lifecycle-/Publikationsverantwortlicher |
| **Skill** | Wiederverwendbare Arbeitsanleitung, nicht selbst ein laufender Dienst |
| **MCP-Server** | Werkzeug-/Capability-Schnittstelle, über die der KI-Host Funktionen aufrufen kann |
| **Studio-Pro-MCP** | Zugang zu Fähigkeiten des geöffneten Studio-Pro-Projekts |
| **Concord MCP** | Konkreter Integrationsweg für Mendix-Fähigkeiten und Wissen; nicht gleichbedeutend mit MCP allgemein |
| **mxcli** | Projektgebundenes Kommandozeilenwerkzeug für Mendix-Inspektion, Modellarbeit und Runtime-Funktionen entsprechend seiner Version |
| **Mendix Studio Pro** | Mendix-Entwicklungsumgebung mit geöffnetem Modell |
| **Lokale Mendix-Runtime** | Laufende Anwendung für Entwicklungsfeedback und funktionale Prüfung |
| **Browser / Playwright** | Beobachtung und Tests der erreichbaren Anwendung aus Nutzersicht |
| **MxMocketeer** | Design-/Mockup-Arbeit mit eingebettetem Design Contract; MxAgile übernimmt den fachlichen Handoff |
| **DevBoard** | Lesende Darstellung von Projektartefakten und zugehörigen Statusinformationen |

Vor Modelländerungen bestimmt der Agent den **Operating Mode** anhand der tatsächlichen Umgebung und der exakten Projektidentität:

- **Dieses Projekt ist geöffnet (`LIVE-SP-CURRENT`):** Studio-Pro-MCP ist bevorzugt. Concord MCP kommt nur als bestätigter Fallback mit geeigneter Fähigkeit und korrekter Projektbindung infrage. Externe `mxcli`-Modelländerungen sind in diesem Modus verboten.
- **Dieses Projekt ist geschlossen (`CLOSED-AUTONOM`) oder Studio Pro hat ein anderes Projekt geöffnet (`LIVE-SP-OTHER`):** `mxcli` kann verwendet werden, wenn Binary, Fähigkeiten, Auftrag und Gates passen. Das fremde Projekt bleibt unangetastet.
- **Zustand unklar:** Sichere Lese-, Analyse- oder andere nicht konfliktträchtige Arbeit kann weitergehen. Vor der konkreten Modelländerung wird erneut geprüft; bleibt die Zuordnung unklar, wird gezielt geklärt.

**Verfügbar ist nicht autorisiert.** Ein Servername in einer Konfiguration beweist weder Gesundheit noch Projektbindung. Eine nicht verfügbare MCP-Route bei geöffnetem Projekt erlaubt keinen stillen Wechsel zu externen Modellwrites. Auch ein gültiger Operating Mode ersetzt keine Mission, Wave oder Freigabe.

Maßgeblich sind [Operating Mode](.mxagile/policies/operating-mode.md), [Toolkonflikte](.mxagile/policies/tool-instruction-conflict.md) und [projektgebundene Runtime-Auflösung](.mxagile/policies/local-runtime-profile.md). MCP-Konfiguration und beobachtete Fähigkeiten hängen vom Host ab; Core überschreibt unbekannte Host-Konfiguration nicht nach Vermutung.

## Wie die Arbeit geordnet bleibt

- **Mission:** dein gespeichertes aktuelles Ziel einschließlich Umfang und Abschlusskriterien. Eine Mission kann mehrere Waves umfassen.
- **Wave:** ein zusammenhängendes, sinnvoll prüfbares und wiederaufnehmbares Ergebnis; keine beliebige Anzahl Dateien und kein lokaler Sprint.
- **Task:** eine konkrete begrenzte Änderung mit Abhängigkeiten und passender Prüfung.
- **Gate:** Nachweis-/Entscheidungspunkt für den nächsten Schritt, nicht bloß ein angehaktes TODO.

Der **Main Agent** führt Prozess und Integration. Subagents können begrenzte Teilaufträge bearbeiten und liefern Ergebnisse zurück; sie dürfen weder Commit-/Push-Rechte noch finale Metadaten- oder Lifecycle-Ownership vom Elternagenten übernehmen. Parallelität benötigt unabhängigen Umfang und sichere Trennung von gemeinsamem Zustand. Nicht jeder Auftrag erfordert Subagents; tatsächliche Unterstützung wird im jeweiligen Host geprüft.

Nach Pausen vergleicht der Agent Mission, Wave-Plan, Prozessstand, Tasks und Evidence erneut. Einzelne Statusfelder oder Board-Anzeigen reichen nicht als Abschlussbeweis. Details: [Implementierungssteuerung](.mxagile/policies/implementation-control.md), [Delegation](.mxagile/policies/agent-delegation.md), [Re-Sync](.mxagile/policies/lifecycle-resync.md).

## Mockups und MxMocketeer

Mockups zeigen nicht nur Farben, sondern auch Felder, Navigation, Rollen und Interaktionszustände. Kunden-Mockup und Anforderungsdokument sind wichtige fachliche Quellen; Widersprüche werden nach der festgelegten Quellenautorität geklärt, nicht still erraten.

- **Source Mockup:** ursprüngliche Eingabe; nach Annahme unveränderlich.
- **Target Mockup:** aktuell verbindliches Vergleichsziel (active acceptance target), anfangs gegebenenfalls identisch mit der Quelle.
- **Revision:** nachvollziehbare neue Version. Ein Vorschlag ist nicht automatisch akzeptiert; eine neue Zielversion braucht ausdrückliche Entwicklerentscheidung.
- **Design Contract:** strukturierte Anforderungen, Rollen, Regeln und Zustände, beispielsweise als JSON im MxMocketeer-HTML.
- **UI Inventory:** erfasste Bildschirm-/Feldinformationen und ihre Bindung an das aktive Ziel.
- **Parity:** Soll-Ist-Vergleich mit der tatsächlichen Mendix-Oberfläche.

Die MxMocketeer-Brücke liest Contracts, prüft Änderungen und leitet betroffenen Umfang an die bestehenden MxAgile-Prozesse weiter. Sie macht aus einem neuen HTML nicht automatisch einen akzeptierten Projektstand. Eine neue Revision kann Specs, Planung und Nachweise beeinflussen; unveränderte Bereiche werden nicht pauschal neu gebaut.

**Ein funktionierendes HTML-Mockup beweist keine funktionierende Mendix-Seite.** Mockup-Laufzeit und Consumer-Laufzeit werden getrennt nachgewiesen. Siehe [MxMocketeer](products/MxMocketeer/README.md), [Quellenautorität](.mxagile/policies/source-priority.md), [Mockup-Lifecycle](.mxagile/policies/mockup-lifecycle.md) und [Design-Contract-Intake](.mxagile/policies/design-contract-intake.md).

## Verification, Evidence und „fertig“

| Prüfung | Was sie belegt — und was nicht |
|---|---|
| Struktur-/Syntaxprüfung | Lesbare, passende Struktur; noch kein ausgeführtes Verhalten |
| Mendix-/mxcli-Modellcheck und Lint | Modellreferenzen, Konsistenz oder Qualitätsbefunde im geprüften Umfang |
| Docker Check | Mendix-Konsistenzprüfung im dafür vorgesehenen Toolpfad; **kein Docker-Build** |
| Build | Erzeugbarkeit der Anwendung für die geprüfte Umgebung; noch keine vollständigen Nutzertests |
| Runtime-Start | Startversuch und Laufzeitstatus; Erreichbarkeit muss separat bestätigt werden |
| HTTP-Erreichbarkeit | Anwendung antwortet; noch kein Nachweis eines vollständigen Bestellablaufs |
| Browser-/Rollenprüfungen | Fachliche Abläufe, positive und negative Rechte sowie Datenumfang |
| Visuelle Parität | Übereinstimmung mit dem aktiven Mockup-Ziel |
| Fachliche Abnahme | Erfüllung der vereinbarten Anforderungen und erforderlichen menschlichen Entscheidungen |

Der Runtime-Vertrag bevorzugt lokale Ausführung. Docker wird nach tatsächlichem Prüfbedarf eingesetzt; Playwright benötigt eine erreichbare App, nicht zwingend Docker. Befehle müssen zur ausgewählten Toolversion passen.

**Nicht ausgeführt ist nicht PASS. Technisch gültig ist nicht automatisch fachlich fertig.** Nach Änderungen kann alte Evidence veraltet sein. Discovery Reconciliation und Refinement Reconciliation prüfen vorhandene Ergebnisse gezielt auf weitere Gültigkeit; **conservative evidence reuse** bedeutet Wiederverwendung nur mit passender Quellen-/Kontextgrundlage, nicht pauschales Löschen oder blindes Beibehalten.

Vor einer Abschlussmeldung prüft der **Terminal-State Guard** Auftrag, verbleibende Arbeit und erforderliche Nachweise. Nach abgeschlossenem Feature-Umfang (`FEATURE_SCOPE_COMPLETE`) kann der **Project/Release Completion Checkpoint** eine zusätzliche Gesamtprüfung anbieten: Quick Health Check, Integrated Product Review oder Release Readiness Review. Du kannst das Angebot gemäß Vertrag annehmen oder ablehnen; ein Wave-Abschluss ist keine automatische Release-Freigabe.

Details: [Test Contracts](.mxagile/skills/test-contract.md), [Verification Plans](.mxagile/skills/verification-plan.md), [Runtime-Strategie](.mxagile/policies/runtime-strategy.md), [Evidence](.mxagile/policies/evidence-contract.md), [Abschluss](.mxagile/policies/mission-completion.md), [Project/Release Checkpoint](.mxagile/policies/project-release-checkpoint.md).

## Git, Notes, Updates und Projektgedächtnis

Ein **lokaler Git-Checkpoint** speichert einen begrenzten Arbeitsstand. Commit-Freigabe, ausführende Identität, Repository-Regeln und Gates müssen passen; Main ist nicht allein aufgrund seines Namens commitberechtigt. **Local commit authority ist keine push authority.** Ein blockierter Recovery-/Lifecycle-Stand kann Git-Schritte verhindern; eine Nutzerzustimmung ersetzt keine fehlenden technischen Voraussetzungen.

Mendix-Metadaten-Notes ergänzen Commits unter `refs/notes/mx_metadata`. Sie sind keine fachliche Abnahme. Ein **Context Epoch** beschreibt vereinfacht, auf welcher aktuellen Projekt-/HEAD-Grundlage die Sitzung arbeitet. Nach Updates oder HEAD-Wechseln muss diese Grundlage erneut abgeglichen werden. Die Details der aktuellen Commit-/Recovery-Verträge gehören nicht in den Quickstart: [Commit Authority](.mxagile/policies/commit-authority.md), [Re-Sync](.mxagile/policies/lifecycle-resync.md), [Kompatibilität und Recovery](.mxagile/policies/project-compatibility.md).

Core-Updates erfolgen über das Setup aus der gewählten Distribution. Sie ersetzen Framework-Payload und erzeugte Projektionen, erhalten aber Projektanforderungen, Planung, Mockups und geschützte Historie. Company Layers werden getrennt verwaltet. **Aktueller Core bedeutet nicht automatisch kompatibles oder fertiges Projekt.** Ergebnisbericht und Session-Re-Sync/gegebenenfalls Neustart beachten: [Installation und Update](docs/installation.md).

Bestehende Projekte lassen sich über [Brownfield Adoption](.mxagile/skills/brownfield-adoption.md) erschließen. [Migration](.mxagile/skills/migration.md) behandelt Legacy-Artefakte; das ist ein eigener, bewusst beauftragter Vorgang, kein pauschales Überschreiben alter Projektarbeit.

## Artefaktkarte: wo finde ich was?

**Pfade relativ zu deinem installierten Projekt.** „Bei Nutzung“ bedeutet: Der Ablauf erzeugt diese Unterlagen erst bei entsprechendem Auftrag; ein frisches Setup enthält nicht schon fertige Anforderungen, Gates oder Prüfergebnisse. Pfade werden hier wie im Schema-Vertrag notiert, Windows-Terminalbefehle oben verwenden Backslashes.

| Ort | Inhalt / Entstehung |
|---|---|
| `AGENT.md` | Projektanweisungen; vorhandenen Inhalt erhalten und hier projektspezifisch ergänzen |
| `.mxagile/`, `.mxagile/policies/` | Installierter Framework-Core und Detailregeln; im Consumer nicht manuell pflegen |
| `.mxagile/orchestrator.md`, `.mxagile/lifecycle.yaml` | Ablaufbeschreibung und Phasendefinition, nicht der aktuelle Projektstatus |
| `.mxagile/tools/` | Installierte Hilfsprogramme, einschließlich Board-Launcher |
| `.mxagile/layers/` | Optional installierte Company Layers |
| `.mcp.json`, `.vscode/mcp.json` oder Host-Konfiguration | Host-/projektspezifische MCP-Einrichtung; keine garantierte Core-generierte Verbindung |
| `requirements/`, `specs/` | Angelegte Grundordner; bei Nutzung `REQ-NNN.yml` und `SPEC-NNN.yml` |
| `input-resources/ui-ux/` | Eingabeordner für Mockup-Dateien oder Bundles |
| `planning/target-mockups/` | Bei Nutzung Zielentwürfe; akzeptierte Bundle-Revisionen unter `_history/REV-NNN/` |
| `planning/ui-inventory/` | Bei UI-Arbeit Bildschirm-/Feldinventare |
| `planning/decisions/` | Bei Nutzung kanonische `DEC-NNN.yml`; ältere Projekte können Legacy-Formate behalten |
| `planning/execution-waves.md` | Bei Planung Ergebnisumfang und Abhängigkeiten der Waves |
| `planning/tasks/`, `planning/checklists/` | Task-Grundordner; bei Nutzung Tasks und Wave-Checklisten |
| `planning/mission/mission-state.yaml` | Bei aktiver Mission Ziel, Umfang und Blockaden |
| `planning/lifecycle/process-state.yaml` | Bei registrierten Waves aktueller Phasen-/Gate-Stand |
| `planning/test-contracts/` | Bei Refinement Test Contracts; nicht bloß Testskripte |
| `planning/parity/`, `planning/wave-reports/` | Bei Prüfung Soll-Ist-Berichte und Wave-Ergebnisse |
| `planning/evidence/` | Dauerhafte Prüfnachweise; übernommene Screenshots in `planning/evidence/screenshots/` sind Git-tracked |
| `.concord/` | Temporäre lokale Sitzungs-/Screenshotdaten (gitignored); nicht der kanonische Mission-/Wave-Stand |
| `<Projektname>.mpr` | Eigentliches Mendix-Modell, nicht die Planungsdokumentation |

Secrets, etwa Zugangsdaten in `.env.mendix`, niemals committen. Generated-Plattformdateien enthalten MxAgile-Projektionen; nicht mit frei editierbaren Projektanweisungen verwechseln. Der [Ownership-Vertrag](docs/injection-contract.md) beschreibt die Grenzen.

## Documentation Map: gezielt weiterlesen

Die Links führen zur Dokumentation dieser Distribution. Ein Consumer erhält nicht zwingend das komplette `docs/`- oder `products/`-Verzeichnis; dort liegen die installierten Detailverträge unter `.mxagile/`.

| Thema | Einstieg / Vertiefung |
|---|---|
| Nutzer-Quickstart | Diese README und [SETUP](SETUP.md) |
| Installation, Update und Fehlerhilfe | [Installation](docs/installation.md) |
| Lokales DevBoard | [DevBoard](docs/devboard.md) |
| Operating Mode und Werkzeuge | [Routing-Vertrag](.mxagile/policies/operating-mode.md), [Capabilities](docs/capabilities.md) |
| Mockups / MxMocketeer | [Produktüberblick](products/MxMocketeer/README.md), [Mockup-Lifecycle](.mxagile/policies/mockup-lifecycle.md) |
| Planning / Lifecycle / Delegation | [Orchestrator](.mxagile/orchestrator.md), [Wave-/Task-Steuerung](.mxagile/policies/implementation-control.md), [Delegation](.mxagile/policies/agent-delegation.md) |
| Verification und Evidence | [Test Contract](.mxagile/skills/test-contract.md), [Evidence-Vertrag](.mxagile/policies/evidence-contract.md) |
| Git / Commit / Recovery | [Commit Authority](.mxagile/policies/commit-authority.md), [Recovery](.mxagile/policies/project-compatibility.md) |
| Company Layer | [Installation](docs/installation.md), [Layer-Architektur](ARCHITECTURE.md) |
| Externes Epics Board, optional | [Board-/Backlog-Vertrag](.mxagile/policies/backlog-sync.md) — kein automatischer Scope-Import |
| Framework-Maintainer | [Contributing](CONTRIBUTING.md), [Architektur](ARCHITECTURE.md), [Detaildiagramme](docs/architecture.md), [Schemas](docs/schemas.md), [Ownership](docs/injection-contract.md) |
| Board-Technik und Belege | [Status-Inventar](docs/project-status-inventory.md), [Security-Entscheidungen](docs/board-security-decisions.md) |
| Entwürfe / zukünftige Funktionen | [Board-Redesign-Plan](docs/board-redesign-plan.md), [Redesign-Entwurf](docs/board-redesign-implementation-contract.md), [experimentelle Control Plane](docs/experimental-control-plane.md) — keine vollständige Funktionszusage |

**Stand und Grenzen:** Installierte Werkzeuge und lesbare Verträge sind nicht dasselbe wie tatsächlich in deinem Host verifizierte Fähigkeiten. Entwurfsdokumente können inzwischen umgesetzte Teilstücke neben offenen Zielen enthalten; ihr eigener Status und die aktuelle Implementierung zählen. Horizons, Roadmap-Milestones, Epics ohne Wave-ID und strategische Initiativen sind hier **Framework-Follow-up**, keine zugesagte aktuelle DevBoard-Funktion. Historische nicht beobachtbare Writer-Ausführungen bleiben unbekannt, nicht nachträglich PASS.

### Nur für Framework-Entwicklung

Canonical-Agenten-/Skill-Quellen liegen in `.mxagile/`; Plattformprojektionen sind generiert. Nach einer autorisierten Quelländerung im **Framework-Repo** verwendet der Maintainer `scripts/generate-mxagile-platform-skills.ps1` und die kanonische Instruktionsprojektion. Im Consumer übernimmt das normale Setup diese Arbeit; keine manuelle Suche-und-Ersetze-Reparatur in Core- oder Generated-Dateien.

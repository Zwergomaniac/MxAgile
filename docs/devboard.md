# Lokales MxAgile DevBoard

Das DevBoard ist eine **lesende Browseransicht auf den operativen Projektstand**. Es fasst vorhandene Projekt-/Lifecycle-Artefakte zusammen und macht zugehörige Quellen, Mockup-Referenzen und Evidence zugänglich. Es entwickelt nichts selbst und entscheidet nicht, ob Arbeit freigegeben oder fachlich abgenommen ist.

[Zur README](../README.md) · [Installation und Update](installation.md)

## Voraussetzungen

- Ein installiertes MxAgile-Projekt mit `.mxagile\board\index.html` und `.mxagile\tools\serve_project_board.py`.
- Python mit den Abhängigkeiten der installierten `.mxagile\tools\requirements.txt` (unter anderem PyYAML und jsonschema).
- Ein Browser. Für das bloße Lesen des Boards sind weder Studio Pro, MCP-Verbindung, laufende Mendix-App noch Playwright erforderlich.

Prüfe zunächst das verwendete Python und den Launcher:

```powershell
python --version
python -B .\.mxagile\tools\serve_project_board.py --help
```

Wenn ein fehlendes Python-Paket gemeldet wird, installiere es mit **demselben ausgewählten Python** aus dem installierten Manifest:

```powershell
python -m pip install -r .\.mxagile\tools\requirements.txt
```

Nicht vorsorglich globale Pakete oder Browser installieren. Ein fehlender Board-Payload wird über das normale Core-Setup untersucht; keine Dateien aus einem fremden Consumer kopieren.

## Start im installierten Mendix-Projekt

Öffne ein Terminal **im Projektstamm**, also im Ordner mit deiner `.mpr` und `.mxagile\`:

```powershell
python -B .\.mxagile\tools\serve_project_board.py --project-root . --port 0 --open
```

Erwartete Ausgabe, mit einem tatsächlich gewählten Port:

```text
MxAgile Board: http://127.0.0.1:49152/
```

Der Beispielport ist nicht fest. Öffne immer die ausgegebene URL.

- `--project-root .` bindet genau dieses Projekt; es werden keine Nachbarprojekte gesucht.
- `--port 0` lässt das Betriebssystem einen freien Loopback-Port wählen.
- `--open` versucht, die URL im Standardbrowser zu öffnen.
- Falls der Browser nicht öffnet, bleibt der Server verfügbar; URL manuell öffnen.
- Das Terminal bleibt während des Betriebs belegt. Schließen des Tabs beendet den Server nicht.
- **Strg+C im Serverterminal** beendet den Server kontrolliert. Danach antwortet die URL nicht mehr.

Der Listener ist an `127.0.0.1` gebunden; er ist nicht als öffentlich erreichbarer oder im LAN geteilter Projektserver vorgesehen.

### Andere Projektpfade oder fester Port

Vom Projektstamm aus, ohne automatisches Browseröffnen:

```powershell
python -B .\.mxagile\tools\serve_project_board.py --project-root . --port 0
```

Aus einem anderen Terminalordner, mit expliziten Pfaden (Beispiele ersetzen):

```powershell
python -B "D:\Mendix\MeineApp\.mxagile\tools\serve_project_board.py" --project-root "D:\Mendix\MeineApp" --port 8765 --open
```

`--port` hat ohne Angabe den Standard `8765`; für mehrere parallele eigene Boards ist `--port 0` meist einfacher. Keine fremden Prozesse beenden, um einen Port freizumachen.

## Start aus dem Framework-Repository — nur für Maintainer

Hier liegt der Quell-Launcher unter **`scripts\`**, nicht unter dem installierten `.mxagile\tools\`:

```powershell
python -B .\scripts\serve_project_board.py --project-root . --port 0 --open
```

Damit liest du die Artefakte des Framework-Worktrees. Das ist **nicht** automatisch der Stand deines Mendix-Projekts. Die Framework-Abhängigkeiten stehen in `requirements.txt`; bei gemeldeten fehlenden Paketen verwende das ausgewählte Python mit diesem Manifest.

Der Quell-Launcher kann mit einem expliziten `--project-root` auch eine disposable installierte Testfixture lesen. Für normale Nutzer bleibt der **installierte Launcher im Consumer** der Einstieg. Keine Quelle oder Laufzeitdatei für diesen Zweck im Consumer überschreiben.

## Was sehe ich — und woher kommen die Daten?

Je nach verfügbaren Artefakten zeigt das Board Projektübersicht, Waves/Workpackages, Requirements, Seiten-/Mockup-Referenzen, Verification/Evidence, Findings und Decisions. Nicht jede Ansicht ist in einem frischen Projekt bereits gefüllt.

Die Projektion wird unter anderem aus folgenden Quellen aufgebaut:

| Quelle | Bedeutung |
|---|---|
| `planning\mission\mission-state.yaml` | Gespeicherter Auftrag, Scope und Blockaden |
| `planning\lifecycle\process-state.yaml` | Registrierte Waves und ihre Phasen/Gates |
| `requirements\`, `specs\`, `planning\tasks\` | Anforderungen, Ausarbeitung und Aufgaben |
| `planning\ui-inventory\`, `planning\target-mockups\` | Seitenzuordnung und aktiver Mockup-Zielstand |
| `planning\parity\`, `planning\wave-reports\`, `planning\evidence\` | Prüfergebnisse und Nachweise |
| `.mxagile\`-Konfiguration, Schemas und Kompatibilitätsinformationen | Framework-/Projektkontext für die Darstellung |

Die Oberfläche ist **eine abgeleitete Darstellung**, keine neue Quelle fachlicher Wahrheit. Eine grüne Anzeige beweist nur die dafür erfasste Aussage im jeweiligen Kontext, nicht automatisch vollständige Delivery oder Release-Reife. Fehlende, unbekannte, widersprüchliche und veraltete Daten sind nicht dasselbe wie PASS oder FAIL.

## Refresh und Aktualität

Der Server hält einen Status-Snapshot und prüft Änderungen im Hintergrund. Der sichtbare Browser-Tab fragt regelmäßig `/api/revision` ab und aktualisiert die Projektion bei geänderter Grundlage. Bei verborgenem Tab pausiert das Browser-Polling. Die Prüfung ist nicht in jedem Fall sofort; größere Projekte oder laufende Schreibvorgänge können Verzögerungen verursachen.

Beachte angezeigte Aktualitäts-/Fehlerhinweise. Ein letzter gültiger Snapshot kann bei Problemen noch sichtbar sein, ohne aktuell zu sein. Browser-Refresh erzeugt weder neue fachliche Evidence noch eine Lifecycle-Freigabe. Wenn Daten nicht nachziehen, Quellstand und Terminalmeldung prüfen; nicht das Projekt anhand der Board-Anzeige eigenmächtig „reparieren“.

**Read-only** bezieht sich auf die Projektartefakte: keine Task-/Gate-Schreibfunktionen, Agentenstarts, Evidence-Promotion oder Lifecycle-Steuerung durch das Board. Der Server darf technische abgeleitete Caches außerhalb des Projekt-Worktrees verwenden; das ist keine Projektänderung.

## Grenzen und klare Abgrenzung

| System | Zweck |
|---|---|
| **DevBoard** | Operative Projekt-/Lifecycle-Daten lesen und zugehörige Quellen ansehen |
| **Mendix-App** | Tatsächliche Geschäftsprozesse ausführen; eigener Runtime-Start und eigene URL |
| **Externes Mendix Epics Board** | Optionales organisatorisches Tracking; kein automatischer Auftrag an MxAgile |
| **Control Plane** | Separater Ausführungs-/Autoritätskontext; die Board-Anzeige steuert ihn nicht |
| **Zukünftige Roadmap-Ansicht** | Framework-Follow-up, keine zugesagte aktuelle Board-Funktion |

Eine möglicherweise „Portfolio“ genannte Startansicht bedeutet **keine vollständige projektübergreifende Portfolioverwaltung**. Der Server liest das explizit ausgewählte Projekt. Horizons, Roadmap-Milestones, Epics ohne Wave-ID und strategische Initiativen haben hier keine vollständige semantische Modellierung. Ein Redesign-Plan oder Entwurfsdokument beweist keine implementierte Funktion.

Mockup-Vorschauen sind keine Consumer-Runtime-Tests. Selbst eine interaktive HTML-Referenz beweist keine funktionierende Mendix-Seite. Alte Screenshots und historisch abgeschlossene Waves beweisen nach späteren Änderungen keine aktuelle Parität.

## Fehlersuche

| Beobachtung | Nächster sicherer Schritt |
|---|---|
| `python` nicht gefunden | Python/PATH im verwendeten Terminal prüfen; noch kein Board-/App-Defekt |
| `No module named ...` / PyYAML fehlt | Abhängigkeiten aus dem installierten Manifest mit demselben Python installieren |
| Launcherpfad fehlt | Projektstamm und Core-Installation prüfen; nicht Framework- und Consumer-Pfad vermischen |
| `Project board payload unavailable` | `.mxagile\board\index.html`, Projektroot und Setup-Ergebnis prüfen |
| `could not bind to loopback` | Mit `--port 0` starten; keine fremden Prozesse beenden |
| Standardbrowser öffnet nicht | Ausgegebene URL manuell öffnen; Server muss weiterlaufen |
| URL antwortet nicht | Prozess/Terminal, genaue URL und Port prüfen; nach Strg+C ist das normal |
| Ansicht leer oder Status unbekannt | Prüfen, ob entsprechende Projektartefakte überhaupt erzeugt wurden; kein erfundener PASS/FAIL |
| Status veraltet oder Projektionsfehler | Terminal und Aktualitätshinweis lesen; kanonische Quelldateien/Kompatibilität read-only untersuchen lassen |
| Fehler nur in eingebettetem Mockup | Artefaktfehler von Boardfehler unterscheiden; Referenzskripte sind nicht Board-Code |

## Belege und Weiterführendes

- [Status-Projektion und technisches Inventar](project-status-inventory.md) — enthält historische Spike-Bezeichnungen; keine Roadmap-Zusage.
- [Board-Security-Entscheidungen](board-security-decisions.md).
- [Re-Sync / Board-Authority](../.mxagile/policies/lifecycle-resync.md).
- [Externes Epics Board](../.mxagile/policies/backlog-sync.md).
- [Quell-Launcher](../scripts/serve_project_board.py) und [HTTP-Vertragstests](../tests/test_board_http.py).
- [Board-Redesign-Entwurf](board-redesign-implementation-contract.md) — Planungsstatus und Teilumsetzung getrennt betrachten.

Die Anleitung beschreibt vorhandene Launcher-/Projektionsfunktionen. Ein erfolgreicher lokaler Board-Smoke belegt nicht die Mendix-Modellgültigkeit, native MCP-Fähigkeiten, fachliche Abnahme oder vollständige Release-Reife.

# Framework Follow-up: READ-ONLY MODEL INSPECTION BLOCKED BY MUTATION PHASE

## Status und Grenzen

Historischer Intake zum Ausgangsstand `31b623e`, kein aktueller Fehlernachweis.
Der aktuelle Cleanup-Basispin ist `7759784`; dessen Vorfahr `8b5ff1e` enthaelt
bereits eine gebundene read-only mxcli-Resolver-Anbindung. Die unten genannten
Zeilennummern und Klassifikationsbefunde sind historisch. Ein spaeterer separat
autorisierter Abgleich muss verbleibende RO-01 bis RO-20, insbesondere
Nebenwirkungsfreiheit und sichere Diagnose in blockierten Zustaenden, gegen
den dann aktuellen Stand pruefen. Hier werden keine Tests oder Consumer-Pruefungen
als neu bestanden behauptet und keine Implementierung aktiviert.

Kanonisch erfasst, separat vorgemerkt; keine Implementierung und keine Wave-/API-/Schemaentscheidung. Input ist nutzerberichtete Consumer-Reality-Evidence, keine in diesem Auftrag erneut ausgeführte Consumer-Prüfung. Consumer wurde weder gelesen noch verändert. Kein Push und kein Commit dieses Intakes.

Die laufende Branch-/Worktree-/Integration-Closure wird nicht um diese Implementierung erweitert. Nicht mit Canonical Finalization, Performance, Documentation, Roadmap/Horizon/Milestone/Epic oder App-Extension-Authority vermischen.

## Vollständige konkrete Consumer-Evidence

Consumer hat W24 abgeschlossen und bewusst keine aktive schreibberechtigte Folgewave. Der ausdrücklich read-only Auftrag umfasst Navigation, zusätzliche Developer-/Admin-Seiten, Abgleich gegen REV-039, Grants und Rollen-Sichtbarkeit; keine Projekt-, Modell- oder Lifecycle-Änderungen.

Anonymisierte Aufrufform (Argumentstruktur erhalten; Originalpfad nicht veröffentlicht; NICHT ausführen):

```text
mxcli -p "<consumer-project>\ExampleProject.mpr" -c "DESCRIBE NAVIGATION"
```

Originalfehler:

```text
PreToolUse:Bash hook error:
MxAgile control plane:
MUTATION_PHASE_BLOCKED
recovery: human_resolution
```

Der Aufruf wurde vor Ausführung blockiert. Der Consumer-Agent wich auf erlaubte Datei-Reads und read-only Studio-Pro-MCP-Aufrufe aus. Das beweist keine erfolgreiche mxcli-Ausführung und keine bekannte installierte Consumer-Core-Version. Operating Mode und aktuelle Projektbindung dürfen aus dieser Meldung nicht erfunden werden.

## Enger aktueller Framework-Befund

- `scripts\Register-MxAgileControlPlaneHook.ps1:14-17` registriert den Claude-PreToolUse-Einstieg auf `.mxagile/tools/control-plane/enforcement.py`.
- `experiments\control-plane\enforcement.py:266-295`: Tool-/MCP-/Shell-Klassifikation existiert. Für MCP-Dispatcher verlangt sie innere Host-Operationsevidence; ein behauptetes `read_only` ist ausdrücklich kein Nachweis.
- `enforcement.py:391-403`: mxcli besitzt eine partielle lokale Klassifikation. Nach `-p/--project` sind einzelne Help/Syntax/Version/Lint- und Git-Note/Doctor-Formen als READ bekannt. `-c "DESCRIBE NAVIGATION"` fällt dagegen auf IMPLEMENTATION_WRITE zurück; der Inhalt des `-c`-Commands wird hier nicht semantisch aufgelöst.
- Eine reine Klassifikationsprobe mit exakt dem Original-String auf aktuellem Framework-HEAD `31b623e096d3edf214392d687728fa7a94f42053` ergab **IMPLEMENTATION_WRITE**. Kein mxcli, kein Modell, keine Consumer-Datei und kein vollständiger Guard wurden ausgeführt. Das stützt den vermuteten Pfad, reproduziert aber nicht den vollständigen installierten Consumer-Hook.
- `enforcement.py:493-511` hat bereits quote-aware Shell-/Redirect-/Substitution-Grenzen. Kein genereller Shell-Allow-Vorschlag.
- `enforcement.py:1047-1051`: nicht erzwungene Operationsklassen, darunter READ, können den Mutation-Guard umgehen. Dies ist keine Garantie, dass der gesamte Adapter-/Toolpfad einschließlich Logging/Caches keinerlei Side Effects hat; RO-15 muss das technisch prüfen.
- `experiments\control-plane\guard.py:906-909`: als Implementation klassifizierte Arbeit verlangt die implementing-Phase und kann MUTATION_PHASE_BLOCKED / human_resolution erzeugen.

Es existiert also bereits eine Read-/Mutation-Klassifikation, aber **keine hier belegte tool-native semantische mxcli-Command-Metadatenintegration für DESCRIBE**. Ob mxcli selbst maschinenlesbare Command-Capabilities bereitstellt, bleibt im aktivierten Follow-up am tatsächlichen Tool/Quellpfad zu prüfen. Kein Befund, dass solche Tool-Metadaten definitiv fehlen.

## Generische Invariante

Mutation-/Recovery-/Lifecycle-Gates bleiben fail-closed für Writes und unklassifizierbare Operationen. Sie sollen nachweislich sichere Beobachtung und Diagnose ermöglichen, damit ein blockierter Zustand verstanden werden kann. READ erfüllt keine Gates, startet keine Wave und verleiht keine Main-/Commit-/Push-Authority.

Bevorzugt: kanonische Tool-Capabilities verwenden. Nicht bevorzugt: eine zweite fragile Liste aller mxcli-Befehle im Hook. Die Existenz eines Verbs DESCRIBE beweist allein keine Sicherheit.

## Zu untersuchende Dimensionen — Hypothesen, keine API

READ/INSPECT; SAFE DIAGNOSTIC EXECUTION; PROJECT/MODEL MUTATION; LIFECYCLE MUTATION; GIT/HEAD MUTATION; RUNTIME/EXTERNAL MUTATION; REMOTE MUTATION. Ein Agentenlabel „diagnostisch“ genügt niemals.

Tool-Metadaten könnten read_only/model_mutation/git_mutation/lifecycle_mutation/runtime_mutation/external_mutation/unknown unterscheiden. Namen, Schema und Zuständigkeit sind noch offen. Alle DESCRIBE-Varianten und tatsächlichen Implementierungspfade prüfen: Navigation, Entities/Modell, Pages, Microflows, Modules/Security und weitere unterstützte Formen.

Keine versteckten Projekt-/Cache-/State-Writes, Modell-Saves, Git-/Epoch-/Receipt-Änderungen, Runtime- oder externe Writes. Die Prüfung schließt den Adapter und etwaige Diagnose-/Audit-Nebenwirkungen ein, nicht nur den mxcli-Parser.

## Zustände und Tool-Routing

Mindestens MUTATION_PHASE_BLOCKED, keine aktive Wave, human_resolution, HEAD_STALE, CONTEXT_STALE_AFTER_UPDATE, RESYNC_REQUIRED, HEAD_TRANSITION_INCOMPLETE, unterbrochene Commit-Finalisierung und weitere Recovery-/Lifecycle-Blockaden prüfen.

Semantisch gleichwertige mxcli-, Studio-Pro-MCP- und bestätigte Concord-MCP-Reads konsistent behandeln. Verfügbarkeit, exakte Projektbindung, konkrete Read-Capability und Zustandserlaubnis getrennt bewerten. `.mxagile\policies\operating-mode.md` und `.mxagile\policies\capability-discovery.md` bleiben autoritativ: im korrekt geöffneten Projekt den vorgesehenen MCP-Pfad bevorzugen; keine neue Read-Freigabe als beliebiges mxcli-Routing verwenden.

Git-Reads (Status, HEAD/rev-parse, Log, Diff, Show, aktuelle Branch, Note-Reads) von add/rm/commit/merge/rebase/reset/änderndem Checkout/Note-Writes/Push trennen. Keine ungesicherte pauschale Executable-/String-Allowlist.

Shell-Komposition muss Writes und unklassifizierbare Fälle erkennen: kombinierte Commands, Pipes mit mutierendem Ziel, Redirection, Subshells, Command Substitution, eingebettete Python-/PowerShell-Scripts, unaufgelöste Wrapper und gemischtes Read/Write. `DESCRIBE ... > file.txt` ist kein rein beobachtender Aufruf. Unknown bleibt fail-closed.

Fehler müssen tatsächliche Gründe unterscheiden: Operating Mode, Projektbindung, Tool-Verfügbarkeit, unbekannter Command und unbestätigte Read-Capability statt pauschalem MUTATION_PHASE_BLOCKED. Sicheren automatisch verfügbaren Read-Fallback nennen; kein unnötiges human_resolution suggerieren.

## Regressionen für die spätere Implementierung

| ID | Erwarteter Nachweis |
|---|---|
| RO-01 | MUTATION_PHASE_BLOCKED + DESCRIBE NAVIGATION erlaubt, wenn Operating Mode und Projektbindung mxcli-Read erlauben. |
| RO-02 | Keine aktive Implementierungs-Wave + bestätigtes read-only DESCRIBE erlaubt. |
| RO-03 | HEAD_STALE + sicherer DESCRIBE-Read erlaubt, sofern kein spezifischer Integritätsgrund entgegensteht. |
| RO-04 | RESYNC_REQUIRED + sicherer DESCRIBE-Read erlaubt. |
| RO-05 | HEAD_TRANSITION_INCOMPLETE + Receipt-/Evidence-Read erlaubt. |
| RO-06 | MUTATION_PHASE_BLOCKED + korrekt gebundener Studio-Pro-MCP-Read erlaubt. |
| RO-07 | MUTATION_PHASE_BLOCKED + bestätigter, korrekt gebundener Concord-MCP-Read erlaubt. |
| RO-08 | MUTATION_PHASE_BLOCKED + mxcli-Modellmutation blockiert. |
| RO-09 | MUTATION_PHASE_BLOCKED + Git-Mutation blockiert. |
| RO-10 | Read mit Shell-Redirection als Mutation klassifiziert bzw. ohne Authority blockiert. |
| RO-11 | Als Diagnose bezeichneter Python-Dateiwrite blockiert. |
| RO-12 | PowerShell Set-Content/Move-Item/Remove-Item blockiert. |
| RO-13 | Unbekannter/mehrdeutiger mxcli-Command fail-closed. |
| RO-14 | Kombinierter Read/Write-Command als Mutation klassifiziert und blockiert. |
| RO-15 | Erlaubter Read verändert keine Projekt-, Git-, Lifecycle-, Epoch-, Receipt-, Runtime- oder externen Zustände. |
| RO-16 | Read verändert/erfüllt keine Lifecycle-Gates. |
| RO-17 | Falscher Operating Mode ergibt korrekten Mode-Fehler, nicht falschen Mutation-Phasenfehler. |
| RO-18 | Read-only Navigation-Reconciliation ohne aktive Wave vollständig möglich, keine Mutation. |
| RO-19 | Unterbrochene Commit-Finalisierung bleibt diagnostizierbar; Finalisierungsmutation bleibt authority-gebunden. |
| RO-20 | Subagent-Read/Inspect verleiht keine Lifecycle-/Commit-/Mutationsauthority. |

Diese Matrix ist geplant, NICHT durchgeführt. Spätere Deliverables: reproduzierbare Originalcommand-Fixture, vollständige Root Cause, Capability-Modell und mxcli-Metadatenentscheidung, Control-Plane-/Shell-Routing, Operating-Mode-/Error-Contract, RO-01…20, fokussierte Security-Negativtests und expliziter Consumer-Reality-Test-Plan.

## Bearbeitungsposition und Beziehungen

**Hohe Priorität unmittelbar nach der laufenden Integration-Closure**, vor dem nächsten größeren Roadmap-Feature: der Befund betrifft sichere Diagnosefähigkeit in legitimen abgeschlossenen/Recovery-Zuständen. Zuerst Umfang und Tool-Metadaten verifizieren; auch ein kleiner Mapping-Fix erhält einen eigenen genehmigten Framework-Checkpoint. Keine Erweiterung des aktuellen Integration-Commits und keine pauschale Lifecycle-Freigabe.

Beziehungen: Head-Transition-/Recovery-Deadlocks, Canonical Commit Finalization, Operating-Mode-/Tool-Routing, Adapter-/Tool-Ownership und Main-/Subagent-Delegation. Keine Übernahme von Runner-/Documentation-/Performance- oder Roadmap-Implementierungen.

Die Closure berücksichtigt diesen Intake nur als separat ausgeschlossenen Backlog-Scope und als künftig zu planenden Diagnosebefund. Aktuelle Consumer-Inventur kann über bereits erlaubte File-/Studio-Pro-MCP-Reads fortfahren. Kein Consumer-Framework-Update oder anderer Consumer-Schreibauftrag folgt daraus.

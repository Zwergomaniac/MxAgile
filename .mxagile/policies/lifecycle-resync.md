# Policy: Lifecycle Re-Sync & Interrupt/Resume

Definiert, wie MxAgile-Agents nach Unterbrechungen und beim Session-Start den Lifecycle-Zustand
rekonstruieren und Benutzeranweisungen korrekt klassifizieren.

Schema fuer `process-state.yaml`: `.mxagile/schemas/process-state.schema.json`
Maschinenlesbare Lifecycle-Definition: `.mxagile/lifecycle.yaml`

---

## Grundprinzip

Der USER hat die Kontrolle ueber die Session.

Der MxAgile Lifecycle ist das autoritative Register des Lieferfortschritts.

Eine Benutzeranweisung impliziert KEINEN automatischen Lifecycle-Uebergang.

Bevorzugte Reaktion auf eine Unterbrechungsanfrage:

    1. Legitime Anfrage ausfuehren
    2. Lifecycle-Wahrheit bewahren
    3. Danach re-synchronisieren

Nur ablehnen oder zurueckstellen, wenn die Ausfuehrung eine Safety-Regel verletzt
oder Lifecycle-Evidenz faelschlicherweise als valide erscheinen lassen wuerde.

---

## Gebundene HEAD-Transition (Control-Plane-Experiment)

Ein Delivery-Preflight allein ist **keine** Post-Operation-Attestation. Unter dem
experimentellen PreToolUse-Guard muessen `pull`, `merge`, `rebase` und `cherry-pick`
ueber den installierten, integritaetsgeprueften `head_transition.py` laufen:

```powershell
python -B "<absolute-project-root>\.mxagile\tools\control-plane\head_transition.py" --project-root "<absolute-project-root>" execute --run-id RUN-current-session -- pull --no-rebase
```

Installation, kanonische Epoch-Provisionierung und der autorisierte HEAD-Runner verwalten
lokal im Git common-dir `info/exclude` die exakten Runtime-Ownership-Praefixe
`/.concord/context-epoch.yaml`, `/.concord/delegation-handoffs/` und
`/.mxagile/state/runs/`. Dadurch macht eine eingehende `.gitignore`-Aenderung lokale
Controller-/Run-Belege nicht ploetzlich zu Produkt-Dirtiness. Kein Projekt-Commit,
keine breite `.concord/`- oder `.mxagile/state/`-Regel, kein automatisches Untracking
oder Verbergen bewusst getrackter Projektartefakte.
Linked Worktrees teilen die lokale Exclusion, nicht ihre Epoch-Dateien. Bereits getrackte
Runtime-Dateien werden als `TRACKED_RUNTIME` reportet und nicht stillschweigend migriert.

Der Runner besitzt die gesamte Grenze: kanonischer Delivery-Preflight -> gebundener
Git-Aufruf ohne Shell -> Postcondition -> kanonischer Epoch Writer -> atomarer
Checkpoint -> naechster Delivery-Preflight. Er bindet Project Root, worktree-spezifisches
Git Directory, Branch, Base HEAD, Zielcommit, Epoch-Hash, Mission, Wave und Transition-ID.
Der aktuelle Adapter hat **keinen PostToolUse-Hook**; rohe HEAD-Mutationen erhalten
`BOUND_HEAD_TRANSITION_REQUIRED`, nicht die Behauptung eines automatischen Post-Hooks.
Unerwartete externe HEAD-Drift bleibt unveraendert `HEAD_STALE` und fail-closed.

Das projizierte Receipt liegt im gitignorierten, worktree-lokalen
`.mxagile/state/runs/`. Der Runner besitzt zusaetzlich geschuetzte Receipt-Kopien,
Write-ahead-Preimages, unveraenderliche Receipt-Historie und seinen gemeinsamen
Execute/Resume/Repair-Lock unter `mxagile-runtime-recovery/` im **worktree-spezifischen**
Git Directory, nicht im gemeinsam genutzten Git common-dir. Runtime-Dateien selbst
bleiben im Checkout; sie werden nicht in Git-Metadaten verschoben. Diese Belege sind
kein neues Mission-/Wave-Register und Audit ist niemals Lifecycle-Autoritaet. Unmerged Entries, Integrationsmarker, Fehler und Abbruch lassen die
Transition offen und finalisieren keinen Epoch. `RUNNING`/`TRANSITION_INCOMPLETE`
blockieren normale Writes auch nach Rueckkehr zum alten HEAD. Gezielte Recovery erfolgt
mit `resume --transition-id <receipt-id>` nur nach belegtem Git-Erfolg oder mit
`abort --transition-id <receipt-id>` fuer die eigene Integration. Kein generisches
"uebernimm aktuellen HEAD" und kein manuelles Editieren des Epoch/Receipts.

Ein erfolgreicher Git-Aufruf, dessen Resync unterbrochen wurde, bleibt
`RESYNC_REQUIRED`. Ein Write-ahead-Receipt bindet den exakten atomar geschriebenen
Checkpoint-Hash; nach Interrupt zwischen Checkpoint und Abschluss wird dieser erneut
attestiert, nicht blind neu geschrieben. Eine Wiederholung fuer die bereits abgeschlossene,
weiterhin exakt passende Transition meldet `ALREADY_COMPLETED`, ohne neuen Checkpoint,
Receipt-Umschreibung oder Audit-Events. No-op Git-Operationen bei unveraendertem HEAD
schreiben den gueltigen Epoch ebenfalls nicht neu. Fehlende/abweichende Belege bleiben blockierend.
Alte VERIFIED-Claims werden bei der Transition zu UNVERIFIED; FAILED/UNVERIFIED-Evidenz
bleibt erhalten. Checkpoint-/Transition-Erfolg und Audit (`RECORDED`, `UNAVAILABLE`,
`NOT_OBSERVABLE`) werden getrennt ausgegeben.

### Tracked-Runtime-Kollision: explizite gebundene Voraussetzung-Reparatur

`local_runtime_exclusions.py` ist die gemeinsame Ownership-Klassifikation fuer den
lokalen Epoch, Delegation-Handoffs und das vorhandene lokale `.mxagile/state/runs/`
Ledger. Lokales Aussehen allein ist keine Ownership: beispielsweise Screenshots,
Produktartefakte und kanonische Mission-/Wave-Dateien werden nicht dadurch reparierbar.
Prospektives Tracking wird vor dem Git-Aufruf inventarisiert, bei Merge/Pull auch im
berechenbaren Merge-Tree. Sichere lokale Bytes, Dateimodus-Bits und eine vollstaendige
Runtime-Datei-/Verzeichnisinventur werden vor der Integration an Transition, Base und
Ziel gebunden. Die geschuetzte vollstaendige Inventur belegt auch vorher fehlende Dateien,
die erst durch Merge-Verzeichnisumbenennungen entstehen; fehlende Dateien werden nicht
aus fremden Inhalten rekonstruiert. Dateimodus-Bits sind kein vollstaendiges NTFS-ACL-Backup.
Bereits vorher getrackte Runtime, unsichere Pfade/Dateitypen, Case-/Windows-Pfad-Aliase,
Runtime-Container als Dateien, eingehende Lock-Dateien oder zu grosse Preimages blockieren
**vor** der Integration; es wird keine fehlende Autoritaet geraten.

Fuehrt ein belegter erfolgreicher Git-Aufruf erstmals zu getrackter Runtime, meldet
`RESYNC_REQUIRED` die ausdrueckliche Ursache `TRACKED_RUNTIME_COLLISION`. Der Guard
empfiehlt `propose_bounded_repair`/Human Resolution statt eines bereits unmoeglichen
normalen Resume oder alleinigen Resync. Die fixe Capability heisst `repair-runtime`
mit exakt einer Transition-ID; freie Pfade, Git-Argumente und Reparatur-Kommandos sind
keine akzeptierten Parameter. Ausfuehrung erfordert eine aktuell attestierte MAIN
Identity und eine typisierte explizite Host-Human-Freigabe. SUBAGENT, UNKNOWN,
Agent-JSON und automatische Tool-Erfolgsmeldungen materialisieren keine Freigabe.
Ohne echten Host-Adapter bleibt diese identity-abhaengige Capability UNAVAILABLE;
synthetische Tests belegen keinen nativen Host-Support.

Die Capability benutzt dieselbe One-shot-Autorisierung, fuer diesen Vorgang aber ihren
worktree-spezifischen geschuetzten Git-dir-Store. Sie bindet Repository, Worktree,
Branch, HEAD, Reflog, exakten Index, Pfade, Incoming-Blobs und Preimages. Nur die
festgestellten Runtime-Indexeintraege werden entfernt. Vorhandene lokale Bytes werden
exakt restauriert; vorher fehlende Runtime bleibt fehlend statt fremde Session-/Gate-
Autoritaet zu importieren. Der aktive Controller-Receipt wird durch seinen eigenen
Runner fortgeschrieben, nicht durch das historische Preimage zurueckgesetzt.
Danach laeuft der vorhandene kanonische Epoch Writer gegen den belegten neuen HEAD.
Produkt-Dirtiness, fremdes Staging, Index-/HEAD-Drift oder unpassende Belege bleiben
blockierend. Runtime-Dirtiness auf genau den durch HEAD eingefuehrten Kollisionspfaden
wird nicht mit Produkt-Dirtiness verwechselt; Git-Parents/Tree werden weiterhin unabhaengig
attestiert. Lock/Lease und Write-ahead-Status erlauben Resume nach Unterbrechung zwischen
Freigabe, Lease-Verbrauch, Index-Reparatur und Resync. Das Receipt bleibt auch nach
kanonischem Postflight `RESYNC_REQUIRED`, bis der verbrauchte Lease und sein Abschluss
reconciled sind; erst dann ist normale Mutation wieder moeglich. Bei bereits geschriebenem
Checkpoint bzw. verbrauchtem Lease wird nur der fehlende Abschluss attestiert, kein neuer
Epoch erfunden. Writer-Exit und redigierte Ausgabe bleiben als Fehlerdiagnostik erhalten.
Abgeschlossene Wiederholung mutiert nichts.

Die einzige Clean-State-Ausnahme ist die **exakte attestierte administrative
Runtime-Indexloeschung**. Der Merge-HEAD bleibt erhalten; kein freier Reparatur-Commit
ist Voraussetzung fuer Resync. Ein spaeterer normal autorisierter MAIN-Produktcommit
uebernimmt diese Indexloeschungen ausdruecklich neben seinem exakten Produkt-Staging;
Runtime-Dateien werden nicht wieder hinzugefuegt. Bereits exakt passende Produkt-Staging-
Eintraege bleiben moeglich; fremdes Staging bleibt durch die normale Scope-Pruefung
blockiert. Produkt-Scope und administrative Index-Delta bleiben im Commit-Proposal
getrennt und gemeinsam an den aktuellen Index gebunden. Hat ein spaeterer externer HEAD
die Runtime-Loeschungen bereits dauerhaft aufgenommen, wird die alte Delta nur nach
belegtem aktuellem kanonischem Resync und vollstaendig fehlendem Runtime-Tracking in
HEAD/Index als `retired` mit leeren Staging-Pfaden weitergegeben. Das alte Receipt wird
nicht auf den neuen HEAD umgeschrieben; sein Recovery-Beleg bleibt im Folge-Proposal.

Der originale fehlgeschlagene Receipt ist bytehashgebunden. Er, Preimages, Autorisierungs-Audit und jede
Receipt-Revision bleiben erhalten. Abschluss hat `resolution: BOUNDED_RUNTIME_REPAIR`;
das urspruengliche Failure wird nicht entfernt oder als normale erfolgreiche Transition
uminterpretiert. Resync ist keine Gate-Erfuellung und hebt andere Blocker nicht auf.
Ohne gueltigen Transition-Beleg/Preimage (etwa historische bereits getrackte Runtime),
bei fremder Epoch-Aenderung ohne Trackingwechsel oder bei korrupter Scope-/Receipt-
Autoritaet ist dieser Pfad **nicht** zulaessig: explizite gesonderte Ownership-/Human-
Resolution bleibt notwendig. Diese allgemeineren Recovery-Klassen sind damit nicht
als geschlossen behauptet.

Framework-Updates behalten ihren kanonischen Update-/Restart-Recovery-Pfad;
`head_transition.py` ist **kein** Ersatz fuer Update-Autorisierung, Contract Reload,
Doctor oder echte Host-Restart-Bestaetigung. Nach dessen bereits abgeschlossenem Resync
lautet die Folgeaktion `delivery_preflight`, nicht noch ein Resync-Zyklus.

Die gebundene Route erfordert Git 2.38+ fuer eine read-only `merge-tree`-Attestation;
fehlende Capability blockiert bereits vor der Operation. Merge-Parents **und** erwarteter
Merge-Tree sowie Cherry-Pick-/Rebase-Patch-Identitaet werden geprueft, nicht nur Exit-Code
oder eine beobachtete neue HEAD-SHA. Ein nachtraeglich durch einen Hook veraenderter Tree
wird auch bei passenden Parents/Reflog-Nonce nicht uebernommen.

Unterstuetzte Git-Optionen sind bewusst begrenzt; fuer nicht unterstuetzte Optionen wird
kein Ersatzverhalten geraten. Kein `--continue`, `--quit`, `--abort` oder Shell-Komposition
in der Execute-Route; Abort hat die eigene gebundene Route. Pull-Ziele sind ein
konfigurierter Upstream oder explizit Remote-Name plus Branch, keine URL/Credentials.

---

## Autoritaetsreihenfolge

Bei Widerspruechen zwischen Quellen gilt:

1. Repository-Artefakte (Checklist, Story-Specs, Decisions, Input-Resources) — autoritativ
2. `planning/lifecycle/process-state.yaml` — **kanonischer** Wave-Laufzustand (Git-tracked, durable)
3. `.concord/scratch/process-state.yaml` — lokaler Session-Cache; nur ergaenzend wenn
   `planning/lifecycle/process-state.yaml` fehlt oder juenger ist. NICHT die autoritative Quelle.
4. `.mxagile/lifecycle.yaml` — kanonische Phasen- und Gate-Definitionen
5. Konversationsspeicher — ergaenzend; NICHT ausreichend als alleinige Grundlage

Ein frischer Agent ohne Konversationsgeschichte MUSS den Zustand aus (1)-(2) und (4) allein
rekonstruieren koennen. Das Loeschen von `.concord/scratch/` darf keine kanonische
Lifecycle-Information zerstoeren.

---

## Pending framework restart at session startup

On EVERY new SessionStart, including a greeting such as "hi", framework/update/restart recovery
precedes Context/Lifecycle freshness, which precedes Operating Mode Discovery and then normal
Mission/Wave/Delivery. Do not wait for the User to mention the update. Do not offer an old Wave,
start Delivery, or show a generic mode menu before these startup checks.

The canonical Claude SessionStart hook invokes installed `framework_update_recovery.py
session-start --project-root <absolute-root>` and injects a read-only restart-status snapshot
before the first message. It neither acknowledges a restart nor reloads contracts/Doctor/re-sync
on behalf of the agent, and never performs network checks, plugin updates or state writes.
A native SessionStart/compact event alone is NOT a restart attestation. Consume a snapshot only
from the current host invocation; otherwise query installed `framework_update_recovery.py
restart-status --project-root <absolute-root>` once, read-only. The persistent update/restart
receipt supplies the Update ID; the helper may generate a new Run ID for a genuinely new
host session. Never infer a host restart from a new helper process or random Run ID.
Stop the old session. In the real new session, one simple genuine User confirmation permits
`acknowledge-restart --project-root <absolute-root> --human-confirmed`; no copied IDs or
manual framework commands from the User are required.

If a successful follow-up update supersedes an older recovery, status uses the current
receipt even when restart_required is false. Persist its bounded reconciliation with
`synchronize-update --project-root <absolute-root>` or let `recover-session` do so
before continuing. The older record remains SUPERSEDED history in the same store, not
current authority. Never supersede during a partial/open update transaction. A resync-only
update needs no invented restart acknowledgement; see `project-compatibility.md`.

An already acknowledged Update ID never asks for another restart/confirmation. Read the
returned contract paths and active agent/skills explicitly from disk, then run the installed
`recover-session --project-root <absolute-root> --contracts-reloaded`. Fresh Doctor and the
existing preserve-evidence writer continue automatically only when canonical preflight is
ready. Otherwise report the actual migration, Human decision, Doctor or lifecycle-scope
blocker. READY is operational recovery completion, not a lifecycle transition or Delivery
permission. `RESTART_RECOVERY_LOOP` is a Framework finding: inspect/reconcile, not restart
again. Historical installer handoffs are not a new update after acknowledgement; see
`project-compatibility.md` and `update-contract.md` for receipt precedence and evidence.

## Contract-aware Epoch recovery

Bei aktuellen Core-Installationen prueft der installierte Epoch Writer vor jedem Write:
aktuelle beobachtbare Contract-Identitaet, schema-gueltige contract_migration COMPLETE,
keine aktive Update-Transaktion, vollstaendige zur Core-Identitaet passende Pflichtprojektionen,
keine laufende DFC-/Canonicalization-Migration und einen aktuellen nicht-BLOCKED Doctor.
PROJECTION_RECOVERY_REQUIRED verlangt zuerst expliziten installed-Core Projection-Resume;
Migration, echte Human Decision, Doctor und Lifecycle-Reconciliation folgen erst danach.
Weder ein neues Core-Provenance-Datum noch ein alter Projection-Manifest oder historischer
Complete-Status ersetzt diesen Nachweis. Der installierte Preflight-Producer muss dem in Core
Provenance gebundenen Codehash entsprechen. Fehlende/unverifizierbare Identitaet ist keine
Freigabe. Alte Cores ohne den neuen Contract-Provenance-Eintrag behalten ihren bisherigen ABI;
das ist kein nachtraeglicher Nachweis aktueller Contract-Kompatibilitaet.

`resync-preflight` liest Mission-ID und active_wave nur aus kanonischem Mission-State und
Phase nur aus der zugehoerigen kanonischen Process-Wave. Widersprechende explizite Selektoren,
fehlender Scope oder not_started fuehren zu RECONCILIATION_REQUIRED, vor Epoch-Writes.
Historischer Epoch, Branch/HEAD und Konversationsnarrative waehlen keine Mission oder Wave.
READY_FOR_RESYNC ist transient und keine Implementierungs-, Gate- oder Acceptance-Freigabe.

Der begrenzte Recovery-Aufruf verwendet den installierten Writer mit `-PreserveEvidence`.
Er schreibt nur operationalen Epoch/Audit-State; kanonische Mission/Process und historische
tracked Epoch-Kopien werden nicht umgeschrieben. Normale Writes behalten ihre bisherigen
Lifecycle-/Scope-Gates. Generische Shell-Writes und Cleanup bekommen dadurch keine Ausnahme.

## Projektroot-Bestimmung

**Lifecycle Re-Sync operiert ausschliesslich vom aktuellen MxAgile-Projektroot.**

Die erste Aufgabe der Re-Sync ist die Bestimmung dieses Roots.
Danach wird der Lifecycle-Zustand NUR aus Artefakten innerhalb dieses Roots rekonstruiert.

### Marker-Erkennung

Ein Verzeichnis ist der MxAgile-Projektroot wenn es mindestens eines der folgenden
kanonischen Marker enthaelt:

| Marker | Bedeutung |
|---|---|
| `mxagile-project.yaml` | Explizite MxAgile-Projektkonfiguration |
| `.mxagile/` | Installiertes MxAgile-Framework |
| `.concord/` | Laufzeit-/Artefakt-Verzeichnis von MxAgile |
| `planning/checklists/` | Vorhandene Implementierungspflichten |
| `*.mpr` | Mendix-Projektdatei |

### Bestimmungsalgorithmus

1. Aktuelles Arbeitsverzeichnis (CWD) pruefen — Marker vorhanden? → Das ist der Projektroot.
2. Falls CWD keinen Marker hat: ein Verzeichnis nach oben gehen, erneut pruefen.
3. Sobald ein Marker gefunden: Projektroot festgelegt — weiteres Traversieren stoppen.
4. Falls eine `.git`-Grenze ueberschritten wird ohne Marker: Traversieren sofort stoppen.
   Das CWD oder das naechste Verzeichnis mit Markern ist der Root.

Maximal 1-2 Verzeichnisebenen nach oben traversieren. Kein Suchen ueber das ganze Dateisystem.

### Eindeutigkeit

Sobald der Projektroot bestimmt ist, gilt er fuer die gesamte Session.
Re-Sync liest KEINE Artefakte ausserhalb dieses Roots.

---

## Scope-Grenzen (Boundary Rules)

Waehrend normaler Lifecycle Re-Sync gilt:

**NICHT traversieren:**
- Eltern-Repositories (z.B. framework dev-tree ausserhalb des Projektroot)
- Geschwister-Projekte oder Geschwister-Testprojekte
- `project-templates/` Verzeichnisse ausserhalb des Projektroot
- Verschachtelte Repositories die kein MxAgile-Marker des aktuellen Projekts enthalten
- Unverwandte `.git`-Verzeichnisse

**NICHT modifizieren:**
- Eltern-Repositories
- Geschwister-Projekte
- Framework-Repositories ausserhalb des Projektroot
- `.gitignore` von Eltern- oder Geschwister-Repos

**Boundary-Beispiel (Reality-Test-Regression):**

    CWD = MxAi-Dev-System/.testing-greenfield-rt4/

    Korrekt:
      Projektroot = .testing-greenfield-rt4/
      Re-Sync liest: .testing-greenfield-rt4/.mxagile/lifecycle.yaml
      Re-Sync liest: .testing-greenfield-rt4/.concord/scratch/process-state.yaml
      Re-Sync liest: .testing-greenfield-rt4/planning/checklists/W01-implementation-checklist.yaml

    Falsch (verboten):
      Traversieren in MxAi-Dev-System/ (Eltern-Framework)
      Lesen von MxAi-Dev-System/.mxagile/ als Lifecycle-Quelle
      Lesen von MxAi-Dev-System/project-templates/ oder Geschwister-Testprojekten
      Aendern von MxAi-Dev-System/.gitignore
      Erstellen eines Commits im Eltern-Repository

---

## Git-History

Git-History ist KEIN kanonischer Lifecycle-Zustand.

**Normaler Startup Re-Sync darf Git-History NICHT verwenden**, wenn die kanonischen
Projekt-Artefakte die benoetigte Evidenz liefern:

    Primaere Evidenz:
    lifecycle.yaml -> process-state.yaml -> implementation-checklist
        -> decisions.md -> story specs -> input-resources

Git-History darf NUR inspiziert werden wenn:
- Der Benutzer eine explizite Repository-History-Aufgabe stellt, ODER
- Die kanonischen Projekt-Artefakte fehlen UND der Benutzer ausdruecklich genehmigt

Das Fehlen von `process-state.yaml` bedeutet: Lifecycle-Phase aus vorhandenen
Artefakten ableiten (Checkliste, Story-Specs, Gate-Artefakte) — NICHT: Git-Log lesen.

Davon getrennt ist die begrenzte read-only Change Detection nach
`external-change-reconciliation.md`: erst Repository Boundary/Git Integrity,
dann Framework-/Contract-Re-Sync, danach worktree-lokalen Reconciliation-State
pruefen, External Changes erkennen und erforderliche Impacts reconciliieren.
Nur ein gueltiger gebundener Watermark erlaubt dessen begrenzten Commit-Range;
ohne Baseline kein History-Scan. Git-Deltas rekonstruieren niemals Lifecycle-State.
Git-Integrity-Fehler blockieren Drift-Auswertung und normale Mutation, nicht das
Lesen legitimer kanonischer Lifecycle-/Contract-Artefakte.

---

## Git-Mutationen verboten waehrend Orientation/Re-Sync

Orientierung und Lifecycle Re-Sync sind KEINE Erlaubnis fuer:

- `git add`
- `git commit`
- `git push`
- Aendern von `.gitignore` (in keinem Repository)
- Bereinigen oder Reparieren von Eltern-/Geschwister-Repositories

Solche Aktionen sind nur erlaubt wenn sie:
1. Teil der aktuellen Liefer-Aufgabe sind, ODER
2. Ausdruecklich vom Benutzer in derselben Session angefordert wurden

Das Finden eines `.git`-Verzeichnisses ausserhalb des Projektroot ist kein Anlass fuer
Reparatur, Cleanup oder Commit-Erstellung.

---

## Verschachtelte Repositories

Das Auffinden eines weiteren `.git`-Verzeichnisses ausserhalb des aktuellen Projektroot
ist kein Re-Sync-Problem.

- Nicht untersuchen, nur weil es existiert.
- Nicht reparieren, nur weil es unaufgeraeumt aussieht.
- Nicht in die Lifecycle-Zustandsrekonstruktion einbeziehen.

---

## Startup Re-Sync Algorithmus

Beim Uebernehmen eines bestehenden Projekts oder nach einer Session-Pause:

0. **Projektroot bestimmen** — Marker-Erkennung (siehe oben). Alle nachfolgenden
   Pfade sind relativ zu diesem Root. Nicht ausserhalb suchen.
1. `<projektroot>/.mxagile/lifecycle.yaml` lesen — gueltige Phasen und Gate-Definitionen
2. `planning/execution-waves.md` lesen — geplante Waves, Outcome/Scope und Abhaengigkeiten.
3. `planning/mission/mission-state.yaml` lesen, falls vorhanden — Missionsumfang,
   `waves_in_scope`, `active_wave` und Blocker.
4. `planning/lifecycle/process-state.yaml` lesen — Phase und Gate-Ergebnisse je Wave (kanonisch, Git-tracked)
   Fallback: `.concord/scratch/process-state.yaml` wenn `planning/lifecycle/` nicht existiert
   (Legacy-Projekt oder erste Session nach Core-Update ohne Migration)
5. Process-State validieren (siehe Zustandsvalidierung unten)
6. `planning/checklists/W*-implementation-checklist.yaml` und kanonische Tasks lesen —
   abgeschlossene, verbleibende, blockierte und Wave-zugeordnete Arbeit
7. `sprints/decisions.md` lesen — offene Entscheidungen und Blocker
8. `planning/stories/`, Requirements und vorhandene Wave-Reports/Acceptance-Evidence lesen
9. `input-resources/` inventarisieren — aktuelle Projekteingaben, auf Aenderungen pruefen
10. Rekonstruieren: Status jeder in-scope Wave, frueheste betroffene Phase und naechste Aktion

Die Re-Sync-Ausgabe bildet fuer jede geplante/in-scope Wave eine temporaere Uebersicht,
ohne einen neuen persistierten Status oder ein weiteres Schema einzufuehren:

| Re-Sync-Status | Evidenzregel |
|---|---|
| `COMPLETE` | Kanonische Phase `done` und passende Wave-Abschluss-/Acceptance-Evidence; historische Faelle zusaetzlich nach `legacy-completion-reconciliation.md` pruefen. |
| `ACTIVE` | Gueltige nichtterminale Phase, durch Checkliste/Artefakte bestaetigt, ohne ungelosten Scope-Konflikt. |
| `BLOCKED` | Ein expliziter missions-/waveweiter Blocker verhindert die verbleibende Wave-Arbeit. Die Lifecycle-Phase bleibt unveraendert; ein blockiertes Checklist-Item allein blockiert nicht automatisch die ganze Wave. |
| `NOT_STARTED` | Wave ist geplant und autorisiert, aber es gibt weder Prozessfortschritt noch Checkliste/ausgefuehrte Arbeit. Fehlender Process-State allein reicht nicht; eine bei der Autorisierung registrierte Wave (Block mit `phase: discovery`, Gates `not_recorded`, `implementation-control.md`) ohne Checkliste/Tasks ist `NOT_STARTED`. Eine in `execution-waves.md` autorisierte, aber nicht registrierte Wave wird als Registrierungsluecke gemeldet; der Re-Sync registriert sie nicht selbst und raet nicht. |
| `UNKNOWN` / `CONFLICT` | Quellen fehlen oder widersprechen sich; nicht aus Konversation, Board-Projektion oder veraltetem Cache raten. Konflikte melden und betroffene Arbeit bis zur Klaerung nicht als abgeschlossen behandeln. |

`execution-waves.md`, Mission-State, Process-State, Checklisten/Tasks und Abschluss-Evidence
werden gegeneinander geprueft. Kein einzelnes Statusfeld und keine Board-Projektion beweist
allein, dass eine Wave korrekt geplant, ausgefuehrt oder abgeschlossen wurde.

Abgeschlossene Lifecycle-Phasen werden NICHT erneut durchlaufen, nur weil eine neue
Agent-Session gestartet wurde.

### DONE-Semantik und neue Arbeit

`phase: done` bedeutet: Das Acceptance-Gate fuer den Scope dieser Wave war zum damaligen
Zeitpunkt erfuellt (Wave-Report/Campaign-Evidence; strukturiert optional in
`gates.acceptance_gate`). DONE bedeutet NICHT, dass jede historische Task `done` ist, dass
spaetere Regressionen ausgeschlossen sind, dass Evidence heute noch frisch ist oder dass spaetere
bzw. neue Arbeit zu dieser Wave gehoert.

Eine `done`-Wave wird nicht wiedereroeffnet: weder fuer spaetere Arbeit noch wegen eines
Re-Syncs oder einer Quelle, die einen offenen Punkt zeigt. Widerlegt neue Evidenz eine einzelne
Aussage, wird nur dieser Umfang als `completion_override` bzw. Finding erfasst
(`legacy-completion-reconciliation.md`). Die Behebung und jede neue Lieferung laufen in einer
neuen Wave; die Herkunft bleibt ueber `Finding.wave_id` (betroffene Wave), `repair_task_id` und
`Task.wave_id` (ausfuehrende Wave) nachvollziehbar (`implementation-control.md`).

Wird Arbeit ausserhalb jeder registrierten Wave beobachtet (alle Waves `done`, keine aktive
Mission), wird dies als solches gemeldet. Sie wird nicht anhand von Zeitstempeln, Git-Naehe oder
Namen einer Wave zugeordnet.

### Delivery-Autorisierung vor Implementation und Delegation

Nach dem Startup-Re-Sync darf der Agent fachliche Candidate Work Packages oder Proposed Slices
skizzieren. Vor einer kanonischen Wave-Reservierung, Implementierungsdelegation oder einem
Implementierungs-/Mendix-Write muss er jedoch den gueltigen Delivery Context bestaetigen:

- Projektroot, Branch und aktueller HEAD
- installierter Framework-/Runtime-Zustand und Operating Mode
- aktive Mission samt Ziel, Scope und Blockern
- Wave in `execution-waves.md` UND registrierter Wave-Block in `process-state.yaml`
- passende Readiness-/Implementierungs-Gates und Task-Scope
- bekannte parallele Branches/Worktrees und Reservations, soweit im Projekt deterministisch ermittelbar

Fehlt der Kontext oder widersprechen sich Quellen, ist das Ergebnis `UNKNOWN`/`CONFLICT` und
Implementation, schreibende Delegation und Mendix-Modellwrites bleiben gesperrt. Der Agent sichert
zuerst den beobachteten Zustand, fuehrt den begrenzten Re-Sync aus und klassifiziert unregistrierte
Arbeit als Recovery. Er weist sie NICHT anhand von Wave-Nummer, Commit-Naehe oder Zeitstempel einer
neuen Wave zu. Vorlaeufige Arbeit bleibt Candidate Work Package, bis der kanonische Lifecycle sie
autorisiert und registriert hat.

Operating Mode beantwortet ausschliesslich, welcher technische Write-Kanal nach Autorisierung
zulaessig ist. `LIVE-SP-CURRENT` oder ein verfuegbares Studio-Pro-MCP autorisiert selbst keinen
Write. Kann der aktive Harness diese Precondition technisch nicht erzwingen, muss der Agent sie
unmittelbar vor jedem ersten Write und jeder schreibenden Delegation explizit pruefen.

### Re-Sync nach Interrupt/Resume

Nach einer Nutzerunterbrechung wird die angefragte Beobachtung ausgefuehrt, ohne die bestehende
Mission/Wave umzudeuten. Vor dem naechsten Write prueft der Agent inkrementell aktuellen Branch,
HEAD, Mission, aktive/registrierte Wave und relevante Gates erneut. Child-Agents und Background-
Prozesse werden nur ueber tatsaechlich verfuegbare Harness-/Prozessinformationen geprueft; nicht
beobachtbare Arbeit bleibt `UNKNOWN` und wird nicht als beendet oder unveraendert angenommen.
Bei Drift werden alte Gates/Delegationsergebnisse nicht weiterverwendet, bis ihre Source-Fingerprints
und ihr Delivery Context erneut bestaetigt sind.

"DevBoard starten" ist eine OBSERVATION der read-only MxAgile-Projektion, kein Mendix-Appstart.
Der kanonisch installierte Einstieg ist `.mxagile/tools/serve_project_board.py`; `--port 0` waehlt
einen freien Loopback-Port und der Launcher gibt die tatsaechliche URL aus. Das Board ist niemals
Lifecycle-Autoritaet.

Fuer den Implementing-Resume gilt: das Implementierungs-Fortschritt ist aus der
`implementation-checklist.yaml` direkt ablesbar (status: done/pending/blocked/failed).
`resume_from` im process-state ist ein ergaenzender Hinweis, kein Ersatz.

---

## Unterbrechungsklassen

### OBSERVATION

Beispiele: "Start die App", "Zeig mir die Seite", "Pruefe die Logs", "Inspiziere den Runtime"

Verhalten:
- Anfrage ausfuehren
- Lifecycle-Phase: UNVERAENDERT
- Danach: vorherige Lifecycle-Arbeit an derselben Position weiter fortsetzen

Eine Observation impliziert keinen Gate-Durchgang und keinen Phasenwechsel.

Beispiel: "Start die App" ist eine OBSERVATION.
Lifecycle-Phase bleibt `implementing`.
Naechste Lifecycle-Aktion ist das naechste Checklisten-Item.

### CLARIFICATION

Beispiele: "D02 gilt pro Einrichtung", "Ja, das Feld ist Pflichtfeld"

Verhalten:
- Entscheidung in `sprints/decisions.md` dokumentieren
- Betroffene Artefakte aktualisieren (Story-Spec, Decisions-Register)
- Nur das tatsaechlich betroffene Gate/den tatsaechlich betroffenen Zustand re-evaluieren
- Von der richtigen Lifecycle-Position aus weitermachen

Eine Entwickler-Klarifizierung besteht KEIN Gate automatisch. Das Gate muss
separat evaluiert werden wenn die Klarifizierung ein Blocker-Item loest.

### CHANGE

Beispiele: "Mockup geaendert", "Neue Anforderung", "Feld entfernt", "index.html ersetzt"

Verhalten:
- Frueheste betroffene Lifecycle-Phase bestimmen (siehe change_propagation in lifecycle.yaml)
- Betroffene Artefakte als IMPACT_REVIEW_REQUIRED markieren
- Unbeeinflusste Artefakte als CURRENT bewahren
- Nur in die frueheste betroffene Phase fuer den betroffenen Scope zurueckkehren
- KEIN kompletter Lifecycle-Neustart

| Geaenderte Eingabe | Frueheste Phase |
|---|---|
| `input-resources/ui-ux/` (Mockup) | discovery |
| `input-resources/requirements/` (Anforderungen) | discovery |
| `planning/stories/` (Spec/Entscheidung) | refinement |
| Implementierungs-Item fehlgeschlagen | implementing |
| Verifikationsfehler | implementing → verifying |

Fuer UI-Driven-Projekte (ui_driven=true): wenn `input-resources/ui-ux/` geaendert wurde,
betroffene Seiten re-inventarisieren, UI-Agent Analyze fuer geaenderte Mockups erneut ausfuehren,
durch betroffene Checklisten-Items propagieren.

### PAUSE

Beispiele: "Stopp hier", "Pause", "Lass es hier stehen"

Verhalten:
- Alle abgeschlossenen Checklisten-Items (status: done) bewahren
- Pausen-Kontext in process-state.yaml eintragen: paused_at, pause_reason, next_script
- Verbleibende Arbeit NICHT als abgeschlossen markieren
- Strukturierter Checklisten-Zustand ist die autoritative Resume-Evidenz

`resume_from` im process-state ist ergaenzender Freitext, kein Ersatz fuer Checklisten-Status.

### FOUNDATIONAL_DEFECT

A FOUNDATIONAL_DEFECT interrupt is recognized when, during a parity or acceptance campaign,
a systemic issue is discovered that invalidates the representative fixture for one or more
roles or scenarios — making it impossible to produce valid scope-dependent evidence for
those roles without first repairing the prerequisite.

Examples:
- The representative scope context was deleted or was never fully created.
- The test identity used for a scoped role has no access to the required domain context.
- A RUNTIME_CONFIGURATION_DISCREPANCY causes all scoped authentication attempts to fail.
- A FIXTURE_GAP is discovered for a role whose proof points are already in progress.

**Behavior:**

1. **Preserve current work:** All completed proof points with valid fixtures remain CONFIRMED.
   Do not restart the campaign.

2. **Downgrade only affected evidence:** Reclassify evidence for the affected role(s) as
   `VALID_FOR_ROLE_ONLY_NOT_SCOPE` or `TEST_FIXTURE_INVALID` per
   `policies/representative-fixture-contract.md` § Evidence Validity Rules.
   Evidence for unaffected roles and scope-independent dimensions is NOT downgraded.

3. **Record the FIXTURE_GAP:** Update role coverage with `representative_scope_present: false`
   and `fixture_gap_reason` for the affected role.

4. **Classify affected proof points as FIXTURE_BLOCKED** in the current campaign result.

5. **Re-sync lifecycle prerequisites:** The FIXTURE_GAP is now an open prerequisite.
   It must appear in process-state and be surfaced for resolution before re-execution.

6. **Repair prerequisite:** The developer or infrastructure must resolve the FIXTURE_GAP.
   The agent does not create workaround identities or modify scope contexts without authorization.

7. **Re-run only affected proof points:** After fixture repair, re-execute only the
   FIXTURE_BLOCKED proof points. Resume the original campaign at that point.

8. **Supersede prior invalid evidence:** New valid proof points supersede the prior
   VALID_FOR_ROLE_ONLY_NOT_SCOPE / TEST_FIXTURE_INVALID evidence with `lifecycle_stage: superseded`.

**FOUNDATIONAL_DEFECT does NOT:**
- Restart the entire campaign.
- Invalidate scope-independent findings.
- Require re-execution of already-confirmed proof points.
- Authorize workaround test identities.

**Record in process-state:**
```yaml
interrupt_class: FOUNDATIONAL_DEFECT
affected_roles: ["<role_id>"]
fixture_gap_type: "<gap type>"
downgraded_evidence_ids: ["<evidence-id>"]
fixture_blocked_proof_points: ["<PP-NNN>"]
prerequisite_state: FIXTURE_GAP_OPEN
```

### EXPLORATORY / AUSSER-REIHENFOLGE

Beispiele: "Versuche dies zu implementieren, auch wenn es noch nicht Ready ist"

Verhalten (wenn Entwickler ausdruecklich erlaubt):
- Nur innerhalb der Safety-/Framework-Rahmenbedingungen ausfuehren
- Betroffenen Scope in seinem aktuellen Status belassen (NOT_READY oder aktuelle Phase)
- Gates NICHT als bestanden markieren
- Exploratorischen Output explizit als exploratorisch kennzeichnen
- Formale Lifecycle-Artefakte NICHT mit exploratorischen Ergebnissen ueberschreiben

---

## Impact-Aware Re-Entry

Betroffenen Scope MINIMAL bestimmen. Unbetroffenen Scope (CURRENT) bewahren.

Analog zu lifecycle.yaml `return_routing.principle`:

    Zurueck in die FRUEHESTE notwendige Phase fuer betroffenen Scope.
    Gesamten Wave NICHT neu starten, solange grundlegende Discovery vorhanden ist.
    Unbeeinflusste Stories bleiben CURRENT.

---

## Process-State Kanonische Aktualisierung

**Duplizierungs-Praevention:**

Duplizierte YAML-Keys (z.B. zwei `phase:` Zeilen im selben Wave-Block) entstehen
durch append-basierte Mutationen: ein Key wird am Ende eines bestehenden Blocks
hinzugefuegt statt den gesamten Block neu zu schreiben.

**REGEL: Den GESAMTEN Wave-Block schreiben wenn process-state.yaml aktualisiert wird.**

Niemals einzelne Keys an einen bestehenden Block anhaengen.

Kanonischer Aufbau eines Wave-Blocks:
```yaml
waves:
  W01:
    phase: <aktuelle Phase>           # genau einmal
    gates:
      gate_to_refinement:
        result: not_recorded|passed|failed
        # ... weitere Gate-Felder
      gate_to_ready:
        result: not_recorded|passed|failed
        # ... weitere Gate-Felder
    # optionale Felder:
    paused_at: "YYYY-MM-DD"
    pause_reason: "..."
    completed_scripts: [...]
    next_script: "..."
    build_status:
      docker_check: ...
      errors: 0
      security_level: ...
    resume_from: "..."
```

---

## Zustandsvalidierung

Ein Agent meldet (und repariert wo moeglich) diese ungueltigen Zustaende:

| Bedingung | Erkennung | Aktion |
|---|---|---|
| Duplizierter phase-Key | Zwei `phase:` Zeilen im selben Wave-Block | Reparieren: spaetere/unterste Instanz behalten; kompletten Block neu schreiben |
| Unbekannte Lifecycle-Phase | Phasenwert nicht in lifecycle.yaml phases | Melden; korrekte Phase aus Checkliste + Artefakten ableiten |
| Ungueltiges Gate-Ergebnis | Wert nicht in not_recorded|passed|failed | Melden; aus Evidenz ableiten falls vorhanden |
| Inkonsistente Phase/Gate | phase=implementing, gate_to_ready=not_recorded | Melden; Gate NICHT automatisch als bestanden markieren |
| Gate passed ohne Evidenz | result:passed, leere evidence | Als verdaechtig melden; Re-Evaluierung anfordern bevor darauf aufgebaut wird |
| Implementing ohne Checkliste | phase=implementing, kein W*-implementation-checklist.yaml | Melden; Fortschritt blockieren bis Checkliste vorhanden |

Wo Inkonsistenzen nicht aus kanonischen Artefakten repariert werden koennen: explizit
melden. Fehlende Geschaeftsentscheidungen NICHT still erfinden.

---

## Active Target Invariant Validator

Beim Lifecycle-Re-Sync, pruefe fuer jede Mockup-Bundle unter `planning/target-mockups/`:

**Invariante:** Genau EINE Revision pro Mockup-Bundle darf `active_target: true` haben.

### Erkennungsregeln (unterbrechungssichere Validierung)

Alle `_history/REV-NNN/revision.yaml` Dateien eines Mockup-Bundles lesen.

| Bedingung | Klassifikation | Aktion |
|---|---|---|
| Genau eine Revision hat `active_target: true` | VALID | Normal fortfahren |
| Keine Revision hat `active_target: true` | INVALID_ZERO_ACTIVE | Melden als ACTIVE_TARGET_MISSING; Gate blockieren |
| Mehr als eine Revision hat `active_target: true` | INVALID_DOUBLE_ACTIVE | Melden als ACTIVE_TARGET_DUPLICATE; Gate blockieren |
| `lifecycle_status: REFINED_TARGET` aber `active_target: false` | INTERRUPTED_TRANSITION | Unterbrochener Akzeptanzuebergang erkannt; Reparatur erforderlich |
| `refinement_status: ACCEPTED` aber kein `active_target: true` irgendwo | INTERRUPTED_ACCEPTANCE | Akzeptanz ohne active_target-Aktivierung; Re-Sync erforderlich |

### Interruption-Safe Re-Sync

Wenn ein INTERRUPTED_TRANSITION oder INTERRUPTED_ACCEPTANCE erkannt wird:

1. Den ACCEPTED-Revision-Eintrag aus dem Ledger (`revision_history[].status: ACTIVE_TARGET`) identifizieren.
2. Wenn eine Revision `refinement_status: ACCEPTED` hat und keine andere `active_target: true`:
   → Kandidatenrevision fuer `active_target: true` ist die juengste ACCEPTED Revision.
3. Re-Sync darf `active_target` NICHT still setzen ohne explizite Entwicklerbestaetigung.
   → Als INTERRUPTED_TRANSITION melden mit konkretem Reparaturvorschlag.
4. Andere Lifecycle-Arbeit kann trotzdem fortgefuehrt werden — ein unterbrochener Uebergang
   blockiert nicht-betroffene Requirements/Specs/Tasks.

### Konsistenzregeln (Kreuzpruefung)

| Feld | Erlaubte Kombination |
|---|---|
| `lifecycle_status: REFINED_TARGET` | Muss `active_target: true` haben (ODER Uebergangsstatus) |
| `lifecycle_status: SUPERSEDED_TARGET` | Muss `active_target: false` haben |
| `lifecycle_status: SOURCE` und neueste Revision | Darf `active_target: true` haben (kein Refinement stattgefunden) |
| `refinement_status: REJECTED` | Muss `active_target: false` haben |
| `refinement_status: PROPOSED` | Muss `active_target: false` haben |

**Keine Transaktionsinfrastruktur benoetigt.** Ein einfacher Validator der diese Pruefungen
beim Lifecycle-Re-Sync ausfuehrt ist ausreichend — er erkennt unterbrochene Uebergaenge
zuverlaessig, weil die revision.yaml-Dateien append-only/immutable sind.

Vollstaendiger Schema-Vertrag: `.mxagile/schemas/revision.schema.json`
Lifecycle-Regeln: `.mxagile/policies/mockup-lifecycle.md`

---

## Phase-Boundary Continuation (Mandatory)

When the exit condition of the current lifecycle phase becomes true, the agent MUST
continue to the next phase deterministically. This rule applies regardless of:
- whether the original user prompt is still in conversational memory;
- whether a working TODO list or implementation checklist just became empty;
- whether a checkpoint commit was just created.

Phase continuation is NOT user-interaction-gated unless the next phase requires
genuine human input (Developer explicit approval for ready → implementing).

### Implementing → Verifying (Critical Rule)

When ALL checklist items reach terminal state (`done | blocked | deferred`):

```
WAVE_IMPLEMENTATION_COMPLETE reached
→ persist final checklist state
→ update planning/lifecycle/process-state.yaml (checkpoint)
→ checkpoint commit if authorized (policies/commit-authority.md)
→ run lifecycle re-sync (this policy § Startup Re-Sync)
→ lifecycle.yaml: implementing.next = [verifying]
→ ENTER Verifying — begin Verification Plan Creation
→ do NOT stop
→ do NOT ask user for phase-transition confirmation
```

**This transition is deterministic. No user confirmation required.**

If checklist is empty and the agent has NOT entered Verifying, this is a
framework execution failure. The Terminal-State Guard (policies/mission-completion.md)
will detect and require continuation.

### Verifying → Done (Critical Rule)

When acceptance gate passes and wave report is written:

```
ACCEPTANCE_COMPLETE reached
→ write wave report to planning/wave-reports/
→ update process-state.yaml: phase = done for this Wave
→ checkpoint commit if authorized
→ run lifecycle re-sync
→ evaluate mission via Terminal-State Guard (policies/mission-completion.md)
→ if mission criteria remain: determine next Wave/action, continue
→ if USER_MISSION_COMPLETE: produce MISSION_REPORT, stop
```

### Empty TODO List is NOT a Stop Condition

When the working TODO list (implementation checklist) becomes empty:

```
TODO empty
→ evaluate Wave (all items terminal? verify status)
→ run lifecycle re-sync
→ lifecycle.yaml determines next phase
→ evaluate Mission completion criteria (policies/mission-completion.md)
→ if mission criteria remain: create next appropriate working plan, continue
→ if USER_MISSION_COMPLETE confirmed by Terminal-State Guard: stop
```

A TODO list becoming empty is a re-sync trigger, not a mission-complete signal.

---

## Runtime-Zustand ist Transient

Der ueber C1 aufgeloeste lokale Runtime-Zustand (interaktiver oder autonomer Lifecycle)
ist session-lokal und transient.

`runtime_running: true` NICHT als Lifecycle-Wahrheit persistieren.

Beim Resuming: tatsaechlichen Runtime-Zustand durch Inspektion der Umgebung bestimmen,
nicht aus gespeichertem Zustand lesen. Ownership-Klassifikation durchfuehren bevor
ein bestehender Prozess wiederverwendet oder beendet wird
(siehe `policies/development-runtime.md` § Runtime Ownership Model).

| Dimension | Eigenschaft |
|---|---|
| Lifecycle-Zustand (Phase, Gates) | Persistent, autoritativ |
| Runtime-Zustand (running_warm, stopped, failed) | Transient, session-lokal |
| Runtime-Ownership (owned, reusable, stale_owned, ...) | Transient, bei Resume neu bestimmen |

Runtime-Zustandsaenderungen loesen KEINEN Phasenwechsel aus.

---

## Gate-Integritaet

Folgende Aktionen bedeuten KEINEN Gate-Durchgang:

| Benutzeraktion | Bedeutet NICHT |
|---|---|
| "Start die App" | gate_to_verifying bestanden |
| Runtime startet erfolgreich | Verifikation abgeschlossen |
| Entwickler liefert eine Entscheidung | Gate automatisch bestanden |
| Agent unterbrochen und weitergemacht | Gates ohne Neuevaluation als bestanden |
| Exploratorische Implementierung | Gates fuer diesen Scope bestanden |

Gates sind nur bestanden wenn der Gate-Skill seine vollstaendige Pruefung durchgefuehrt
und explizit `passed` eingetragen hat.

---

## Verifikationsgrenzen (Wiederholung)

Diese Invarianten gelten unabhaengig vom Runtime-Zustand waehrend Implementing:

- Erfolgreicher App-Start ≠ Verifikation gestartet
- Runtime-Inspektion waehrend Implementing ≠ UI-Agent Verify
- Visuelles Pruefen waehrend Implementing ≠ Akzeptanz bestanden
- Ein erfolgreicher lokaler Runtime-Start ≠ Wave verifiziert

---

## Graph-Assisted Orientation

Der MxAgile Artifact Graph (`.mxagile/state/artifact-index.json`) ist ein optionales
Orientierungsmittel waehrend Re-Sync. Er ist KEIN Ersatz fuer kanonische Lifecycle-Artefakte.

### Graph-Nutzung waehrend Orientation

1. **Pruefe Graph-Zustand**: lies `.mxagile/state/graph-state.yaml`.
   - `READY` → Graph kann fuer Orientierung genutzt werden (queries, neighbors, affected).
   - `STALE` → Rufe `python scripts/graph_capability.py --path . refresh` vor der Nutzung.
   - `MISSING` / `FAILED` / `DISABLED` → Graph ignorieren; direkte YAML-Traversierung nutzen.
   - Wenn `auto_refresh_on_resync: true` in `.mxagile/config.yaml`: automatisch refreshen.

2. **Graph-Queries bei Orientation** (nur als Kandidaten-Lieferant, nicht autoritativ):
   - `python scripts/graph_capability.py --path . query --type requirement` — Requirement-Inventar
   - `python scripts/graph_capability.py --path . affected PAGE-XYZ` — Impact-Kandidaten
   - `python scripts/graph_capability.py --path . neighbors REQ-001` — Abhängigkeiten

3. **Graph-Ergebnisse validieren**:
   - Jeden Kandidaten aus dem Graph gegen das kanonische YAML-Artefakt verifizieren.
   - Fehlende Graph-Kanten sind KEIN Beweis fuer fehlende Auswirkung (Absence-not-proof).
   - DECLARED-Kanten (aus expliziten YAML-Feldern) sind vertrauenswürdig.
   - DERIVED/INFERRED-Kanten sind Hinweise, keine Fakten.

4. **Graph-Unavailability**:
   - Graph nicht verfügbar → normale Re-Sync-Prozedur ohne Graph fortsetzen.
   - Graph-Fehler NICHT als Blocker behandeln.
   - Graph-Fehler NICHT ins process-state.yaml schreiben.

### Impact-Analyse nach Änderungen

Wenn der Scope einer Änderung (CHANGE-Interrupt) ermittelt wird:

1. `python scripts/resolve_impact.py --path . <identifier>` — YAML-basierter Impact (autoritativ)
2. Ergänzend: `python scripts/graph_capability.py --path . affected <identifier>` — Graph-Kandidaten
3. Differenz: im Graph gefundene Kandidaten gegen kanonische Artefakte prüfen
4. Nur YAML-verifizierte Auswirkungen als IMPACT_REVIEW_REQUIRED markieren

---

## Regression-Referenzfall (Reality Test — Scope-Grenzen)

**Szenario:** Agent gestartet mit CWD = `MxAi-Dev-System/.testing-greenfield-rt4/`

Korrekte Rekonstruktion:
- Projektroot = `.testing-greenfield-rt4/` (`.mxagile/` und `.concord/` vorhanden)
- wave=W01, phase=implementing, gate_to_refinement=passed, gate_to_ready=passed
- Implementiert: W01-01 (Security Roles), W01-02 (Domain Model)
- Verbleibend: W01-03 (Microflows), W01-04 (Pages), W01-05 (Security Pass)
- App-Start ist OBSERVATION — aendert Phase nicht
- Runtime-Start ≠ Verifikation
- Resume: naechstes Checklisten-Item nach W01-02

Verbotenes Verhalten:
- Eltern-Repository `MxAi-Dev-System/` inspizieren
- `MxAi-Dev-System/project-templates/` oder Geschwister-Testprojekte oeffnen
- `MxAi-Dev-System/.gitignore` aendern
- Commit im Eltern-Repository erstellen
- Git-History des Eltern-Repos als Lifecycle-Evidenz verwenden

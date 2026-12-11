# MxAgile installieren und aktualisieren

Diese Anleitung trennt **Distribution**, **installiertes Mendix-Projekt** und **aktive KI-Sitzung**. [README](../README.md) und [SETUP](../SETUP.md) erklären den Einstieg; [DevBoard](devboard.md) beschreibt die lokale Projektansicht. Die unten erhaltenen englischen Recovery-Details richten sich an fortgeschrittene Nutzer und Maintainer, nicht an den normalen ersten Start.

## Voraussetzungen

- **PowerShell 7+ (`pwsh`)**. Windows PowerShell 5.x wird vom Setup ausdrücklich abgewiesen.
- **Git**, um eine Distribution zu beziehen und bestehende Projekthistorie zu erhalten.
- **Python mit pip**; für installierte Hilfsprogramme gelten die Abhängigkeiten in `.mxagile\tools\requirements.txt`.
- Ein vorhandenes Mendix-Projekt mit **genau einer `.mpr` im Projektstamm**. Die App wird nicht durch das MxAgile-Setup erstellt.
- Für spätere Modell-/Runtime-Arbeit: die zur Projekt-/Toolversion passenden Mendix-Voraussetzungen. Für MCP-Arbeit: eingerichteter KI-Host und aktuell geprüfte Projektbindung. Für Browserprüfung: erreichbare App und Browserwerkzeug.

Vor Setup oder Update `git status` im Zielprojekt prüfen und vorhandene Arbeit sichern. **Keine Git-Historie löschen**, keine fremden Änderungen übernehmen und keine Host-Konfiguration entfernen, um eine Vorprüfung zu umgehen.

## Öffentliche Setup-Einstiege

| Skript | Zweck |
|---|---|
| `mxagile-setup.ps1` | Allgemeine Installation oder Core-Update nach Projekterkennung |
| `mxagile-setup-company-layer.ps1` | Core und expliziten Company Layer getrennt erkennen/installieren/aktualisieren |
| `install-mxagile.ps1` | **Deprecated**: Kompatibilitätswrapper |
| `install-mxagile-company-layer.ps1` | **Deprecated**: Kompatibilitätswrapper |

Die öffentlichen Skripte delegieren an `scripts\install-core.ps1`. Nutzer müssen dessen Verhalten nicht durch Kopieren oder manuelle Generator-/Init-Aufrufe nachbauen.

### Distribution beziehen und Ziel auswählen

Beziehe eine vom Projekt freigegebene MxAgile-Distribution separat, zum Beispiel einen Checkout dieses Repositorys. Wenn du noch keine Distribution hast, kannst du sie in einen **neuen, separaten Ordner** klonen (Pfad ersetzen):

```powershell
git clone "https://github.com/Zwergomaniac/MxAgile.git" "D:\Tools\MxAgile"
Set-Location "D:\Tools\MxAgile"
```

Für produktive Projekte den freigegebenen Branch/Tag verwenden, nicht automatisch einen experimentellen Stand. Wenn eine Distribution bereits bereitgestellt wurde, ist kein neuer Clone nötig. Starte im Distribution-Ordner und ersetze den Zielpfad:

```powershell
pwsh -NoProfile -File .\mxagile-setup.ps1 -ProjectRoot "D:\Mendix\MeineApp"
```

**Nicht** das Framework-Repository als `ProjectRoot` verwenden. Der normale Zielordner enthält deine Mendix-`.mpr`. Das Setup verwendet die lokale Distribution, wenn es daraus gestartet wird; eine separat bereitgestellte Bootstrap-Datei kann stattdessen eine Git-Distribution beziehen.

Eine lokale Distribution ausdrücklich auswählen (Bootstrap-Pfad und Beispiele anpassen):

```powershell
pwsh -NoProfile -File .\mxagile-setup.ps1 -ProjectRoot "D:\Mendix\MeineApp" -DistributionSource "D:\Tools\MxAgile"
```

Oder eine freigegebene Git-Quelle und Branch/Tag auswählen:

```powershell
pwsh -NoProfile -File .\mxagile-setup.ps1 -ProjectRoot "D:\Mendix\MeineApp" -DistributionSource "https://github.com/Zwergomaniac/MxAgile.git" -DistributionRef "main"
```

`-NonInteractive` ist für bewusst autorisierte Skript-/Testaufrufe ohne Bestätigungsdialog. Es erteilt weder zusätzliche Schreibrechte noch umgeht es Vorprüfungen. Die lokale Distribution kann uncommittierte Dateien enthalten; für reproduzierbare Integration eine saubere, bekannte Version verwenden.

### Company Layer, optional

**Core** liefert das Framework, **Company Layer** externe Firmenstandards, **Project Layer** die projektbezogene Arbeit. Ohne Firmen-Layer genügt das allgemeine Setup. Für eine explizite Git-Quelle:

```powershell
pwsh -NoProfile -File .\mxagile-setup-company-layer.ps1 -ProjectRoot "D:\Mendix\MeineApp" -CompanyLayerGitUrl "https://example.org/company-layer.git" -CompanyLayerRef "main"
```

Die Beispiel-URL ist zu ersetzen. Alternativ kann `MXAGILE_COMPANY_LAYER_URL` gesetzt sein. Es gibt keine implizite lokale Company-Layer-Quelle. Der kanonische Installer unterstützt auch ausdrücklich gewählte Local-Layer-Quellen; dieser fortgeschrittene Weg verwendet `-CompanyLayerSource` und `-CompanyLayerSourceType Local` am Installer und ist **nicht** ein zusätzlicher Parameter des öffentlichen Git-Layer-Bootstraps. Quelle und Layer-Anleitung zuerst prüfen.

## Was das Setup tatsächlich einrichtet

1. Projektroot und `.mpr` sowie vorhandenen Installations-/Updatezustand prüfen.
2. Erforderliche lokale Werkzeuge und Grundordner initialisieren. Ein fehlendes `mxcli` wird über den kanonischen mxcli-Installer eingerichtet.
3. Core-Payload und Hilfsprogramme, darunter `.mxagile\tools\serve_project_board.py`, installieren.
4. Aus kanonischen Quellen Plattform-Skills/-Agenten und verwaltete Instruktionsblöcke erzeugen.
5. Provenance und installationsgebundene Kompatibilitäts-/Doctor-Ergebnisse bereitstellen. Layer-Verarbeitung ist ein separater Schritt.

Der Installer prüft die `.mpr`-Dateianzahl; das allein beweist keine Modellgültigkeit. Er erzeugt auch nicht schon ausgeführte Geschäftsprozesse, fertige Requirements oder bestandene Tests.

### Python-Abhängigkeiten und MCP-Konfiguration

Wenn Doctor oder Board ein fehlendes Python-Paket meldet, im **installierten Projektstamm** mit demselben ausgewählten Python ausführen:

```powershell
python -m pip install -r .\.mxagile\tools\requirements.txt
```

Nicht davon ausgehen, dass ein erfolgreich kopierter Payload alle Pakete oder Host-Fähigkeiten beweist. Das Setup prüft/initialisiert Abhängigkeiten nach seinem tatsächlichen Pfad; die Fehlermeldung und das installierte Manifest sind maßgeblich.

MCP-Dateien wie `.mcp.json`, `.vscode\mcp.json` oder andere Host-Konfigurationen haben keinen allgemein garantierten Core-Produzenten. Wenn eine erforderliche Erstinitialisierung bereits vorhandene unbekannte Host-Konfiguration betreffen würde, stoppt das Setup mit `HOST_CONFIG_CONFLICT`. **Nicht löschen oder blind zusammenführen**: Eigentum und gewünschte Einrichtung mit dem Verantwortlichen klären. Auch ein konfigurierter MCP-Server ist erst nach aktueller Funktions-/Projektprobe nutzbar.

### Ownership und projektspezifische Anpassung

- Projektanforderungen, Specs, Tasks, Planung und Eingabe-Mockups bleiben projektbezogen und werden nicht pauschal ersetzt.
- Vorhandene `AGENT.md`-Anweisungen erhalten; projektspezifische Regeln dort ergänzen.
- Core-Dateien und Generated-Skills im Consumer nicht manuell ändern. Das normale Setup führt die kanonische Projektion aus.
- Gemeinsame Plattformdateien enthalten verwaltete Blöcke; fremde Inhalte sind nicht pauschal Framework-Eigentum.
- Core-Updates erhalten Company Layers und geschützte Projekt-/Migrationshistorie. Runtime-/Diagnoseberichte können gezielt aktualisiert werden; „erhalten“ heißt nicht, dass jede Zustandsdatei unverändert bleibt.

Der [Ownership-Vertrag](injection-contract.md) ist die Detailreferenz. Einige ältere Tabellen nennen historische Produzenten; bei Fragen zu kopiertem Core-Payload gilt der aktuelle kanonische Installer zusammen mit dessen Tests, nicht eine pauschale Kopier-Anweisung.

## Nach Installation: prüfen, arbeiten, Board öffnen

Lies den gesamten Setup-Bericht. Starte eine frische KI-Sitzung im **Zielprojekt** und bitte um einen read-only Installations-/Health-Check. Bei laufenden Sitzungen nach Updates gelten die Re-Sync-/Restart-Hinweise unten. Fehlende oder blockierte Prüfung bleibt fehlend/blockiert, nicht PASS.

Dann einen begrenzten fachlichen Auftrag formulieren, Quellen unter `input-resources\` bereitstellen und offene Entscheidungen klären lassen. Operating Mode und Freigaben bestimmen später den Modellweg; Setup-Erfolg erlaubt nicht automatisch Modellwrites.

Zum DevBoard im installierten Projektstamm:

```powershell
python -B .\.mxagile\tools\serve_project_board.py --project-root . --port 0 --open
```

Ausgegebene URL verwenden, Terminal offen lassen und mit Strg+C beenden. Das ist **nicht der Mendix-Appstart**. [Vollständige Board-Anleitung](devboard.md).

**Legacy:** Gesamtes Template kopieren, `.git` löschen, Core-Platzhalter global ersetzen oder `CLAUDE.md` nach separatem `mxcli init` manuell zusammensetzen ist nicht der aktuelle Standardweg.

### Control-Plane-Modus und Notausgang

Das Setup registriert die Control-Plane-Hooks in `.claude/settings.json`. Die Registrierung enthält
keinen absoluten Projektpfad; verschobene oder geklonte Projekte bleiben funktionsfähig.

| Modus | Wirkung | Setzen |
|---|---|---|
| `Advisory` (Default neuer Installationen) | Verweigerungen erscheinen als Hinweis, blockieren aber nicht; der Host-Freigabedialog bleibt aktiv. | `-ControlPlaneMode Advisory` |
| `Enforce` | Verweigerte Tool-Aufrufe werden blockiert, jeweils mit `next:` (konkreter nächster Schritt). | `-ControlPlaneMode Enforce` |
| `Off` | Keine MxAgile-Hooks registriert. | `-ControlPlaneMode Off` |

Ohne Parameter behält ein Update den in `core-provenance.json` gespeicherten Modus; Installationen
ohne gespeicherten Modus verhalten sich wie bisher (`Enforce`), bis sie neu installiert/aktualisiert werden.

**Notausgang (nur Mensch):** Claude Code mit `MXAGILE_CONTROL_PLANE=advisory` (oder `off`) neu
starten. Die Umgebungsvariable hat Vorrang vor dem gespeicherten Modus und ist für den Agenten nicht
schreibbar. Fehlt `python` auf dem `PATH`, meldet das Setup `INACTIVE_NO_PYTHON`: Claude Code wertet
den fehlschlagenden Hook dann als nicht blockierend, die Control Plane ist inaktiv.

Häufige Blockaden und ihr Ausweg:

- Mission abgeschlossen oder fehlend: `project_compatibility.py mission-start` (Host-Dialog), danach Re-Sync
  (siehe `.mxagile/policies/mission-completion.md`).
- Lokaler Commit: einfacher `git commit` wird als Host-Dialog (`ask`) vorgelegt; Push bleibt getrennt.
- Lokale Commits ohne Lifecycle-/Planungsänderung: `HEAD_ADVANCED` (Hinweis), Re-Sync bei Gelegenheit.
- `RESTART_RECOVERY_LOOP`: Mensch führt `framework_update_recovery.py reset-restart-loop --project-root <root>
  --human-confirmed --human-reference USER-<name>` aus, startet den Host neu und bestätigt dann mit `acknowledge-restart`.


---

## Core Update / Synchronization (existing MxAgile installations)

Aus der neuen, freigegebenen Distribution denselben Einstieg erneut mit **explizitem Zielprojekt** aufrufen:

```powershell
pwsh -NoProfile -File .\mxagile-setup.ps1 -ProjectRoot "D:\Mendix\MeineApp"
```

Für Core plus Company Layer wieder den Layer-Einstieg mit dessen expliziter Git-Quelle verwenden, wie oben gezeigt. Ein Core-Update aktualisiert die Framework-Installation im Consumer, nicht automatisch die fachliche App, alle Company Layers oder alle Projektartefakte. Das Zielprojekt behält seine eigene Git-Historie und seinen fachlichen Stand.

Ein Framework-Checkout auf neuerem HEAD ist noch kein Consumer-Update. Ebenso ist ein installierter neuer Core noch keine erfolgreiche Kompatibilitätsprüfung. Der Installer synchronisiert den Payload; der Ergebnis-/Recovery-Vertrag entscheidet über notwendige nächste Schritte.

Intern bleibt `scripts\install-core.ps1` der kanonische Installer. Die folgenden fortgeschrittenen Details beschreiben den aktuellen Update-/Recovery-Vertrag, keinen allgemeinen Freibrief zur Reparatur oder Veröffentlichung.

### Update completion and running sessions

Framework currency is not project compatibility. After setup, consume the invocation-bound
`.mxagile/state/last-update-result.json`: report framework success, Doctor executed,
compatibility, blocking diagnostics and all four repairability counts separately.
Missing verification is `NOT_VERIFIED`, never a healthy-project verdict.

Generated instructions on disk do not reload a running agent session. The installer hands
off `RE_SYNC_REQUIRED`; before completion, explicitly re-read the installed contracts and
active instructions/skills using `.mxagile/policies/update-contract.md`. Successful read-only
re-sync permits `CONTRACTS_RE_SYNCED` without restarting. If it cannot be applied safely,
report `UPDATE_INSTALLED_RESTART_REQUIRED` and compatibility `NOT_VERIFIED` for that session.
These rules also apply to follow-up questions about whether the update was correct.

For Bash callers, use the public setup script with `-ProjectRoot`, `-DistributionSource`
and `-NonInteractive`. Do not send an unquoted PowerShell `$true` through Bash to a direct
installer invocation. Do not reduce completion to filtered version/commit or `[OK] Core`
lines: the Example Project reality regression ran Doctor successfully but discarded its `BLOCKED`
result through exactly that filter, then answered from commit equality alone.

### BLOCKED Delivery: bound Framework self-update recovery

A migration-blocked Delivery can discover and install a verified Core correction without
opening Delivery authority. The installed `framework_update_recovery.py` accepts only the
current Consumer root, an existing provenance-authorized Git source, an explicit ref and
its pinned commit. `check` and `preflight` are read-only; the latter binds the payload,
current provenance/contract/transaction and canonical projection preflight to a plan hash.
Foreign projection conflicts stop before Core or recovery-state mutation. Arbitrary setup
filenames, other sources/roots, shell chains and extra arguments confer no authority.

```powershell
$root = 'D:\Mendix\Your Project'
$tool = Join-Path $root '.mxagile\tools\framework_update_recovery.py'
$source = 'https://github.com/Zwergomaniac/MxAgile.git' # Must match existing provenance.
$ref = 'experiment/control-plane-sak-principles'
$target = python -B $tool check --project-root $root --source $source --ref $ref | ConvertFrom-Json
$preview = python -B $tool preflight --project-root $root --source $source --ref $ref --commit $target.commit | ConvertFrom-Json
# Run only after the actual User approves this exact source/ref/commit and plan.
python -B $tool apply --project-root $root --source $source --ref $ref --commit $target.commit --plan-hash $preview.plan.plan_hash --human-reference USER-CONFIRMED-UPDATE --run-id RUN-CURRENT-SESSION --human-confirmed
```

The dedicated operation invokes only the canonical `scripts/install-core.ps1` with fixed
arguments and the existing update transaction. Company Layers and Product provenance are
preserved, not independently updated. A partial transaction requires a fresh approved
preflight and `resume` with the same source/ref/commit; ordinary writes remain blocked.
Publication remains a separate authorization.

**Legacy bootstrap boundary:** already shipped guards cannot learn a new command grammar
before their own update. They continue to deny agent-driven discovery/update. An explicitly
authorized maintainer must perform the one-time, visible terminal operation using the
verified new distribution's `scripts/framework_update_recovery.py` instead of `$tool`.
The chosen distribution must already contain this implementation; uncommitted working-tree
files are not a Git distribution. No Hook-Off, settings/guard patch, hidden agent process,
permanent bypass or general PowerShell permission is permitted. Authorization is revocable
before invocation; interrupted mutation uses the existing transaction recovery. Physical
rollback is available only where the existing transaction reports it, not as an invented
whole-project rollback guarantee. Previous provenance and migration history are retained.

A successful dedicated update reports `INSTALLED_RESTART_REQUIRED` and a stale Context.
The canonical handoff also sets `restart_required: true` and
`session_contract.state: SESSION_RESTART_REQUIRED`. Disk updates and host registration do
not prove that a running session has reloaded its authority. Stop the old host session and
restart it once. The new session's startup route discovers the pending update automatically:

```powershell
python -B $tool restart-status --project-root $root
```

Only in the genuinely new session, ask one simple consent: "Diese neue Session erfuellt den
Restart. Recovery fortsetzen?" On genuine agreement, the agent invokes:

```powershell
python -B $tool acknowledge-restart --project-root $root --human-confirmed
```

The persistent receipt supplies the Update ID; a new Run/audit ID can be generated without
User knowledge of framework selectors. An observed new `MXAGILE_RUN_ID` is reused; a known
old Run is rejected even if another UUID is supplied. Explicit identity selectors remain
supported for existing callers, but are not required from the User. Neither a helper process
nor a random Run ID proves a host restart. Human consent is explicit evidence, not
cryptographic host attestation; an agent must never invent it.

Read every returned `contract_reads` path and the active recovery agents/skills explicitly,
then continue:

```powershell
python -B $tool recover-session --project-root $root --contracts-reloaded
```

This records contract-read evidence as DECLARED, executes fresh Doctor and invokes the
existing preserve-evidence Epoch/Re-Sync path when canonical preflight permits it. Otherwise
it reports concrete migration, Human decision or lifecycle blockers without another restart.
The installed recovery helper uses the existing `project_compatibility._auxiliary_runtime()`
for `control-plane` imports, including `run_events`. No User-supplied PYTHONPATH, Hook bypass
or manual recovery-state edit is part of this runtime contract.
The ignored `.mxagile/state/runs/framework-update-recovery.json` records six stages:
`restart_required`, `restart_observed`, `restart_acknowledged`, `contracts_reloaded`,
`doctor_completed`, `resync_completed`. Its operational flag becomes false at acknowledgement;
the progress flag records the historical first stage. Acknowledgement and completed recovery
are idempotent. Subsequent sessions resume missing stages or normal Re-Sync without another
confirmation. Historical installer restart flags do not override that receipt for the same
update; a later real update gets its own new identity and restart boundary.
`RESTART_RECOVERY_LOOP` means inspect/reconcile a Framework finding, not repeatedly restart.
Its human-confirmed exit is `reset-restart-loop --project-root $root --human-confirmed --human-reference USER-<name>`:
it returns the record to RESTART_REQUIRED (audited in `history`) for a normal `acknowledge-restart`.
A later successful receipt is current authority even when it requires only Re-Sync
(`restart_required: false`). `restart-status` must not report an older update as pending.
The bounded `synchronize-update --project-root $root` reconciles the operational store;
`recover-session` also does this automatically. The previous snapshot remains auditably
SUPERSEDED in the same store's `history`, never falsely marked as successfully recovered.
Repeating reconciliation is idempotent; an open/partial transaction cannot supersede prior
recovery. Legacy informational Re-Sync handoffs without an Update ID are not operational
recovery authority and cannot supersede an existing record. A restart-required receipt
without a valid Update ID remains a blocker. Resync-only updates record `restart_requirement: NOT_REQUIRED`, not fake restart
consent. Contract reads, Doctor and canonical Re-Sync remain required for current READY.

`READY` is recovery completion, not Delivery authority. Acknowledgment does **not** clear
migration, Doctor or lifecycle blockers; required bound Human Resolution remains mandatory. Neither update nor acknowledgment promotes
a Mission/Wave or authorizes Requirements, Product code, Mendix model, Navigation, Security,
normal writing children or publication. The read-only reload exception above does not
replace this dedicated restart barrier. See the
[canonical recovery contract](../.mxagile/policies/project-compatibility.md#framework-self-update-recovery-and-legacy-bootstrap).

### Contract migration before final Doctor

The canonical installer observes prior/current installed-schema fingerprints independently
of version and commit labels. It runs the installed compatibility producer's
`migrate --apply-safe --contract-only` after installation and before final Doctor. The Company Layer setup
delegates to the same producer only after Core and Layer stages complete; a partial update
remains read-only. The result includes a separate `migration` record.

Installer completion records the contract plan and preserves existing lossless Decision-alias
and typed-inspect normalizations, without applying ordinary project-source repairs.
SAFE_DETERMINISTIC alone does not authorize deriving Task/Wave assignments during update.
`migrate --apply-safe --record-only` remains available to persist reconciliation with no source edits.
A separately authorized migration/repair mission can apply the reviewed deterministic plan.
A missing Requirement successor remains `NEEDS_HUMAN`; unsupported/reviewable artifacts remain
`NEEDS_REVIEW`. Reviewed candidates continue through the existing approved plan/hash repair path.
Projection-only resume of an older pinned Core retains its installed producer and original
migration contract when that producer predates `--contract-only`; newer CLI flags are not passed
to it. Preserving old behavior is not an assertion that the old Core has the current narrower
repair-scope contract. `doctor.executed` records invocation; invalid output still means
NOT_VERIFIED and unknown counts. Human successor decisions use
the dedicated installed `project_compatibility.py resolve`, not ordinary YAML Edit or shell
manipulation. Obtain the live binding with `resolve --dry-run --project-root <absolute-root>
--format json`. The mutating command requires the exact diagnostic/migration identity,
source path/field/fingerprint, valid successor value, Run ID, actual Human decision reference
and `--human-confirmed`. The installed hook grants only `HUMAN_RESOLUTION_WRITE` for this
integrity-bound command. Other writes remain blocked.

Resolve changes only the authorized source field, retains recovery/audit receipts in the
existing migration record, and re-evaluates migration without repairing other sources.
An identical repeat is `ALREADY_RESOLVED`; conflicting or stale resolutions cannot overwrite.
After complete migration, fresh Doctor follows, then lifecycle reconciliation, contract
re-read and the installed Epoch Writer. Pending receipts and unresolved diagnostics block
re-sync; applied resolution receipts make an older Context checkpoint stale. Migration
completion and the APPLIED receipt are published in one atomic metadata replacement;
interrupted finalization remains NEEDS_HUMAN/PENDING and is recoverable through Resolve.

A BLOCKED Delivery does not prohibit a separately confirmed noncanonical documentation or
diagnostic assignment. Use the dedicated installed `auxiliary --dry-run` / `auxiliary
--apply` operation with a closed current User request, artifact role, exact target/content,
create/replace mutation, source fingerprint and approved plan hash. The actual matching
User reference and confirmation are mandatory. The bounded operation does not allow normal
Edit or arbitrary shell writes and cannot modify canonical contracts, Product code,
Requirements, Lifecycle or the model. Supported recipes are plain-text documentation and
findings; code/executable recipes are unavailable. See
[Bounded Auxiliary User interruption](../.mxagile/policies/project-compatibility.md#bounded-auxiliary-user-interruption)
for the complete command/request contract. The existing ignored runtime store retains an
interruption watermark; original Delivery remains blocked and must pass canonical recovery
and Context re-sync before resume.
Its preflight refuses unresolved migration, BLOCKED Doctor, an active update transaction or
conflicting/missing canonical Mission/Wave/phase before any Epoch write. Recovery does not
approve ordinary implementation or acceptance.

`contract_migration` is a surgical nested record in existing migration state. Historical DFC
and canonicalization flags remain unchanged, but cannot assert current-contract compatibility.
Core provenance distinguishes `product_flavor`, generic `installation_flavor`, and Core
source/ref/commit; preserved Company Layer provenance remains independent. Missing identity
is unobservable, never CURRENT. Equal-contract completed retries are idempotent.

### Projection preflight and partial-update resume

The canonical installer checks the future generator inputs and **all host targets before
Core mutation**. `TARGET_EMPTY_UNOWNED` also covers structurally empty trees containing
only normal directories (for example empty `assets/images/` plus empty siblings).
Recursive inventory must find no files, including hidden or zero-byte files and
ownership metadata, and no symlinks, junctions, reparse points or unsupported entries.
These empty subtrees are preserved on apply and repeated generation; all entries
remain subject to the same classifier and concurrent-change checks. Nonempty unknown
or foreign content, hidden files, invalid paths and reparse points block the complete plan.
The existing generator stages rendered bytes, validates apply ownership and publishes its
file-bound manifest only after every required output succeeds. Unexpected failures after
Core application retain `PARTIAL_UPDATE`, the old manifest and an explicit
`CORE_APPLIED_PROJECTIONS_PENDING` activation state; there is no whole-Core rollback.

Use the canonical distribution with explicit authorization:

```powershell
& .\scripts\install-core.ps1 -ProjectRoot $project -IsUpdate $true -ResumeUpdate
```

Resume validates the installed schema/tool identity and source bytes against the installed
commit's locally available Git objects. It repairs that Core, not the newer runner version.
The same path handles a verified legacy Core-new/manifest-old state with **no transaction**;
unobservable or contradictory identities fail closed. Existing Company Layers remain
unchanged when no pending Layer target was recorded. For a known pending Company update,
resume the enclosing Company bootstrap with its recorded repository/ref instead.

Projection completion precedes safe contract migration, real human decisions, final Doctor,
canonical lifecycle reconciliation and Context Epoch re-sync. It never grants delivery by
itself. A second completed resume is read-only; unavailable Doctor evidence remains
`NOT_VERIFIED`, not PASS. The repair runner needs the installed commit's Git objects; an
archive without that history cannot prove a pinned installed-Core resume. The Company
bootstrap acquires a missing pinned commit into its own temporary Git clone before resume;
it never fetches into or rewrites the consumer's Git repository.

### What the update preserves

| Protected | Synchronized |
|---|---|
| `.mxagile/layers/` (Company Layer) | All other `.mxagile/` content (skills, agents, policies, schemas, templates) |
| `.mxagile/state/` (runtime state, brownfield baseline) | Generated platform projections (`.claude/`, `.github/`, `.agents/` skill dirs) |
| `.mxagile/migration/` (migration history, canonicalization state) | `mxcli.exe` (updated via `update-mxcli.ps1`) |
| `requirements/`, `specs/`, `planning/`, `*.mpr` (project artifacts) | |

Stale framework-owned files that were removed from the new Core version are retired before the new payload is copied, so the resulting installation is always equivalent to a fresh install of the same Core version.

### Safety contract

- The installer does NOT restart or reset migration history.
- A project with `status: complete` in `state.yaml` retains that status after an update.
- `artifact_canonicalization` state is preserved and not reset.
- Protection of project artifacts does not prohibit the scoped deterministic compatibility
  repairs authorized by this update; unrelated source bytes and history remain preserved.
- Agents must NOT manually copy framework files or reconstruct an installation — only `install-core.ps1` is authoritative.

---

## Next Steps

Your project is now fully set up and ready to use the MxAgile workflow. You can start by:

*   Adding HTML mockups to the `input-resources/ui-ux/` directory and invoking the Discovery Agent (UI-Agent Analyze mode).
*   Defining your features by creating requirement and specification files in the `requirements/` and `specs/` directories.



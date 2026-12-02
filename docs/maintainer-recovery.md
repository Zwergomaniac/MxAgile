# External maintainer retirement

`scripts/maintainer_recovery.py` is an external, source- and runtime-bound public
entry. It consumes genuine external operator decisions; it does not establish a
maintenance HOLD, mint approval, repair a product, or authorize publication.
Installed original Core, tools, projections, proposal, plan, context and preimages
remain unchanged. The sole terminal result is audited `NONPASS_RETIRED`, with
repair `FAILED` and capability `STALE`.

## Separate evidence classes

Existing `inspect`, `retire`, `retire --resume` and `status` use request v1 and the
existing original live-host/positive Windows-handle-exit contract. An absent
initial host is not made eligible by the new commands. An existing witnessed
operation can resume only against its original request, journal and Packet/ACK.

`orphan-inspect`, `orphan-retire`, `orphan-retire --resume` and `orphan-status`
use request v2, evidence class `CURRENT_OPERATOR_HELD_QUIESCENCE_V1`, and a separate
internal window seal. Cross-class actions, requests, windows and witnesses deny.
Both classes share the canonical journal/archive layout and reject a second
initial retirement of the same original repair operation.

Orphan evidence deliberately retains historical host and descendant exits as
`UNKNOWN`. Current process-handle exits never prove a historical exit. No new
host substitutes for the original host; no PID-reuse interpretation, historical
kernel reconstruction, global OS lock or generic writer exemption is introduced.

## External history and current scope

Orphan inspect additionally requires `--history-file`, `--history-sha256`,
`--scope-file` and `--scope-sha256`; `--host-pid` is forbidden. These external
single-file JSON inputs and their exact bytes are bound into the request. They
must not be inside the project or alias Packet/ACK destinations.

History has exactly `root`, `original_run_id`, `pid`, `host_exit` and
`descendant_exit`. Root/run identify the preserved original operation, PID is the
historical PID, and both exit values must be `UNKNOWN`. This input is a reviewed
external historical binding, not a reconstructed exit proof. Existing richer
original run/audit records are preserved, not replaced by this classification.

Scope has exactly `root`, `original_run_id`, `operator`, `launch_paths` and
`process_names`. Operator is the actual Windows actor. Launch paths are nonempty
canonical absolute paths identifying controlled relevant launch/write routes;
process names are nonempty lowercase executable names, such as `python.exe`.
The external operator must review completeness for the actual project, including
original application/callbacks, editors, watchers, queues, automation, terminals
and other actors capable of writing the scope. Lists cannot assert universal OS
coverage or establish control merely by existing.

The current CIM census conservatively includes command lines matching the root,
public entry or inventory launch paths, all configured executable names, and
currently observed descendants of those matches. It does **not** use the missing
historical PID as a descendant anchor. The exact current helper and its own
manifested, synchronously exited/reaped census runtime are control roles, not
arbitrary caller/name exemptions. A currently present historical PID denies
without interpreting its identity. Inaccessible Python processes, configured
names or scoped descendants deny unless an already held creation-bound handle
positively proves that same observed instance exited.

Inspect binds every observed current writer's PID, parent, creation FILETIME,
canonical image, image hash and command hash. Initial retirement reacquires and
holds those exact identities, rechecks the complete current set, and asks the
external operator to close only genuinely authorized current writers. It requires
positive Windows handle exits and fresh empty scoped census before transition.
New, live, unknown or unbound writers deny. An initially empty inventory of
observed writers is permitted only under the separately genuine operator HOLD;
it is not a historical exit or exclusion proof.

## Actual human boundary and safe continuation

The operator must actually and continuously control new relevant admissions for
the exact request/actor/scope, from initial closure through crash, resume and
verified safe completion. A JSON flag, SID match, empty census or cooperative
mutex does not establish that HOLD. The independently reviewed external caller
is responsible for genuine human-decision provenance, controlled launch routes,
creation-bound closure/reaping of its own processes, and loss-of-HOLD handling.
The helper consumes the existing exact decision/approval protocol; absent,
expired, changed, wrong-action or wrong-actor evidence denies. No agent-generated
approval is an acceptable substitute for the actual external decision.

Initial approval action is `orphan-retire`; separate resume approval action is
`orphan-resume`. Request, nonce, actor, caller reference, original run, source,
scope and capture destinations remain bound. A fresh read-only inspect can precede
a human decision but grants no execution authority.

The public child emits the actual request/challenge/window Packet. Only the
verified external caller persists its exact bytes and ACK exclusively with fsync
and readback, returning the descriptor to that same child's stdin. This precedes
actual `PREPARED`. The shared transport action remains `retire-window-capture`;
request hash and typed window bind its evidence class. Missing, partial, altered
or foreign capture denies before preparation or continuation.

After a crash, keep the real HOLD; never automatically restart, re-inspect or
convert the operation. Resume requires the actual current journal SHA, separate
genuine external resume decision, same request/caller, original Packet/ACK and
fresh scoped checks. An interrupted HOLD cannot be healed by a new boolean
approval under this contract. Incompatible intermediate stores remain denied.
There is no general multi-store power-loss guarantee.

Orphan terminal, capability audit, retirement event, journal and read-only status
retain the new evidence class and historical `UNKNOWN` values. Failure reason is
`REPAIR_LEGACY_ORPHAN_RETIRED`. Original active/receipt/capability and audit bytes
are immutably archived; audit prefixes and five preimages remain unchanged.
COMMITTED status is repeatable without mutation and is not product PASS.

## Verification and distribution boundary

Mocked operator/window tests prove local store, grammar and denial behavior only.
A real current-process handle test does not establish human HOLD or a complete
public orphan acceptance. A real public fixture composite additionally needs
exact source/manifest adoption, genuine current request-bound operator approval,
external Packet/ACK, an actual PREPARED crash, and separate genuine resume.

Local source implementation and test evidence are not publication, consumer
source adoption, real project execution, release or product approval. Those
remain separate decisions; installed provenance must never be relabeled to make
a new entry appear eligible.

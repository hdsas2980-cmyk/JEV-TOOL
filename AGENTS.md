# JEV Repository Operating Rules

This file is the mandatory working agreement for future automated or human maintenance.

## Authority and scope

- The authoritative source worktree is `E:\jev狗头军师\Jev-workspace`.
- Packaged candidates, assistant folders, `backend\dist`, `backend\release-store`, and `artifacts` are outputs or evidence, not source authority.
- JEV is a Python/FastAPI service with a Web frontend and a Windows WPF launcher. Do not introduce a Java backend or a second business-runtime implementation.
- Preserve the Python service boundary so Linux can run the service without the Windows launcher.

## Product architecture

- `Jev.Launcher.exe` is the only user-facing Windows entry point.
- `Runtime\jev-runtime.exe` is the internal Python service component. It must not become a second user entry.
- Closing the main window means hide to tray. Choosing **Exit JEV** must stop the owned Runtime first; if stop cannot be confirmed, the launcher must refuse to pretend it exited.
- The launcher and Runtime remain separate processes. The launcher owns the Windows lifecycle; business logic remains in Python.
- Gateway Service is isolated by menu, route, module, storage namespace, and failure boundary. A gateway failure must not prevent other JEV modules from starting.

## UI and interaction

- UI/UX quality is a first-release requirement, not a later polish task.
- Prefer dense, content-first layouts consistent with the existing JEV shell. Avoid demo copy, AI-flavored explanatory text, oversized whitespace, and redundant descriptions.
- Every drill-in page or record detail must have a visible and tested return path. Scan sibling pages whenever one navigation defect is found.
- Passwords and API keys use a label above an input and an explicit show/hide control inside or beside the input.
- Launcher owns host-level configuration (host, port, deployment/login, admin password, API key, storage connection and backup policy) in `jev.env`. Web owns module configuration (attendance, collection, OCR, gateway, integration tasks) in the unified core database. Do not expose duplicate editable owners. Migrate legacy module env values once without overwriting database settings; retain rollback evidence.
- Installed startup is local-first and must not wait for the network. First installation downloads components; subsequent updates require an explicit action.
- End-user installs retain one current program and at most one rollback program, with independent persistent data. The developer release/object store is not the user installation layout. Migrate existing installs only after backup, identity verification and successful health checks.
- Task editing and task publication are separate actions. Repeated saves must not create published versions.
- Manual-review/idempotency locks must be visible, explainable, and operable through an authorized reset or explicit ignore policy; operators must not need a code edit to recover.

## Data and integrations

- Core durable state uses `sqlite.db`; cache or re-creatable acquisition state uses `cache.db`.
- SQLite, SQL Server, and MySQL use the unified driver/connection layer. A module must not add a private driver stack unless an approved incompatibility is documented.
- Preserve task configuration during UI-only or packaging builds by using `-PreserveTaskConfiguration` and compare snapshots before and after candidate switching.
- Treat parent/child master-data fields as part of the business contract. When fixing one hierarchical mapping, audit equivalent tasks.
- Do not infer that metadata discovery proves real Save/Submit/Audit behavior.
- Never re-dispatch a command whose target state is unknown. Recovery must query the original command and expose manual review.

## Releases, cleanup, and rollback

- Candidate directories are disposable delivery outputs. Keep only named stage checkpoints in `backend\dist`.
- `backend\release-store` is the deduplicated historical store; do not replace it with repeated full copies and do not delete it as build cache.
- Use `scripts\cleanup-release-workspace.ps1` for candidate/cache cleanup. It must run as a dry run first, reject live workspace processes and reparse points, and verify the retained set after deletion.
- Never use `git reset --hard`, `git clean`, or broad recursive deletion to solve a dirty worktree.
- Never delete runtime databases, `jev.env`, evidence, or a running candidate during cleanup.
- A rollback node must record the Git commit/tag, package release, source package, release-store content hash, test counts, preserved data counts, and open business-acceptance boundaries.

## Validation and completion claims

- Automated tests, package hashes, candidate health, and browser review are separate gates.
- Real NX -> JEV -> Kingdee Save/Submit/Audit acceptance is a business gate and must be reported separately unless actually executed.
- Do not claim completion beyond verified evidence. Report paths, counts, commands, failures, and remaining boundaries.
- Before delivery, verify no JEV process or temporary acceptance port remains unless the user explicitly asked to keep it running.

## Secrets and source control

- Do not commit `jev.env`, databases, logs, credentials, API keys, local SDKs, package candidates, release-store contents, `node_modules`, virtual environments, or `bin/obj` outputs.
- Version source, tests, plans, verification summaries, and sanitized JSON evidence.
- Do not force-push or overwrite an existing remote history. Stop and report a non-fast-forward or authentication failure.

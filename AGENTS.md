# JEV Repository Operating Rules

This file is the mandatory working agreement for future automated or human maintenance.

## Authority and scope

- The authoritative source worktree is `E:\jev狗头军师\Jev-workspace`.
- Packaged candidates, assistant folders, `backend\dist`, `backend\release-store`, and `artifacts` are outputs or evidence, not source authority.
- JEV is a Python/FastAPI service with a Web frontend and a Windows Electron launcher. Do not introduce a Java backend or a second business-runtime implementation.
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
- Passwords and connection secrets use a label above an input and an explicit show/hide control inside or beside the input.
- Launcher owns host-level configuration (host, port, deployment, JWT lifetime, storage connection and backup policy) in `jev.env`; local identity/reset belongs to `.auth`. GUI Runtime Parameters owns MODULE_SPECS runtime switches in the unified core database through Python. Web owns business tasks, collection applications/connections, OCR templates and gateway endpoint configuration. Retired attendance has no editable owner. Do not expose duplicate editable owners. Migrate legacy module env values once without overwriting database settings; retain rollback evidence.
- Installed startup is local-first and must not wait for the network. First installation downloads components; subsequent updates require an explicit action.
- End-user installs retain one current program and at most one rollback program, with independent persistent data. The developer release/object store is not the user installation layout. Migrate existing installs only after backup, identity verification and successful health checks.
- Task editing and task publication are separate actions. Repeated saves must not create published versions.
- Manual-review/idempotency locks must be visible, explainable, and operable through an authorized reset or explicit ignore policy; operators must not need a code edit to recover.

## Data and integrations

- Core durable state uses `sqlite.db`; re-creatable cache uses `cache.db`. DingTalk records use independent `JEV_SC.db` by default or configured MSSQL/MySQL `JEV_SC.DingDingAttendanceRecordTable`; never silently fall back on external write failure.
- SQLite, SQL Server, and MySQL use the unified driver/connection layer. A module must not add a private driver stack unless an approved incompatibility is documented.
- Preserve task configuration during UI-only or packaging builds by using `-PreserveTaskConfiguration` and compare snapshots before and after candidate switching.
- Treat parent/child master-data fields as part of the business contract. When fixing one hierarchical mapping, audit equivalent tasks.
- Do not infer that metadata discovery proves real Save/Submit/Audit behavior.
- Never re-dispatch a command whose target state is unknown. Recovery must query the original command and expose manual review.

## Frozen module scope (2026-11-30)

- Attendance is DingTalk configuration, people/record collection jobs, scheduling, durable collection storage and management logs only. NX reads the collection table directly; no JEV-side cleaning. Do not restore NX delivery, external attendance endpoints or business import/export without a new explicit requirement. Keep legacy storage columns inert for compatibility, not as active product features.
- Attendance management routes are internal, admin-JWT protected; cookie writes require CSRF. The attendance landing page must expose collection jobs, not API export documentation.
- Source/target connections require explicit View/Edit/Delete. Rebinding must require a read revision, fresh credentials, explicit confirmation, disabled referenced tasks and no unresolved commands; deletion requires no draft/published/mapping references and archives configuration only. Never cascade into source or target business data.
- Preserve OCR recognition/normalization and its admin-vs-gateway-role boundary; preserve integration save/publish, read-only sources, explicit delivery and visible manual recovery. Route additions require reviewed scope and matching contract tests.

## Authentication migration (2026-11-30)

- Username/password login issues JWT; all module calls require Bearer. No API-Key exchange, query token, shared default password or development bypass.
- GUI owns local account reset; passwords are hashed, never revealed. Reset revokes old JWTs. Gateway app credentials issue gateway-scoped JWTs only.
- Back up the entire old configuration/data root before first migration. Do not run an old binary against a migrated root. Roll back program plus its paired pre-migration data snapshot.
- Collection connections, target storage, schema initialization and tasks belong exclusively to Web in the approved future design. GUI has no collection settings or initialization entry. Existing backend configuration/data remain unchanged until an explicitly approved migration; do not claim the new Web editor is already implemented.

## Releases, cleanup, and rollback

- Build new candidates under `backend\dist\candidates\release-YYYYMMDD-HHMMSS`. Keep only named stage checkpoints; their presence is not publication approval.
- After release acceptance, the current frozen program is `backend\dist\release-YYYYMMDD-HHMMSS`; its audited remote assets are `backend\dist\release-YYYYMMDD-HHMMSS-remote`. Map the semantic version/tag to these paths in `backend\dist\RELEASES.json` and the versioned acceptance note. Never infer product versions from directory timestamps.
- GitHub Release display titles must be `JEV X.Y.Z` only. Keep Git tags as `vX.Y.Z`; put change descriptions in release notes, not the title. Editing a title must not alter tags, notes, assets, checksums or download URLs.
- New portable/component asset names must use the same release ID. Do not retroactively rename or overwrite already published assets. Build transcripts go under `dist\evidence\builds\<release-id>`; test evidence under `dist\evidence\<version>`, not the dist root.
- A local frozen bundle may contain private DB/env data. Publish only the audited assets in the remote directory, never the entire local frozen tree.
- `backend\release-store` is the deduplicated historical store; do not replace it with repeated full copies and do not delete it as build cache.
- For classified dist layouts, use `scripts\Organize-JevDist.ps1` for move-only archival: dry-run plan, verify paths/processes/reparse points and hashes, then apply the same plan. After candidate relocation, preview/apply `scripts/repair_dist_release_references.py` against the completed plan to back up and repair developer-store source pointers without changing payloads. The legacy `cleanup-release-workspace.ps1` refuses classified layouts; do not bypass it. Any future deletion needs an explicit reviewed retention/data-backup plan and post-verification.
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

## Host lifecycle and collection boundary (2026-12-01)

- Supported Windows startup must allow only one JEV version per host, independent of install directory and port. Check processes and listening ports; fail closed on unverified ownership. Never kill by executable name or kill unrelated port owners.
- Forced termination requires explicit confirmation and exact PID, image, creation-time and open-handle verification. Normal conflict resolution asks the operator to stop/exit the old GUI; do not infer its data directory and issue control commands to it.
- Navigation reads must not lock menu switching. Discard stale completions, coalesce outstanding reads and keep write/maintenance and unsaved-edit protections.
- GUI navigation is Service Status / System Settings / Runtime Parameters / Data Management. Data Management owns the JEV core database only, not collection targets.
- Generic collection is metadata-driven, entirely Web-managed, Python adapters plus shared database drivers. Do not add a Java service or copy DataLink's distributed infrastructure.
- The 2026-12-01 user confirmation authorizes implementing the R2 collection plan in stages. Keep legacy attendance routes and NX table contracts compatible. No silent migration, deletion of historical records, automatic activation of drafts, or production service replacement.

## Collection source-first design (2026-12-01 R2)

- The collection design starts with source product/protocol, authentication, acquisition mode, payload format, and record semantics before target storage. A shared database sink must never force all sources into database connections/table discovery.
- DingTalk uses a dedicated versioned API adapter; MQTT separates subscription from payload decoding; only database sources expose table/query/watermark UI. Reuse integration UI primitives, not its source domain or delivery model.
- Metadata describes implemented Python capabilities. New protocols and special authentication require adapters and tests; finite pulls, continuous subscriptions and device sampling have distinct lifecycles.
- The R2 plan in docs/development/JEV-GENERIC-COLLECTION-PLAN-20261201.md supersedes earlier collection workflows. Implementation is authorized by the subsequent user confirmation; destructive/live migration still requires explicit preview and operator confirmation.

## Preserve the host application during validation (2026-12-01)

- The user reported repeated Codex exits. Do not exit, restart, terminate or close Codex, its task window, or the user's browser as part of JEV validation.
- JEV exit tests target only a verified JEV window/process owned by the isolated test. If window identity is ambiguous, stop UI action rather than click a generic close/exit control.
- Stop only exact child handles owned by the current validation run; never kill generic Python, Node, browser or desktop-host processes by name. An interrupted tool session is not proof of normal shutdown; re-check and record the evidence gap.

## Unified JEV architecture (2026-12-02, supersedes conflicting older collection rules)

- Core principle: share infrastructure, preserve business semantics. Gateway unifies public business calls; shared infrastructure owns common capabilities; modules own business behavior; Electron unifies desktop UX; Python remains the only business core.
- Authoritative roadmap: docs/development/JEV-UNIFIED-ARCHITECTURE-20261202.md. Track all six stages through regression; do not narrow the goal to one passing checkpoint.
- The confirmed scope retires legacy attendance and MQTT UI/configuration/routes/schedulers/execution and legacy records. Migrate DingTalk capabilities/configuration into collection first; inventory/backup and precisely scope legacy cleanup, never delete new collection or unrelated target data.
- Collection API sources: DingTalk only for now, extensible adapter boundary. Source and target databases: SQLite/MSSQL/MySQL. Default JEV_SC, configurable database/table, schema preview and explicit initialization, preserve default DingTalk table contract.
- Reuse shared SQL editor and DB drivers; collection SQL stays read-only, parameterized and bounded. Save drafts separately from publication; schedules and public API execute published versions.
- Collection menus: API interfaces / source data / target data / collection tasks / collection logs. API menu is a view of gateway-owned interface configuration, not a duplicate implementation.
- Unified public gateway must not become a dependency for local host controls, internal schedules, management recovery or health. Keep resource authorization in modules; no arbitrary callable registration from user data.
- Electron is the sole supported desktop build; WPF tooling is frozen and explicitly gated for historical rollback only. Local packaged UI must work when Runtime is stopped; use isolated renderer and narrow local control IPC, no Node business backend. Keep Jev.Launcher.exe identity and existing safe lifecycle/ownership rules. Windows login/tray/exit acceptance was confirmed by the user on 2026-12-03; preserve its evidence provenance and continue replacement package regression.


## Mandatory SQLite delivery (2026-12-03, user correction)

- Every future candidate and complete portable release MUST carry `sqlite.db` containing the explicitly selected, accepted configuration snapshot. Online component installation MUST initialize a new data root from that same snapshot. A new empty/schema-only database or test fixture is not a substitute for the user's sources, targets, tasks, mappings and module configuration.
- Missing `sqlite.db`, failed integrity checks or unexpected configuration-count loss MUST block packaging/release. Do not put `sqlite.db` in a blanket exclusion list or infer configuration preservation from file size alone. Record source path, consistent SQLite backup snapshot/hash and per-module configuration counts before/after packaging and first installation.
- Existing installations MUST retain their current database on upgrade. Bundled seed data is for first installation only; never overwrite current data silently. Program rollback and database rollback remain explicitly paired.
- Local candidates retain the user-selected database without silently stripping configuration. Public releases also carry `sqlite.db`, but publication requires an explicit disclosure review: encrypted credentials, private connection details and business/execution history are still private data. Do not infer permission to publish those values from a generic release request. Any redaction must be documented and approved, preserve agreed configuration semantics, and must not be disguised as an empty replacement database.
- `.auth`, cache/history artifacts and environment secrets are not implicitly authorized for publication by the sqlite.db requirement. Keep raw private snapshots and release evidence outside Git and public assets.

- Public seed disclosure approved by the user on 2026-12-03: ship sanitized configuration sqlite.db (retain task/mapping/connection entries and collection editor checkpoints, remove credentials/private bindings/history). Keep the original snapshot local. Require explicit connection rebinding and publication before execution; never seed over an existing installation.

## Console and collection UX contract (2026-12-03)

- Web has no System Settings business menu. Account dropdown owns management security and authentication API reference. Runtime Parameters is a dedicated Electron page using Python metadata, validation and compare-and-put, with the existing core DB as authority; do not duplicate these values in env or expose another Web editor. Old settings HTTP endpoints return authenticated 410 migration instructions.
- Collection APIs use fixed paths: external run is POST /g/modules/collection/run with task_id/version/request_id in JSON; status is GET /g/modules/collection/status with run_id in query. Management resource IDs/kind are named query fields, never middle path segments. Reject duplicate selectors before authorization and execution; keep object authorization and CSRF. Update examples and consumers with route changes.
- DingTalk personnel selection must be explicit, department-paged and transient. Only return name/id needed for selection, never phones, raw provider payloads, credentials or address-book persistence. Clearly distinguish directory selection from redacted attendance preview and from full business acceptance.
- Dialogs use the shared ordinary/wizard window contract (header, dimensions, controls, scroll/footer, keyboard/focus); module-owned validation and step semantics remain. Preserve dirty-edit confirmations, safe write-in-flight close protection and read cancellation. Gateway shadow DOM imports the same dialog styles.

## v0.3.8 retention authorization (2026-12-04)

- The user authorized local historical program cleanup after publishing v0.3.8, retaining the full WPF candidate release-20261202-114244. Keep Git history and existing GitHub Releases.
- Archive original databases, identity, configuration and evidence under ignored backend/retained-data before removing old program trees; verify hashes and reject live processes/reparse paths. Retire only old test profiles, preserving their state. Use the release-store prune API for unreferenced program objects; never delete the store wholesale.

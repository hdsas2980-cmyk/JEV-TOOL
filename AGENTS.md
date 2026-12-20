# JEV Repository Operating Rules

**JEV 产品定位（2026-12-15 锁定）**：以目标业务元数据为依据，以业务单据和业务动作为核心，支持跨系统身份关联与业务追溯的轻量级集成中间件。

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
- New candidates, full-package previews and public portable/online installations share one runnable root: user entry `Jev.Launcher.exe`, programs under `app/<build ID>/payload`, mutable files under `data`. A full-package preview reuses the candidate rather than adding a package type. Existing historical packages retain their layout; `-remote` remains an asset directory, not a runnable installation.
- End-user installs retain one current program and at most one rollback program, with independent persistent data. The developer release/object store is not the user installation layout. Migrate existing installs only after backup, identity verification and successful health checks.
- Integration operations live under Integration Service. Do not reintroduce the standalone execution menu, its route aliases, duplicate task list, RecordID-based management lookup, or manual test-evidence UI/API. Keep task-scoped dispatch history, read-only command verification, and durable historical audit; this does not retire the public integration gateway contracts.
- Task editing and task publication are separate actions. Repeated saves must not create published versions.
- Integration task command history and target verification are read-only; prior unlock receipts remain audit data, not a prerequisite for new delivery.

## Data and integrations

- Core durable state uses `sqlite.db`; re-creatable cache uses `cache.db`. DingTalk records use independent `JEV_SC.db` by default or configured MSSQL/MySQL `JEV_SC.DingDingAttendanceRecordTable`; never silently fall back on external write failure.
- SQLite, SQL Server, and MySQL use the unified driver/connection layer. A module must not add a private driver stack unless an approved incompatibility is documented.
- Preserve task configuration during UI-only or packaging builds by using `-PreserveTaskConfiguration` and compare snapshots before and after candidate switching.
- Treat parent/child master-data fields as part of the business contract. When fixing one hierarchical mapping, audit equivalent tasks.
- Do not infer that metadata discovery proves real Save/Submit/Audit behavior.
- Integration task POST is a new delivery, never a replay of an earlier command. Do not gate it on historical claims, matching RecordID, or target-code existence, and do not require a Web unlock. Return definite Kingdee rejection directly. Do not automatically retry uncertain writes; the caller can query the recorded command before deciding on a new POST.

## Frozen module scope (2026-11-30)

- Attendance is DingTalk configuration, people/record collection jobs, scheduling, durable collection storage and management logs only. NX reads the collection table directly; no JEV-side cleaning. Do not restore NX delivery, external attendance endpoints or business import/export without a new explicit requirement. Keep legacy storage columns inert for compatibility, not as active product features.
- Attendance management routes are internal, admin-JWT protected; cookie writes require CSRF. The attendance landing page must expose collection jobs, not API export documentation.
- Source/target connections require explicit View/Edit/Delete. Rebinding must require a read revision, fresh credentials, explicit confirmation, disabled referenced tasks and no unresolved commands; deletion requires no draft/published/mapping references and archives configuration only. Never cascade into source or target business data.
- Preserve OCR recognition/normalization and its admin-vs-gateway-role boundary; preserve integration save/publish, read-only sources, explicit delivery and visible read-only command verification. Route additions require reviewed scope and matching contract tests.

## Authentication migration (2026-11-30)

- Username/password login issues JWT; all module calls require Bearer. No API-Key exchange, query token, shared default password or development bypass.
- GUI owns local account reset; passwords are hashed, never revealed. Reset revokes old JWTs. Gateway app credentials issue gateway-scoped JWTs only.
- Back up the entire old configuration/data root before first migration. Do not run an old binary against a migrated root. Roll back program plus its paired pre-migration data snapshot.
- Collection connections, target storage, schema initialization and tasks belong exclusively to Web in the approved future design. GUI has no collection settings or initialization entry. Existing backend configuration/data remain unchanged until an explicitly approved migration; do not claim the new Web editor is already implemented.

## Releases, cleanup, and rollback

- Daily builds produce only `backend\dist\candidates\release-YYYYMMDD-HHMMSS`; preview from the same candidate. Keep three build IDs in total, including the newest candidate and two explicitly identified rollback/milestone builds. Record the retention list before cleanup. Never infer a deletion allowlist from timestamps alone.
- Small, low-risk changes (e.g. UI polish, copy, localized fixes) go into the latest local candidate under its existing candidate ID after verification. Refresh the candidate program and build evidence without replacing its `data/` or touching a running install. Large changes (e.g. architecture, interface contracts, data migration, substantial workflows) require a separate candidate ID; retain the prior candidate as a rollback point until verified.
- Only `scripts/Publish-JevRelease.ps1`, after an explicit online release request initiated by the user for that release, creates the retained `backend\dist\release-YYYYMMDD-HHMMSS-remote` asset set. The portable ZIP belongs inside the same set, not in a separate preview or frozen program tree. Keep the semantic version/tag and build ID linked in the versioned acceptance note; do not infer product versions from timestamps.
- GitHub Release display titles must be `JEV X.Y.Z` only. Keep Git tags as `vX.Y.Z`; put change descriptions in release notes, not the title. Editing a title must not alter tags, notes, assets, checksums or download URLs.
- New portable/component asset names must use the same release ID. Do not retroactively rename or overwrite already published assets. Build transcripts go under `dist\evidence\builds\<release-id>`; test evidence under `dist\evidence\<version>`, not the dist root.
- A local candidate contains private DB/env data. Publish only audited staging assets with a sanitized `sqlite.db`, never the entire candidate. Packaging tests must use temporary outputs.
- `backend\release-store` is the deduplicated historical store; do not replace it with repeated full copies and do not delete it as build cache.
- For classified dist layouts, use `scripts\Organize-JevDist.ps1` for move-only archival: dry-run plan, verify paths/processes/reparse points and hashes, then apply the same plan. After candidate relocation, preview/apply `scripts/repair_dist_release_references.py` against the completed plan to back up and repair developer-store source pointers without changing payloads. The legacy `cleanup-release-workspace.ps1` refuses classified layouts; do not bypass it. Any future deletion needs an explicit reviewed retention/data-backup plan and post-verification.
- Never use `git reset --hard`, `git clean`, or broad recursive deletion to solve a dirty worktree.
- Preserve runtime databases, `jev.env`, identity, test reports, logs and screenshots during cleanup. Historical program trees may be deleted after their mutable state and metadata have been archived and hash-verified. Historical test-installation binaries and downloaded packages may be removed with an inventory while their reports and data remain available. Never delete a running candidate.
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

## Gateway information architecture (2026-12-04)

- Unified external admission must not mix system-owned business actions into the user-owned SQL API list. Keep `gateway/apis` for SQL APIs and `gateway/modules` for the read-only module directory; module configuration stays in its own workspace.
- Derive the directory from the backend action catalog. Preserve reserved-path conflict warnings on the SQL page as well as the directory. Separate business-public aliases from identity, Web management, host control and health when reporting gateway coverage.
- Use canonical design tokens for gateway chrome and shared form/dialog/icon contracts; do not reintroduce a private palette or duplicate marketing eyebrow. Native controls with shared styles are not an Element Plus migration.

## Modal feedback layering (2026-12-04)

- Native modal dialogs occupy the browser top layer; document-level z-index is not a solution to a covered confirmation. Shared confirmations must use the independent native confirmation host and retain Element Plus UI. Preserve cancellation, dirty/busy guards, focus restoration and cleanup; Escape/back must dismiss the top confirmation only.
- Gateway is Shadow DOM. Register real modal show order and keep notification components plus icon/dependency styles with their notification host. Test a notification after it moves from a normal window into a gateway window, including its close control. Do not return to private gateway toast implementations.
- Form width rules must exclude checkboxes and radios. Group grants remain explicit, with no automatic select-all or permission expansion. Verify short/long group names, selected counts and narrow layouts.

## Incomplete integration drafts (2026-12-04)

- Draft saving must not require source/target binding, complete mappings or parseable filter text. Persist editing progress and raw unparsed filters separately; save-and-return must let users consult another task and reopen without losing work.
- Keep publication and execution validation strict. Unparsed filters cannot execute an older AST; saving a partial edit must never alter the active published snapshot or increase its version.
- Display target descriptions alongside technical paths. A label recovered from another object is display-only, not validation authority. Preserve stale expressions and flag object mismatch; never silently delete or remap user mappings.

## Target-authoritative integration rules (2026-12-05)

- JEV is a forwarding tool, not the authority for target fields. Target metadata and target operation definitions determine fields, types and constraints. A local observation cache is not an independent JEV contract or field whitelist.
- Discover and account for all target fields. Unsupported translation is a JEV capability limitation and must remain visible, not silently erase target fields. FParentId is a regression example, never the basis for a dedicated business workflow.
- Preserve provenance for unconditional/conditional requirements, recommendations and optionality; unknown must stay unknown. Target UI visibility is not proof of API writability.
- Complete target-field unification before NX-expression changes. Prefer NX daily writing compatibility, but never silently change the semantics of already published expressions. Keep Python as the sole business runtime; do not ship NX DLLs or decompiled source.

## Task mapping authority and drift correction (2026-12-05)

- Published field mappings and expression ASTs are the executable contract. Runtime/preview/reconciliation must not delete mapped fields, replace arithmetic, change units, synthesize source aliases, or overwrite user expressions from local business defaults.
- Legacy blueprint materialization is authoring-only, before a new draft is saved; it is never a runtime migration path. Visible parameter edits must materialize in the draft, and publication remains explicit.
- Audit both saved and effective configurations. Equality between two versions of the same hidden converter does not prove that saved mappings were preserved.
- When correcting a confirmed task-list drift, inspect every existing task, preserve a database rollback snapshot, and fix verified configuration errors as part of delivery rather than waiting for the user to rediscover them. Use draft save + one publication for a completed revision; do not auto-enable tasks or publish incomplete drafts.
- Missing/ambiguous target values must not be guessed. Expose live target choices, retain unfinished drafts, and name the exact remaining selection. Organization default repairs require both an existing saved constant and a matching bound target organization observation.
- Carry the corrected sqlite.db into the delivered candidate. Compare all tasks, versions, enabled state and unaffected database tables; never rebuild from an older database that silently discards the repairs.

## Highest integration product constraints (2026-12-05 user reaffirmed)

- JEV forwards configured source data into target operations: NX trigger -> source reads/joins/filters -> explicit expressions/mappings -> target request -> configured actions -> result. It is not an ERP form designer or a replacement business-rule engine.
- Target authority means the bound target account/object/operation defines fields, types, required conditions and defaults. Raw metadata, operation input directory, and this task's mappings are different layers. Full discovery never means mapping every raw field.
- Keep interface-required, business-condition-required, recommended/optional and default handling evidence-based. Defaults cross these categories. Minimize configuration without hiding optional business fields or inventing omissions. Source fields, explicit constants/expressions and target rules are distinct ways to supply values.
- Local code may implement a target-documented protocol; it must not impose a JEV-owned field whitelist. Missing discovery is an implementation responsibility, not a reason to ask users to type raw paths or read repeated protocol disclaimers.
- The agent owns technical classification, actual-task review and preliminary regression before delivery. The user owns final visual acceptance and real Apifox/NX -> JEV -> Kingdee business testing, not intermediate schema approval.
- Changes in this area must follow docs/development/JEV-INTEGRATION-CORE-PLAN-20261205.md and its itemized acceptance checklist. Do not equate unit-test counts or runtime mapping equality with completed business-oriented field classification.

## Lossless task storage compaction (2026-12-05)

- A published task without distinct draft content must not persist a second identical full configuration. Use the shared settings write gate and the existing missing-draft fallback; never trim target metadata or mappings to reduce database size.
- Keep incomplete/unpublished or substantively different drafts independent. Preserve UI progress, published execution fingerprints, revisions, enablement and timestamps. Comparing only metadata or only business-content hashes is insufficient for deleting a draft.
- Existing-database cleanup requires a verified SQLite backup, whole-database/CAS conflict checks and exact before/after task-view verification. Online cleanup must remain compatible with the currently running reader. Never delete outbox, idempotency, audit or unrelated module data as a size optimization.

## Live integration regression findings (2026-12-05)

- Fixed gateway execution accepts task_id plus exactly one explicit selector: record_id or business_no, matching the published task's trigger_selector. Do not relabel a business number as RecordID, alter task selection silently, or mix both selectors. External RecordID and a configured stable source key remain distinct.
- Target Save payload serialization preserves the explicit mapping/assignment order, including nested objects and entries. Canonical JSON remains for fingerprints/idempotency; do not globally disable sorted hashes or alphabetize transport payloads.
- Unit references must use observed target codes, not source display names. If a reviewed source already contains target codes (for example WMM.UnitID), prefer explicit published mappings/joins backed by cardinality and unit-equivalence checks. Do not restore hidden runtime rewriting, hardcode transliteration, change quantities or substitute a default unit.
- New-record probes with test identifiers are separate from original-task regression results. Preserve exact evidence and list target artifacts; do not claim a probe proves the original task wrote successfully. Query target state before any retry and never automatically delete or unaudit target data.

## Dual-unit and live regression evidence rules (2026-12-07)

- Equal conversion ratios do not make unit roles interchangeable. Distinguish document UnitID/UnitID2 from conversion-directory current/destination units; resolve semantics from actual source and target evidence, never column names alone. Pair each quantity with its corresponding unit.
- A target response may have IsSuccess=true and business warnings in Errors. Report the successful primary document separately from unverified downstream behavior, preserving warnings on idempotent reads.
- Readback compares the recorded outbox request against the original target binding and object. Current-task reconfiguration must not reinterpret an old command. Omitted defaults need independent, explicit assertions; unknown comparison coverage is not a pass.
- Regression delivery snapshots must originate from the untouched candidate databases, not probe databases with test tasks/identities/outbox records. Preserve earlier unfinished drafts; never publish uncertain business selectors or guessed reference mappings.
- Missing downstream prices must not be "fixed" merely because the source has price fields. First identify the failing target object and its actual source-document/conversion/pricing chain. A successful primary Audit may leave a draft negative payable; preserve source entry provenance and do not replace target pricing with guessed source constants or invoice/order lookup assumptions.

## Purchase return pricing decision confirmed by user (2026-12-07)

- For this regression, the user explicitly selected source return prices: FPrice from IOD.price and FTAXPRICE from IOD.taxPrice. Do not keep blocking this decision on hypothetical purchase-order/invoice pricing origins.
- Acceptance is the JEV Save/Submit/Audit result plus exact linked payable entry price readback. Retain the separate status of the payable; do not automatically audit it or claim invoice/payment acceptance.
- A consumed source record still requires idempotency protection. Lack of a fresh sample blocks a new business write, not configuration, preview, tooling or documentation work. Do not change source identity or clear successful commands to manufacture a new test.

## Single UnitID directory lookup clarification (2026-12-07)

- NX materials and purchasing/inventory document details currently have one UnitID. Do not require adding UnitID2 to every business table as a prerequisite: explicit UnitID -> UNITTABLE.UnitID joins may retrieve the complete selected unit relationship.
- UNITTABLE.UnitID is the observed current-unit key; UnitID2 is its destination/base unit. They are not automatically Kingdee primary/auxiliary fields. Never infer a specific alternate by reverse-joining a base code to multiple rows or taking the first result.
- Preserve document UnitID and its quantity semantics; do not silently override it with WMM.UnitID. Empty legacy document units require an explicit reviewed correction/fallback, not a global implicit rule. Keep directory uniqueness, complete matching, group and ratio checks separate from actual target Save acceptance.
- NX wcID directly contains the Kingdee department code. The local stale value 6 does not define a mapping to any Kingdee department. On 2026-12-07 the user authorized correcting only the stale test content to advance regression; a logged, backed-up two-header correction is an exception to source read-only testing, not permission for product source writes or broad rewrites.

## Formal task publication confirmed by user (2026-12-07)

- For the existing YP tasks, source template 225 replaces 106 in production issue, and 224 replaces 223 in production return. Preserve task IDs, outbox/history and target business routes; do not create parallel old/new tasks. These values belong to task configuration, not global hardcoded business routing.
- Formal NX eligibility is ReportStatus>=1 (user correction, 2026-12-07): 1=saved, 2=audited; NX requires audit before inventory posting. Preserve archive/target-status filters and source identity checks. Earlier =1-only findings are historical, not current requirements.
- The six confirmed material/purchase/inventory task configurations use explicit LEFT UnitID -> UNITTABLE.UnitID joins. Use UnitID for current roles and UnitID2 only for confirmed base roles; preserve detail keys, quantities, prices and source read-only behavior. Missing directory/unit data must fail instead of silently taking WMM units or dropping rows.
- Use current drafts, conflict checks, live source/target catalogs and normal save/publication semantics before applying. A verified batch may use the shared atomic compare-and-archive store API; transfer only reviewed task settings, not test databases/caches/identities. Publication does not authorize automatic task activation.
- Login or View success does not establish Save/Submit/Audit permission. Never attribute another configured target user's successful writes to administrator, or silently switch the shared target profile during permission checks.


## Restored-source and stock-count verification (2026-12-07)

- Restoring NX may change record IDs while reusing an already delivered bill number. Verify target identity and content before a new write; never clear successful idempotency just to reuse a restored sample. Keep the current user-approved ReportStatus>=1 eligibility.
- Account permissions are object/organization-specific. The isolated administrator PO CGDD005021 (284424) passed Save/Submit/Audit with matching CreatorId/ApproverId; this does not establish all-form permissions or authorize changing the shared target account.
- Stock-count work and gain/loss adjustment documents are distinct. Preserve target business semantics and unit roles; NX converted quantities are not automatically Kingdee secondary-unit quantities. One source split across targets needs explicit partial-success/idempotency handling.
- The current stock-count investigation is read-only, not an implemented or accepted adapter. A real 40-row loss linkage includes 22 zero-count rows; do not invent a blanket CountQty>0 restriction from old prose documentation.
- Order closure/termination is not inventory period closing. Do not change business dates, reverse inventory closing, or invent an order-close timestamp to bypass an inventory closing error. Refer to docs/development/JEV-ADMIN-PERMISSION-STOCKCOUNT-CLOSE-20261207.md.

## NX-led stocktaking and administrator full regression (2026-12-07)

- User approved creating fresh regression source records through the NX API. This is not authorization for direct source SQL inserts, changing existing document states, bypassing authentication or silently executing unrelated NX Actions. Retain API request/result identities and unique test markers.
- Use administrator for this test run against the explicitly allowed test target only; do not silently replace shared production credentials. Cover every task in the list, explicitly classifying unpublished/duplicate/blocked tasks instead of reporting unexecuted tasks as passed.
- Suspend order closure/termination and inventory closing deep adaptation. NX owns inventory and stocktaking; future Kingdee integration receives gain/loss results without Kingdee stock-count jobs. Preserve accounting consequences, dimension alignment, reconciliation and multi-target idempotency; no implementation until the documented target write path is verified.

- Current regression artifacts: material 01.04.0025/1066729, PO CGDD005011/284425, return RK2612070001/100020, suppliers VEN00419/1066731 and VEN00420/1066732 are already audited by administrator. Issue CK26120700003/235427 is submitted (B); Audit requested inventory-interaction confirmation and was not retried. A new snapshot does not make these identities fresh. Never bypass the interaction or repeat Save to demonstrate success.
- Regression reference checks must query target-owned group directories via QueryGroupInfo using the observed owner and field, not query BOS_FORMGROUP as a standalone bill. Nullable text readback may normalize only target-declared text null to the observed blank representation, recording normalization; never normalize nonblank business values, numeric/reference fields or unknown locales away.

## Authorized copied-source regression (2026-12-07)

- User explicitly requested creating/copying source samples for the remaining regression instead of waiting for new samples. Prepare them in a fresh local JEV_REG_YYYYMMDD_HHMMSS database; keep YP read-only, record original row selectors, copied identities, quantity/price provenance and explicit changes. This bounded fixture permission does not authorize product source writes or claim NX API/workflow/stock-posting validation.
- Keep formal mappings/filters/versions unchanged. Isolated test copies may rebind source_database and the saved source connection together; never bypass the source-binding guard. Copy administrator credentials only to the private test database.
- Negative inventory interaction has a documented Kingdee InterationFlags=STK_InvCheckResult option. Investigation is not permission to blanket-ignore business validation or continue an existing failed Audit. Prefer a real incoming/outgoing stock chain for new fixtures; do not resave CK26120700003.
- Scalar-only masters can have zero reference lookups. Automation may consider this verified only with recognized metadata and a nonempty scalar payload; empty/unknown/complex schemas must fail closed.

## Integration task skill and v0.3.9 delivery (2026-12-07)

- For integration investigation/configuration/repair/regression/release, load `skills/jev-integration-tasks/SKILL.md` and relevant references. The repository copy is authoritative; installed user skills are synchronized copies. This records cross-target integration rules, not a hardcoded Kingdee-only mapping or credential store.
- Production receipt PRD_INSTOCK and sales delivery SAL_OUTSTOCK are target-probe-only until the user completes sources. Do not enable placeholder tasks, invent RTIDs, or substitute miscellaneous inventory operations.
- The next release must carry the current formally approved task database, verified against the passed regression contract. Never publish an old/empty seed or copy the isolated regression connection/activation/account into the formal data root. Public assets retain sanitized configuration only; existing installations preserve their independent data.

"""Bounded finite collection jobs, immutable publications and durable run summaries."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from datetime import UTC, datetime
from pathlib import Path
from threading import Event, RLock, Thread
from uuid import uuid4

from ..core.integrations.dingtalk.basic import DingTalkApiError, DingTalkCancelled
from .activity import activity, collection_execution, collection_work
from .catalog import adapter_identity, task_supported
from .contracts import TaskDefinition
from .credentials import commit_rotation, rotation_view, run_resource_snapshot
from .database_job import ProgressStore, collect_database
from .database_source import DatabaseReadError
from .dingtalk import CollectionCancelled, collect
from .execution_authority import (
    AuthorizedCancellation,
    CollectionAuthorizationError,
    actor_binding,
    require_execution,
    resolve_binding,
)
from .principals import Principals
from .repository import CollectionConflict
from .resources import Resources
from .scheduling import next_due
from .source_confirmation import SourceConfirmations

RUNS_KEY = "collection-runs-v1"
ACTIVE = {"queued", "running", "cancelling"}


def timestamp():
    return datetime.now(UTC).isoformat()


class CollectionService:
    def __init__(self, store, root, *, legacy=None, legacy_retired=False):
        self.resources = Resources(store)
        self.source_confirmations = SourceConfirmations()
        self.store, self.root, self.legacy = store, root, legacy
        self.legacy_retired = legacy_retired
        self.progress_store = ProgressStore(store)
        self._lock = RLock()
        self._pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix="jev-collection")
        self._jobs = {}
        self._closed = False
        self._scheduler_stop = Event()
        self._scheduler_thread = None
        self._due = {}
        self._schedule_errors = {}
        # An interrupted external request is never silently replayed on startup.
        with self._lock:
            runs = self._read_runs()
            changed = False
            for run in runs:
                if run["status"] in ACTIVE:
                    run.update(status="interrupted", finished_at=timestamp(),
                               message="上次服务退出时未完成；请核对已落库记录后手动补采。")
                    changed = True
            if changed:
                self.store.put_setting(RUNS_KEY, runs)
        from .backup_scheduler import CollectionBackups
        self.backups = CollectionBackups(store, root)
        if any(t.get("schedule_enabled") and self._supported_task(t) for t in self.resources.read()["tasks"].values()):
            self._ensure_scheduler()

    _supported_task = staticmethod(task_supported)

    def _read_runs(self):
        return self.store.setting(RUNS_KEY) or []

    def runs(self, task_id=None):
        with self._lock:
            return [r for r in reversed(self._read_runs()) if not task_id or r["task_id"] == task_id]

    def _update(self, run_id, **values):
        with self._lock:
            from .public_runs import update
            update(self.store, run_id, **values)
            runs = self._read_runs()
            for run in runs:
                if run["id"] == run_id:
                    run.update(values, updated_at=timestamp())
                    break
            self.store.put_setting(RUNS_KEY, runs)

    def _preflight(self, definition, identifier="preflight", *, state=None, cancel=None):
        adapter_identity(definition.source)
        state = self.resources.read() if state is None else state
        if definition.source.kind == "database.reader":
            reader = self.resources.database_reader(definition.source.connection_ref, state=state)
            reader.validate(definition.source)
            sink = self.resources.record_store(self.root, definition.sink.connection_ref, definition.sink.table_schema, state=state)
            profile = reader.profile
            query_source = definition.source.query is not None
            same_table = query_source or definition.source.table.casefold() == definition.sink.table.casefold()
            if profile.engine == sink.engine == "sqlite" and same_table:
                source_path, target_path = Path(profile.file_path), sink.path
                if source_path.resolve() == target_path.resolve() or target_path.exists() and source_path.samefile(target_path):
                    raise ValueError("SQL来源与目标不能指向同一物理数据库，防止间接读写自身。" if query_source else "来源与目标不能指向同一表，禁止将采集回写到来源表。")
            if (profile.engine == sink.engine and profile.database.casefold() == getattr(sink, "database", "JEV_SC").casefold()
                    and same_table
                    and (query_source or profile.engine == "mysql" or (definition.source.namespace or "dbo").casefold() == "dbo")):
                from contextlib import closing
                identity_sql = "SELECT CAST(SERVERPROPERTY('ServerName') AS VARCHAR(256))" if profile.engine == "mssql" else "SELECT @@server_uuid"
                with reader.connect() as source_db, closing(source_db.cursor()) as source_cursor:
                    source_cursor.execute(identity_sql)
                    source_identity = source_cursor.fetchone()[0]
                with closing(sink.connect()) as target_db, closing(target_db.cursor()) as target_cursor:
                    target_cursor.execute(identity_sql)
                    target_identity = target_cursor.fetchone()[0]
                if not source_identity or not target_identity or str(source_identity).casefold() == str(target_identity).casefold():
                    raise ValueError("SQL来源与目标不能指向同一物理数据库，防止间接读写自身。" if query_source else "来源与目标不能指向同一表，禁止将采集回写到来源表。")
            sink.ready()
            return reader, sink
        if definition.source.kind != "dingtalk.attendance":
            raise ValueError("该来源执行器尚未开放。")
        client = self.resources.application_client(definition.source.application_ref, state=state, cancel_event=cancel)
        sink = self.resources.target_store(self.root, definition.sink.connection_ref, state=state)
        if not sink.status().get("ready"):
            raise ValueError("采集目标未就绪，请先完成初始化与结构检查。")
        return client, sink

    @collection_work
    def publish(self, revision, identifier, *, actor=None):
        state = self.resources.read()
        if revision != state["revision"]:
            raise CollectionConflict("配置已变化，请刷新后发布。")
        task = state["tasks"].get(identifier)
        if not task or task.get("archived"):
            raise ValueError("任务不存在或已归档。")
        if not task_supported(task):
            raise CollectionConflict("任务含已退役的来源定义，请先由管理员核对清理，不能继续发布。")
        binding = actor_binding(actor)
        require_execution(self.store, binding, identifier, task["draft"], "task.publish")
        self._preflight(TaskDefinition.model_validate(task["draft"]), state=state)
        require_execution(self.store, binding, identifier, task["draft"], "task.publish")
        with self._lock:
            if any(job["task_id"] == identifier for job in self._jobs.values()):
                raise CollectionConflict("该任务仍在执行，请先停止并确认后发布。")
            result = self.resources.publish(revision, identifier)
            self._due.pop(identifier, None)
            return result

    @collection_work
    def archive(self, revision, identifier, *, confirm=False):
        with self._lock:
            if self._closed:
                raise CollectionConflict("采集服务正在停止。")
            if any(job["task_id"] == identifier for job in self._jobs.values()):
                raise CollectionConflict("任务仍在执行、排队或停止中，请到执行记录停止并确认结束后归档。")
            if any(run["task_id"] == identifier and run["status"] in ACTIVE for run in self._read_runs()):
                raise CollectionConflict("任务运行状态尚未确认结束，请先核对执行记录。")
            result = self.resources.archive(revision, identifier, allow_published=confirm)
            self._due.pop(identifier, None)
            self._schedule_errors.pop(identifier, None)
            return result

    @collection_execution
    def start(self, identifier, version, *, trigger="manual", actor=None, _public_run_id=None):
        with self._lock:
            if self._closed:
                raise CollectionConflict("采集服务正在停止。")
            if self.legacy and self.legacy.scheduler_status().get("running"):
                raise CollectionConflict("旧考勤计划仍启用，请先停用并核对迁移，防止双重采集。")
            if len(self._jobs) >= 8:
                raise CollectionConflict("采集队列已满，请等待正在执行的任务。")
            if any(j["task_id"] == identifier for j in self._jobs.values()):
                raise CollectionConflict("该采集任务正在执行或排队，请查看执行记录。")
            state = self.resources.read()
            task = state["tasks"].get(identifier)
            if not task or task.get("archived") or not task["releases"]:
                raise ValueError("请先发布采集任务。")
            if not task_supported(task):
                raise CollectionConflict("任务含已退役的来源定义，请先由管理员核对清理，不能执行。")
            release = task["releases"][-1]
            if release["version"] != version:
                raise CollectionConflict("发布版本已变化，请刷新并确认执行版本。")
            definition = TaskDefinition.model_validate(release["definition"])
            binding = actor_binding(actor)
            require_execution(self.store, binding, identifier, definition)
            run_id = _public_run_id or uuid4().hex
            cancel = (AuthorizedCancellation(lambda: require_execution(self.store, binding, identifier, definition))
                      if binding and binding["role"] == "collection" else Event())
            client, sink = self._preflight(definition, identifier, state=state, cancel=cancel)
            require_execution(self.store, binding, identifier, definition)
            run = {"id": run_id, "task_id": identifier, "version": version,
                   "trigger": trigger, "adapter": adapter_identity(definition.source), "resource_snapshot": run_resource_snapshot(state, definition), "status": "queued", "created_at": timestamp(), "updated_at": timestamp()}
            if binding:
                run["actor"] = binding
            runs = self._read_runs()
            # Keep all active runs plus the latest terminal summaries (no raw data/secrets).
            terminal = [r for r in runs if r["status"] not in ACTIVE][-191:]
            self.store.put_setting(RUNS_KEY, terminal + [r for r in runs if r["status"] in ACTIVE] + [run])
            self._jobs[run_id] = {"task_id": identifier, "cancel": cancel}
            try:
                future = activity.submit(self._pool, self._execute, run_id, definition, client, sink, cancel, collection_owner="collection")
            except BaseException:
                self._jobs.pop(run_id, None)
                self._update(run_id, status="failed", message="任务无法进入执行队列。", finished_at=timestamp())
                raise
            future.add_done_callback(lambda _: self._finished(run_id))
            return deepcopy(run)


    @collection_execution
    def start_public(self, identifier, version, request_id, *, actor):
        from .public_runs import start
        with self._lock:
            if self._closed:
                raise CollectionConflict("采集服务正在停止。")
            return start(self, identifier, version, request_id, actor)

    def public_run(self, run_id, *, actor):
        from .public_runs import read
        with self._lock:
            return read(self, run_id, actor)

    def _finished(self, run_id):
        with self._lock:
            self._jobs.pop(run_id, None)

    def _execute(self, run_id, definition, client, sink, cancel):
        try:
            self._update(run_id, status="running")
            result = (collect_database(self._jobs[run_id]["task_id"], definition, client, sink, self.progress_store, cancel=cancel)
                      if definition.source.kind == "database.reader" else collect(definition.source, client, sink, client.app_key, cancel=cancel))
            # Cancellation after a committed transaction cannot relabel a successful write.
            self._update(run_id, status="completed", result=result, message="", finished_at=timestamp())
        except (CollectionCancelled, DingTalkCancelled):
            values = {"error_code": "collection_permission_revoked"} if getattr(cancel, "revoked", False) else {}
            self._update(run_id, status="cancelled", message=("采集权限已撤销，任务已停止；已提交记录保留。" if values else
                         "已停止；不会回滚或删除此前已写入的记录。"), finished_at=timestamp(), **values)
        except DingTalkApiError as error:
            self._update(run_id, status="failed", **error.public(), finished_at=timestamp())
        except Exception as error:  # noqa: BLE001 - durable job state and sanitized connector boundary
            # Third-party errors may include payloads/credentials. Never persist raw text.
            self._update(run_id, status="failed", error_code=type(error).__name__,
                         message=str(error) if isinstance(error, DatabaseReadError) else "采集失败，请检查来源权限、网络、结构与目标存储；数据库进度仅在目标提交后推进，未切换缓存。", finished_at=timestamp())

    def cancel(self, run_id):
        with self._lock:
            job = self._jobs.get(run_id)
            if not job:
                raise CollectionConflict("任务已结束或不属于当前运行实例，请刷新执行记录。")
            run = next(r for r in self._read_runs() if r["id"] == run_id)
            if run["status"] not in ACTIVE:
                raise CollectionConflict("任务已完成，请刷新执行记录。")
            job["cancel"].set()
            self._update(run_id, status="cancelling", message="等待当前网络请求结束后停止；已提交的数据保留。")
            return {"id": run_id, "status": "cancelling"}

    @collection_work
    def set_schedule(self, revision, identifier, version, enabled, *, actor=None):
        with self._lock:
            if self._closed:
                raise CollectionConflict("采集服务正在停止。")
            if enabled:
                from ..module_settings import RECORD
                from .ownership import legacy_transferred
                legacy_saved = {} if self.legacy_retired or legacy_transferred(self.store) else self.store.setting(RECORD) or {}
                if (legacy_saved.get("values", {}).get("JEV_ATTENDANCE_SCHEDULER_ENABLED") == "true"
                        or self.legacy and self.legacy.scheduler_status().get("running")):
                    raise CollectionConflict("请先停用旧考勤计划并重启确认，避免两套计划同时运行。")
            def change(state):
                task = state["tasks"].get(identifier)
                if not task or task.get("archived") or not task["releases"]:
                    raise ValueError("请先发布计划任务。")
                if enabled and not task_supported(task):
                    raise CollectionConflict("任务含已退役的来源定义，不能启用计划。")
                release = task["releases"][-1]
                definition = TaskDefinition.model_validate(release["definition"])
                if release["version"] != version:
                    raise CollectionConflict("计划发布版本已变化，请刷新。")
                if definition.execution.invocation != "schedule":
                    raise ValueError("该发布版本不是计划任务。")
                binding = actor_binding(actor)
                if actor is not None and not enabled:
                    Principals(self.store).require(actor, "task.execute", "tasks", identifier)
                if enabled:
                    require_execution(self.store, binding, identifier, definition)
                    self._preflight(definition, state=state)
                    require_execution(self.store, binding, identifier, definition)
                    if binding:
                        task["schedule_principal"] = binding
                        state["authorization_contract"] = 1
                    else:
                        task.pop("schedule_principal", None)
                task["schedule_enabled"] = enabled
                return task
            result = self.resources._change(revision, change)
            self._due.pop(identifier, None)
            self._schedule_errors.pop(identifier, None)
            if enabled:
                self._ensure_scheduler()
            return result

    def credential_preview(self, kind, identifier, *, history_offset=0):
        with self._lock:
            state = self.resources.read()
            view = rotation_view(self.resources, state, kind, identifier, self._read_runs(), history_offset=history_offset)
            if self._closed:
                view["blockers"].append("采集服务正在停止。")
            if self._jobs:
                view["blockers"].append("仍有采集执行、排队或停止中任务，请结束后轮换。")
            if self.legacy and self.legacy.scheduler_status().get("running"):
                view["blockers"].append("旧考勤计划仍启用，请先停用后轮换。")
            view["can_rotate"] = not view["blockers"]
            return view

    def rotate_credential(self, kind, identifier, body, actor):
        # Maintenance excludes new starts, queued workers, subscriptions, previews,
        # ordinary edits and old attendance. Never stop another job implicitly.
        with activity.maintenance(), self._lock:
            view = self.credential_preview(kind, identifier)
            if view["blockers"]:
                raise CollectionConflict("；".join(view["blockers"]))
            return commit_rotation(self.resources, kind, identifier, body, actor, self._read_runs())

    def _ensure_scheduler(self):
        if self._scheduler_thread is None:
            self._scheduler_thread = Thread(target=self._scheduler_loop, name="jev-collection-plan", daemon=True)
            self._scheduler_thread.start()

    def _scheduler_loop(self):
        while not self._scheduler_stop.wait(1):
            try:
                self.tick()
            except Exception:  # noqa: BLE001 - keep scheduler alive without logging secrets
                with self._lock:
                    self._schedule_errors["_service"] = "读取采集计划失败，请检查核心数据库。"

    def tick(self, now=None):
        """Wait for the next interval/calendar slot; never replay a missed backlog."""
        now = now or datetime.now(UTC)
        with self._lock:
            if self._closed:
                return
            tasks = self.resources.read()["tasks"]
            for identifier, task in tasks.items():
                if not self._supported_task(task) or not task.get("schedule_enabled") or task.get("archived") or not task["releases"]:
                    self._due.pop(identifier, None)
                    continue
                release = task["releases"][-1]
                plan = release["definition"]["execution"]
                if plan.get("invocation") != "schedule":
                    continue
                due = self._due.setdefault(identifier, next_due(plan, now))
                if now < due:
                    continue
                self._due[identifier] = next_due(plan, now)
                try:
                    options = {}
                    if "schedule_principal" in task:
                        scheduled_actor = resolve_binding(task["schedule_principal"])
                        if scheduled_actor is None:
                            raise CollectionAuthorizationError()
                        options["actor"] = scheduled_actor
                    self.start(identifier, release["version"], trigger="schedule", **options)
                    self._schedule_errors.pop(identifier, None)
                except CollectionAuthorizationError:
                    self._schedule_errors[identifier] = "计划授权已失效：账户停用或任务/来源/目标权限已撤销；本周期未采集。"
                except ValueError:
                    self._schedule_errors[identifier] = "本次计划未提交：任务执行中、旧采集未停止或目标不可用；下个周期再检查。"

    def schedule_status(self):
        with self._lock:
            return {"next_due": {k: v.isoformat() for k, v in self._due.items()},
                    "errors": dict(self._schedule_errors)}

    def close(self):
        with self._lock:
            self._closed = True
            for job in self._jobs.values():
                job["cancel"].set()
        self.backups.close()
        self._scheduler_stop.set()
        if self._scheduler_thread is not None:
            self._scheduler_thread.join(timeout=3)
        # Let queued workers record cancellation; never close the core DB first.
        self._pool.shutdown(wait=True, cancel_futures=False)


    def database_progress(self, identifier):
        task = self.resources.read()["tasks"].get(identifier)
        if not task or task["draft"]["source"]["kind"] != "database.reader":
            raise ValueError("数据库采集任务不存在。")
        return self.progress_store.public(identifier)

    def reset_database_progress(self, identifier, revision, progress_revision, confirm):
        if not confirm:
            raise ValueError("请确认重置进度；目标现有记录保留，下次将重新读取。")
        with activity.maintenance(), self._lock:
            if any(job["task_id"] == identifier for job in self._jobs.values()):
                raise CollectionConflict("请先停止该采集任务。")
            state = self.resources.read()
            if state["revision"] != revision:
                raise CollectionConflict("任务配置已变化，请重新读取。")
            self.database_progress(identifier)
            if state["tasks"][identifier].get("archived"):
                raise CollectionConflict("归档任务进度只读，不能重置。")
            if state["tasks"][identifier].get("schedule_enabled"):
                raise CollectionConflict("请先停用计划，再重置采集进度。")
            self.progress_store.save(identifier, progress_revision, {"after": None, "scan": None, "reset_at": timestamp()})
            return self.progress_store.public(identifier) | {"target_rows_deleted": False}

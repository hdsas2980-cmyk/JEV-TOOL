"""Object-authorized collection management; no public exports or source writes."""
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import Field, TypeAdapter

from ..security import Session, require_admin
from .activity import CollectionBusy, activity, collection_work
from .authorization import (
    checkpoint_visible,
    identity,
    policy,
    require_collection,
    visible,
)
from .backup_scheduler import BackupDefinition
from .catalog import capability, catalog, task_supported
from .checkpoints import EditorCheckpoint
from .contracts import (
    Contract,
    Identifier,
    Ref,
    Source,
    SourceQuery,
    TaskDefinition,
)
from .credentials import Kind, Rotation, audit_page
from .database_preview import DatabasePreviewRequest
from .database_preview import preview as preview_database
from .database_source import DatabaseConnection
from .domains import RESOURCE, SOURCES, Domain, available_domains, run_kind, task_kind
from .dingtalk_people import PeopleRequest, discover
from .dingtalk_preview import PreviewRequest
from .dingtalk_preview import preview as preview_dingtalk
from .principals import PrincipalDefinition, PrincipalId
from .repository import CollectionConflict, CollectionRepository
from .resources import Application, Resources, Target
from .target_schema import TableSchema

router = APIRouter(prefix="/v1/collection", dependencies=[Depends(require_collection)])


class SaveDraft(Contract):
    expected_revision: int = Field(ge=0, strict=True)
    definition: TaskDefinition
    checkpoint_id: Ref | None = None
    source_confirmation: str | None = Field(default=None, min_length=1, max_length=80)


class Revision(Contract):
    expected_revision: int = Field(ge=0, strict=True)




def repo(request):
    return CollectionRepository(request.app.state.kingdee_service.store)


def operation(call):
    try:
        return call()
    except (CollectionConflict, CollectionBusy) as error:
        raise HTTPException(409, str(error)) from None
    except ValueError as error:
        raise HTTPException(422, str(error)) from None


@router.get("/adapters")
def adapters(domain: Domain | None = None):
    return {"items": [a for a in catalog() if not domain or a["id"] == SOURCES[domain]], "schema_version": 1}


@router.get("/tasks")
def tasks(request: Request, archived: bool = False, domain: Domain | None = None):
    state = repo(request).read()
    items = [v for v in state["tasks"].values() if task_supported(v)
             and (not domain or task_kind(v) == SOURCES[domain])
             and bool(v.get("archived")) == archived and visible(request, "tasks", v["id"])]
    allowed = {v["id"] for v in items}
    schedule = request.app.state.collection_service.schedule_status()
    return {"revision": state["revision"], "items": items,
            "retirement_pending": retired_metadata_pending(request),
            "schedule": {key: {k: v for k, v in values.items() if k in allowed or (k == "_service" and identity(request).role == "admin")} for key, values in schedule.items()},
            "checkpoints": [] if archived else [v for v in state.get("checkpoints", {}).values() if capability(v.get("editor", {}).get("kind")) and (not domain or v["editor"]["kind"] == SOURCES[domain]) and checkpoint_visible(request, v)]}


def retired_metadata_pending(request):
    if identity(request).role != "admin":
        return False
    from .mqtt_retirement import MqttRetirement
    return MqttRetirement(repo(request).store).preview()["has_retired_data"]


@router.post("/tasks", status_code=201)
def create_task(request: Request, body: SaveDraft):
    return operation(lambda: save_confirmed_draft(request, body))


@router.put("/tasks/item")
def save_task(request: Request, identifier: str, body: SaveDraft):
    if identifier not in repo(request).read()["tasks"]:
        raise HTTPException(404, "任务不存在。")
    return operation(lambda: save_confirmed_draft(request, body, identifier))


def save_confirmed_draft(request, body, identifier=None):
    repository = repo(request)
    # Legacy API drafts remain possible; no claim of source verification is made.
    # Web sends its ephemeral evidence, and cannot silently downgrade an expired receipt.
    if body.source_confirmation is not None:
        request.app.state.collection_service.source_confirmations.verify(
            body.source_confirmation, repository.read(), body.definition.source)
    return repository.save(body.expected_revision, body.definition, identifier, checkpoint_id=body.checkpoint_id)


class SaveCheckpoint(Revision):
    editor: EditorCheckpoint


@router.post("/checkpoints", status_code=201)
def create_checkpoint(request: Request, body: SaveCheckpoint):
    return operation(lambda: repo(request).save_checkpoint(body.expected_revision, body.editor, owner=identity(request).username if identity(request).role == "collection" else None))


@router.put("/checkpoints/item")
def update_checkpoint(request: Request, identifier: str, body: SaveCheckpoint):
    return operation(lambda: repo(request).save_checkpoint(body.expected_revision, body.editor, identifier, owner=identity(request).username if identity(request).role == "collection" else None))


@router.delete("/checkpoints/item")
def delete_checkpoint(request: Request, identifier: str, body: Revision):
    return operation(lambda: repo(request).delete_checkpoint(body.expected_revision, identifier))


@router.post("/tasks/publish")
def publish_task(request: Request, identifier: str, body: Revision):
    return operation(lambda: request.app.state.collection_service.publish(body.expected_revision, identifier, actor=identity(request)))


@router.delete("/tasks/item")
def archive_task(request: Request, identifier: str, body: Revision):
    return operation(lambda: request.app.state.collection_service.archive(body.expected_revision, identifier))


class ArchiveTask(Revision):
    confirm: bool = Field(default=False, strict=True)


@router.post("/tasks/archive")
def retire_task(request: Request, identifier: str, body: ArchiveTask):
    if not body.confirm:
        raise HTTPException(422, "请明确确认归档任务；历史版本、进度和采集数据均保留。")
    return operation(lambda: request.app.state.collection_service.archive(
        body.expected_revision, identifier, confirm=True))


class ConfirmSource(Revision):
    source: Source
    confirm: bool = Field(default=False, strict=True)


@router.post("/source-contract")
def confirm_source(request: Request, body: ConfirmSource):
    return operation(lambda: request.app.state.collection_service.source_confirmations.confirm(
        resource_repo(request), body.source, body.expected_revision, acknowledged=body.confirm))


@router.post("/people/dingtalk")
def discover_dingtalk_people(request: Request, body: PeopleRequest):
    return operation(lambda: discover(resource_repo(request), body))


@router.post("/preview/dingtalk")
def preview_dingtalk_records(request: Request, body: PreviewRequest):
    return operation(lambda: preview_dingtalk(resource_repo(request), body))




@router.post("/preview/database")
def preview_database_records(request: Request, body: DatabasePreviewRequest):
    return operation(lambda: preview_database(resource_repo(request), body))




# Source and target profiles share the same CAS revision as task drafts.


class SaveApplication(Contract):
    expected_revision: int = Field(ge=0, strict=True)
    definition: Application


class SaveTarget(Contract):
    expected_revision: int = Field(ge=0, strict=True)
    definition: Target


class InitializeTarget(Revision):
    confirm: bool = False


def resource_repo(request):
    return Resources(request.app.state.kingdee_service.store)


@router.get("/resources")
def list_resources(request: Request, domain: Domain | None = None):
    result = resource_repo(request).list()
    return {key: value if key == "revision" else [v for v in value
            if (not domain or key in {RESOURCE[domain], "targets"}) and visible(request, key, v["id"])]
            for key, value in result.items()}


@router.put("/applications/item")
def save_application(request: Request, identifier: str, body: SaveApplication):
    # FastAPI path parameters must obey the same identifier rules as task references.
    try:
        TypeAdapter(Ref).validate_python(identifier)
    except ValueError:
        raise HTTPException(422, "配置标识无效。") from None
    return operation(lambda: resource_repo(request).save_resource(body.expected_revision, "applications", identifier, body.definition))


@router.put("/targets/item")
def save_target(request: Request, identifier: str, body: SaveTarget):
    try:
        TypeAdapter(Ref).validate_python(identifier)
    except ValueError:
        raise HTTPException(422, "配置标识无效。") from None
    return operation(lambda: resource_repo(request).save_resource(body.expected_revision, "targets", identifier, body.definition))


@router.delete("/resources/item")
def delete_resource(request: Request, kind: str, identifier: str, body: Revision):
    if kind not in {"applications", "targets", "databases"}:
        raise HTTPException(404, "配置类型不存在。")
    return operation(lambda: resource_repo(request).delete_resource(body.expected_revision, kind, identifier))


@router.post("/targets/test")
@collection_work
def test_target(request: Request, identifier: str):
    return operation(lambda: resource_repo(request).target_store(request.app.state.settings.root, identifier).test())


@router.get("/targets/ddl")
def preview_ddl(request: Request, identifier: str):
    return operation(lambda: resource_repo(request).ddl_preview(request.app.state.settings.root, identifier))


@router.post("/targets/initialize")
def initialize_target(request: Request, identifier: str, body: InitializeTarget):
    if not body.confirm:
        raise HTTPException(422, "请先预览并确认建库建表。")

    def initialize():
        with activity.maintenance():
            resource = resource_repo(request)
            if body.expected_revision != resource.read()["revision"]:
                raise CollectionConflict("配置已变化，请重新预览。")
            attendance = getattr(request.app.state, "attendance_service", None)
            if attendance and attendance.scheduler_status().get("running"):
                raise CollectionConflict("旧考勤计划仍在运行，请先停止计划并确认迁移。")
            result = resource.target_store(request.app.state.settings.root, identifier).initialize()
            return result | {"legacy_target_changed": False, "revision": body.expected_revision}
    return operation(initialize)


class RunTask(Contract):
    version: int = Field(ge=1, strict=True)


@router.post("/tasks/run", status_code=202)
def run_task(request: Request, identifier: str, body: RunTask):
    run = operation(lambda: request.app.state.collection_service.start(identifier, body.version, actor=identity(request)))
    request.state.business_source_kind = run.get("adapter", {}).get("id")
    return run


@router.get("/runs")
def list_runs(request: Request, domain: Domain | None = None):
    items = request.app.state.collection_service.runs()
    tasks = repo(request).read()["tasks"] if domain and any(not r.get("adapter") for r in items) else {}
    return {"items": [r for r in items if (not domain or run_kind(r, tasks) == SOURCES[domain])
                      and visible(request, "tasks", r["task_id"])]}


@router.post("/runs/cancel")
def cancel_run(request: Request, identifier: str):
    return operation(lambda: request.app.state.collection_service.cancel(identifier))


@router.post("/applications/test")
def test_application(request: Request, identifier: str):
    return operation(lambda: resource_repo(request).test_application(identifier))


class ScheduleTask(Revision):
    version: int = Field(ge=1, strict=True)
    enabled: bool = Field(strict=True)


@router.post("/tasks/schedule")
def schedule_task(request: Request, identifier: str, body: ScheduleTask):
    return operation(lambda: request.app.state.collection_service.set_schedule(
        body.expected_revision, identifier, body.version, body.enabled, actor=identity(request)))


class ImportLegacy(Revision):
    fingerprint: str = Field(pattern=r"^[a-f0-9]{64}$")
    confirm: bool = Field(default=False, strict=True)


def legacy_importer(request):
    from .legacy import LegacyImport
    return LegacyImport(request.app.state.kingdee_service.store, request.app.state.settings.root)


@router.get("/legacy/preview")
def preview_legacy(request: Request):
    return operation(lambda: legacy_importer(request).preview())


@router.post("/legacy/import")
def import_legacy(request: Request, body: ImportLegacy):
    return operation(lambda: legacy_importer(request).import_draft(
        body.expected_revision, body.fingerprint, body.confirm))


class TableRequest(Revision):
    table_schema: TableSchema


class InitializeTable(TableRequest):
    confirm: bool = Field(default=False, strict=True)


@router.post("/targets/table/preview")
def preview_generic_table(request: Request, identifier: str, body: TableRequest):
    def preview():
        resource = resource_repo(request)
        state = resource.read()
        if body.expected_revision != state["revision"]:
            raise CollectionConflict("目标配置已变化，请刷新后重新预览。")
        return resource.record_store(request.app.state.settings.root, identifier, body.table_schema, state=state).preview() | {"revision": state["revision"]}
    return operation(preview)


@router.post("/targets/table/initialize")
def initialize_generic_table(request: Request, identifier: str, body: InitializeTable):
    if not body.confirm:
        raise HTTPException(422, "请先预览并明确确认通用目标建表。")

    def initialize():
        with activity.maintenance():
            resource = resource_repo(request)
            state = resource.read()
            if body.expected_revision != state["revision"]:
                raise CollectionConflict("目标配置已变化，请重新预览。")
            attendance = getattr(request.app.state, "attendance_service", None)
            if attendance and attendance.scheduler_status().get("running"):
                raise CollectionConflict("旧考勤计划仍在运行，请先停止后维护采集存储。")
            return resource.record_store(request.app.state.settings.root, identifier, body.table_schema, state=state).initialize() | {"revision": state["revision"], "legacy_target_changed": False}
    return operation(initialize)








class SaveDatabase(Revision):
    definition: DatabaseConnection


@router.put("/databases/item")
def save_database(request: Request, identifier: str, body: SaveDatabase):
    try:
        TypeAdapter(Ref).validate_python(identifier)
    except ValueError:
        raise HTTPException(422, "配置标识无效。") from None
    return operation(lambda: resource_repo(request).save_resource(body.expected_revision, "databases", identifier, body.definition))


@router.post("/databases/test")
@collection_work
def test_database(request: Request, identifier: str):
    return operation(lambda: resource_repo(request).database_reader(identifier).test())


@router.get("/databases/tables")
@collection_work
def database_tables(request: Request, identifier: str):
    return operation(lambda: resource_repo(request).database_reader(identifier).tables())


class DescribeTable(Contract):
    namespace: Identifier | None = None
    table: Identifier


@router.post("/databases/describe")
@collection_work
def database_description(request: Request, identifier: str, body: DescribeTable):
    return operation(lambda: resource_repo(request).database_reader(identifier).describe(body.namespace, body.table))


class DescribeQuery(Revision):
    query: SourceQuery
    confirm: bool = Field(default=False, strict=True)


@router.post("/databases/query/describe")
@collection_work
def database_query_description(request: Request, identifier: str, body: DescribeQuery):
    def discover():
        if not body.confirm:
            raise ValueError("请确认对所选来源执行只读结果字段发现。")
        resources = resource_repo(request)
        state = resources.read()
        if state["revision"] != body.expected_revision:
            raise CollectionConflict("来源配置已变化，请重新载入。")
        result = resources.database_reader(identifier, state=state).describe_query(body.query)
        if resources.read()["revision"] != body.expected_revision:
            raise CollectionConflict("来源配置已变化，发现结果已丢弃。")
        return result
    return operation(discover)


@router.get("/tasks/progress")
def database_progress(request: Request, identifier: str):
    return operation(lambda: request.app.state.collection_service.database_progress(identifier))


class ResetProgress(Revision):
    progress_revision: int = Field(ge=0, strict=True)
    confirm: bool = Field(default=False, strict=True)


@router.post("/tasks/progress/reset")
def reset_database_progress(request: Request, identifier: str, body: ResetProgress):
    return operation(lambda: request.app.state.collection_service.reset_database_progress(
        identifier, body.expected_revision, body.progress_revision, body.confirm))


def legacy_handover(request):
    from .ownership import LegacyHandover
    return LegacyHandover(request.app.state.kingdee_service.store, request.app.state.settings.root,
                          getattr(request.app.state, "attendance_service", None),
                          legacy_retired=getattr(request.app.state, "legacy_attendance_retired", False))


@router.get("/legacy/handover")
def preview_legacy_handover(request: Request):
    return operation(lambda: legacy_handover(request).preview_handover())


@router.post("/legacy/handover")
def transfer_legacy_handover(request: Request, body: ImportLegacy):
    return operation(lambda: legacy_handover(request).transfer(body.expected_revision, body.fingerprint, body.confirm))


@router.get("/resources/credentials")
def credential_preview(request: Request, kind: Kind, identifier: Ref, history_offset: int = Query(default=0, ge=0, le=10000)):
    return operation(lambda: request.app.state.collection_service.credential_preview(kind, identifier, history_offset=history_offset))


@router.post("/resources/credentials/rotate")
def rotate_credential(request: Request, kind: Kind, identifier: Ref, body: Rotation, identity: Annotated[Session, Depends(require_collection)]):
    return operation(lambda: request.app.state.collection_service.rotate_credential(kind, identifier, body, identity.username))


@router.get("/credential-audit")
def list_credential_audit(request: Request, kind: Kind | None = None, offset: int = Query(default=0, ge=0, le=10000)):
    return audit_page(repo(request).read(), kind, offset)


@router.get("/permissions")
def collection_permissions(request: Request):
    actor = identity(request)
    item = policy(request).read()["accounts"].get(actor.principal_id, {}) if actor.role == "collection" else {}
    return {"username": actor.username, "role": actor.role, "owner": actor.role == "admin",
            "domains": list(SOURCES) if actor.role == "admin" else available_domains(
                item.get("grants", []), repo(request).read(), actor.username),
            "grants": item.get("grants", [])}


class SavePrincipal(Revision):
    definition: PrincipalDefinition


class CreatePrincipal(SavePrincipal):
    id: PrincipalId


@router.get("/principals")
def list_principals(request: Request, actor: Annotated[Session, Depends(require_admin)]):
    return policy(request).list(actor)


@router.post("/principals", status_code=201)
def create_principal(request: Request, body: CreatePrincipal, actor: Annotated[Session, Depends(require_admin)]):
    return operation(lambda: policy(request).save(body.expected_revision, body.id, body.definition, actor, create=True))


@router.put("/principals/item")
def update_principal(request: Request, identifier: PrincipalId, body: SavePrincipal, actor: Annotated[Session, Depends(require_admin)]):
    return operation(lambda: policy(request).save(body.expected_revision, identifier, body.definition, actor))


class ArchivePrincipal(Revision):
    confirm: bool = Field(default=False, strict=True)


@router.post("/principals/archive")
def archive_principal(request: Request, identifier: PrincipalId, body: ArchivePrincipal, actor: Annotated[Session, Depends(require_admin)]):
    if not body.confirm:
        raise HTTPException(422, "请确认归档账户，已有令牌将失效，账户标识不再复用。")
    return operation(lambda: policy(request).archive(body.expected_revision, identifier, actor))


class ArchivePrincipalAudit(Revision):
    fingerprint: str = Field(pattern=r"^[a-f0-9]{64}$")
    confirm: bool = Field(default=False, strict=True)


@router.get("/principal-audit/preview")
def preview_principal_audit(request: Request, actor: Annotated[Session, Depends(require_admin)]):
    from .principal_audit import PrincipalAudit
    return operation(lambda: PrincipalAudit(request.app.state.kingdee_service.store).preview(actor))


@router.post("/principal-audit/archive")
def archive_principal_audit(request: Request, body: ArchivePrincipalAudit, actor: Annotated[Session, Depends(require_admin)]):
    from .principal_audit import PrincipalAudit
    return operation(lambda: PrincipalAudit(request.app.state.kingdee_service.store).archive(
        body.expected_revision, body.fingerprint, body.confirm, actor))


@router.get("/principal-audit")
def list_principal_audit(request: Request, actor: Annotated[Session, Depends(require_admin)],
                         archive_id: str | None = Query(default=None, pattern=r"^[a-f0-9]{32}$"),
                         offset: int = Query(default=0, ge=0, le=10000)):
    from .principal_audit import PrincipalAudit
    return operation(lambda: PrincipalAudit(request.app.state.kingdee_service.store).page(actor,archive_id=archive_id,offset=offset))


class RetireMqtt(Contract):
    fingerprint: str = Field(pattern=r"^[a-f0-9]{64}$")
    confirm: bool = Field(default=False, strict=True)


@router.get("/maintenance/retired-mqtt")
def preview_retired_mqtt(request: Request):
    from .mqtt_retirement import MqttRetirement
    return operation(lambda: MqttRetirement(repo(request).store).preview())


@router.post("/maintenance/retired-mqtt")
def retire_mqtt_metadata(request: Request, body: RetireMqtt):
    from .mqtt_retirement import MqttRetirement
    return operation(lambda: MqttRetirement(repo(request).store).apply(
        body.fingerprint, confirm=body.confirm, actor=identity(request).username))


class BackupTarget(Revision):
    confirm: bool = Field(default=False, strict=True)


@router.get("/targets/backup")
def preview_target_backup(request: Request, identifier: Ref):
    from .backups import preview
    return operation(lambda: preview(resource_repo(request), identifier))


@router.post("/targets/backup")
def backup_target(request: Request, identifier: Ref, body: BackupTarget):
    from .backups import create
    return operation(lambda: create(repo(request).store, request.app.state.settings.root,
        identifier, body.expected_revision, confirm=body.confirm))


class ArchivePublicReceipt(Contract):
    fingerprint: str = Field(pattern=r"^[a-f0-9]{64}$")
    confirm: bool = Field(default=False, strict=True)
    note: str = Field(min_length=1, max_length=200)
    target_reviewed: bool = Field(default=False, strict=True)


@router.get("/public-receipts")
def list_public_receipts(request: Request, actor: Annotated[Session, Depends(require_admin)],
                         domain: Domain | None = None,
                         after: str | None = Query(default=None, pattern=r"^[a-f0-9]{32}$"),
                         run_id: str | None = Query(default=None, pattern=r"^[a-f0-9]{32}$")):
    from .receipt_management import page
    return operation(lambda: page(request.app.state.collection_service, actor, after=after, run_id=run_id, domain=domain))


@router.get("/public-receipts/item")
def public_receipt_detail(request: Request, run_id: str, actor: Annotated[Session, Depends(require_admin)]):
    from .receipt_management import detail
    return operation(lambda: detail(request.app.state.collection_service, actor, run_id))


@router.post("/public-receipts/archive")
def archive_public_receipt(request: Request, run_id: str, body: ArchivePublicReceipt,
                           actor: Annotated[Session, Depends(require_admin)]):
    from .receipt_management import archive
    return operation(lambda: archive(request.app.state.collection_service, actor, run_id, body.fingerprint,
                                     confirm=body.confirm, note=body.note, target_reviewed=body.target_reviewed))


class SaveBackupPlan(Revision):
    definition: BackupDefinition


class EnableBackupPlan(Revision):
    enabled: bool = Field(strict=True)
    confirm: bool = Field(default=False, strict=True)


class RunBackupPlan(Revision):
    confirm: bool = Field(default=False, strict=True)


@router.get('/backup-plan')
def collection_backup_plan(request: Request, actor: Annotated[Session, Depends(require_admin)]):
    return operation(lambda: request.app.state.collection_service.backups.read(actor))


@router.put('/backup-plan')
def save_collection_backup_plan(request: Request, body: SaveBackupPlan, actor: Annotated[Session, Depends(require_admin)]):
    return operation(lambda: request.app.state.collection_service.backups.save(body.expected_revision, body.definition, actor))


@router.post('/backup-plan/enable')
def enable_collection_backup_plan(request: Request, body: EnableBackupPlan, actor: Annotated[Session, Depends(require_admin)]):
    return operation(lambda: request.app.state.collection_service.backups.enable(body.expected_revision, body.enabled, body.confirm, actor))


@router.post('/backup-plan/run', status_code=202)
def run_collection_backup_plan(request: Request, body: RunBackupPlan, actor: Annotated[Session, Depends(require_admin)]):
    return operation(lambda: request.app.state.collection_service.backups.start(body.expected_revision, body.confirm, actor))


@router.post('/backup-pairs/verify')
def verify_collection_backup_pair(request: Request, identifier: str, actor: Annotated[Session, Depends(require_admin)]):
    return operation(lambda: request.app.state.collection_service.backups.verify(identifier, actor))

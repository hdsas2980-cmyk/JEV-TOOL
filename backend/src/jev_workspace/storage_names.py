"""Logical backup keys are engine independent. Only the SQL Server core uses dbo.JEV_* tables."""

import re

MSSQL_TABLES = {
    "attendance_sync_jobs": "JEV_AttendanceSyncJobs",
    "attendance_people": "JEV_AttendancePeople",
    "attendance_records": "JEV_AttendanceRecords",
    "gateway_logs": "JEV_GatewayLogs",
    "gateway_objects": "JEV_GatewayObjects",
    "integration_runs": "JEV_IntegrationRuns",
    "integration_preparations": "JEV_IntegrationPreparations",
    "integration_preview_leases": "JEV_IntegrationPreviewLeases",
    "integration_readonly_tasks": "JEV_IntegrationReadOnlyTasks",
    "integration_test_evidence": "JEV_IntegrationTestEvidence",
    "integration_trigger_claims": "JEV_IntegrationTriggerClaims",
    "integration_trigger_keys": "JEV_IntegrationTriggerKeys",
    "kingdee_outbox": "JEV_KingdeeOutbox",
    "kingdee_settings": "JEV_KingdeeSettings",
    "_jev_sequence_counters": "JEV_SequenceCounters",
}
LOGICAL = {physical: logical for logical, physical in MSSQL_TABLES.items()}


def physical(name):
    return MSSQL_TABLES.get(name, name)


def logical(name):
    # Never let an unprefixed physical object impersonate a registered table.
    return LOGICAL.get(name, "unregistered:" + name if name in MSSQL_TABLES else name)


# Only applied to JEV repository SQL, never to user/source SQL. Skip values and comments.
_TOKEN = re.compile(
    r"'(?:(?:'')|[^'])*'|--[^\n]*|/\*.*?\*/|\b[A-Za-z_][A-Za-z_0-9]*\b", re.DOTALL
)


def repository_sql(statement):
    return _TOKEN.sub(lambda m: physical(m.group()), statement)

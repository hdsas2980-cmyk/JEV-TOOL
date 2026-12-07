"""Lossless omission of redundant published-task drafts; no new storage format."""

from copy import deepcopy

from .configuration import IntegrationConfigurations


def compact_task_setting(name: str, value: dict) -> dict:
    """Return a compact value only when every exposed draft value is unchanged.

    Published configuration remains untouched. A dirty/unpublished/partial draft
    is independent state, not garbage. No field catalog is trimmed or redefined.
    The legacy missing-draft fallback remains the representation on disk.
    """
    if not name.startswith("integration-config:") or not isinstance(value, dict):
        return value
    release = value.get("_release")
    if not isinstance(release, dict) or release.get("schema") != 1 or release.get("published") is not True:
        return value
    if not isinstance(release.get("draft"), dict) or not release["draft"]:
        return value
    compact = deepcopy(value)
    del compact["_release"]["draft"]
    try:
        before = IntegrationConfigurations._draft_view(value)
        after = IntegrationConfigurations._draft_view(compact)
    except (ValueError, TypeError, KeyError, AttributeError, OverflowError):
        # Invalid/legacy configurations must never be cleaned by inference.
        return value
    return compact if before == after else value

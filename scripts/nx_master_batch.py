"""Maintenance-only first binding, one reviewed ledger at a time. No environment loader.

The caller supplies an isolated KingdeeService, not connection details. See the lab
and docs/development/NX-JEV-2027共享主档首次绑定-20261217.md.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from tempfile import gettempdir

from jev_workspace.core.integrations.master_batch import (
    Stop,
    fingerprint,
    require,
    routing,
    run,
    scope_pin,
)

__all__ = ["fingerprint", "main", "routing", "run", "scope_pin"]


def _unique_object(pairs):
    result = dict(pairs)
    require(len(result) == len(pairs), "duplicate_json_key")
    return result


def _open_test_db(path):
    """Existing disposable SQLite only. Never initialize, discover or migrate a runtime."""
    from jev_workspace.core.integrations.kingdee.client import (
        KingdeeClient,
        KingdeeConnection,
    )
    from jev_workspace.core.kingdee.storage import KingdeeStore
    from jev_workspace.core.services.kingdee import KingdeeService

    db = path.resolve(strict=True)
    require(
        db.is_file()
        and db.is_relative_to(Path(gettempdir()).resolve())
        and db.suffix == ".db",
        "isolated_db_required",
    )
    # Explicitly unconfigured legacy client: no implicit process-wide account.
    client = KingdeeClient(connection=KingdeeConnection("", "", "", ""))
    return KingdeeService(KingdeeStore(db, initialize=False), client=client)


def main(argv=None, *, service=None):
    """CLI or caller-owned maintenance service. The caller closes an injected service."""
    parser = argparse.ArgumentParser(
        description="First binding in an isolated test ledger only.", allow_abbrev=False
    )
    if service is None:
        parser.add_argument(
            "--test-db",
            required=True,
            type=Path,
            help="existing isolated .db under OS temp",
        )
    parser.add_argument("--manifest", required=True, type=Path)
    parser.add_argument("--checkpoint", required=True, type=Path)
    parser.add_argument(
        "--mode",
        choices=["preflight", "seed", "deliver", "reconcile"],
        default="preflight",
    )
    parser.add_argument("--limit", type=int, default=1)
    parser.add_argument("--confirm")
    parser.add_argument(
        "--allow-test-save",
        action="store_true",
        help="required only for deliver, never Submit/Audit",
    )
    args = parser.parse_args(argv)
    owned = service is None
    try:
        require(
            args.allow_test_save == (args.mode == "deliver"), "explicit_save_required"
        )
        require(
            (args.mode in {"deliver", "seed"}) == bool(args.confirm),
            "confirmation_required",
        )
        manifest = json.loads(
            args.manifest.read_text(encoding="utf-8-sig"),
            object_pairs_hook=_unique_object,
        )
        if owned:
            service = _open_test_db(args.test_db)
        try:
            report = run(
                service,
                manifest,
                args.checkpoint,
                mode=args.mode,
                confirm=args.confirm,
                limit=args.limit,
            )
        finally:
            if owned:
                service.close()
    except Exception as exc:  # noqa: BLE001 - do not echo file, configuration or upstream errors
        report = {"status": str(exc) if isinstance(exc, Stop) else "maintenance_error"}
    print(json.dumps(report, ensure_ascii=True))
    return 0 if report["status"] in {"verified", "ready", "reconcile_required"} else 2


if __name__ == "__main__":
    raise SystemExit(main())

"""Preview by default; --apply requires a fresh backup. No real business calls."""
import argparse
import json
from pathlib import Path

from jev_workspace.integration_storage_maintenance import compact_database


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--database', required=True)
    parser.add_argument('--apply', action='store_true')
    parser.add_argument('--backup')
    parser.add_argument('--vacuum', action='store_true')
    parser.add_argument('--report', required=True)
    args = parser.parse_args()
    if args.apply and not args.backup:
        parser.error('--apply requires --backup')
    report = compact_database(args.database, apply=args.apply, backup=args.backup, vacuum=args.vacuum)
    path = Path(args.report)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps({k: v for k, v in report.items() if not k.endswith('_tables')}, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()

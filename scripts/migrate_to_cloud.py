"""Copy your local nutrition data (SQLite + photos) into another database.

    python scripts/migrate_to_cloud.py --target <DATABASE_URL>

What it does:

1. Brings the target's schema up to date (the same migrations the app runs).
2. Copies every table. Rows are matched on their id: rows the target doesn't
   have are added, identical rows are left alone. So running it twice is safe:
   the second run adds nothing.
3. Copies the photos your foods use into the target's ``food_photos`` table,
   shrunk to at most 800 px / about 100 KB each. Photos already there are skipped.
4. Prints row and photo counts before and after.

Your local data is only read. (One exception: a local database from before
migrations existed gets the same one-time upgrade the app does at startup.)

If the target already holds *different* data under the same ids (for example
the app was started on it once and created its example foods), nothing is
written and you are told so. Then choose:
    --overwrite     your local copy wins for those rows
    --keep-target   leave those rows as they are in the target

Other options:
    --source URL    copy from another database (default: the local SQLite file)
    --images DIR    photo folder (default: data/food_images)
    --dry-run       show what would happen without writing anything

The copying itself lives in ``nutrition/backup.py``.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from nutrition.backup import MigrationError, migrate  # noqa: E402,F401


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Copy the local nutrition database and photos into another database.")
    parser.add_argument("--target", required=True, help="DATABASE_URL of the database to fill")
    parser.add_argument("--source", help="copy from this URL instead of the local SQLite file")
    parser.add_argument("--images", help="photo folder (default: data/food_images)")
    parser.add_argument("--overwrite", action="store_true",
                        help="where ids clash, the local copy wins")
    parser.add_argument("--keep-target", action="store_true",
                        help="where ids clash, leave the target's rows alone")
    parser.add_argument("--dry-run", action="store_true", help="change nothing, just report")
    args = parser.parse_args(argv)
    try:
        migrate(args.target, args.source, args.images, args.overwrite, args.keep_target,
                args.dry_run)
    except MigrationError as exc:
        print(f"\nStopped: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

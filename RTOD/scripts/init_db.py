"""Create or upgrade the database schema.

Usage:
    python scripts/init_db.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from backend.db.connection import DatabasePool  # noqa: E402


def main() -> int:
    if DatabasePool.initialize():
        print("Database schema is ready.")
        return 0
    print("Could not reach the database — check DB_* settings in .env")
    return 1


if __name__ == "__main__":
    sys.exit(main())

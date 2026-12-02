#!/usr/bin/env python3
"""Initialize and seed the Optimus PostgreSQL/SQLite database cleanly.

Usage (from repository root):
    cd backend && uv run python ../db/postgres/03_seed_optimus.py
    cd backend && uv run python ../db/postgres/03_seed_optimus.py --reset
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BACKEND_DIR = ROOT / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from sqlalchemy import inspect, text
from sqlmodel import Session, SQLModel

from app.db import engine, init_db
from app.seed import seed


def main() -> None:
    parser = argparse.ArgumentParser(description="Initialize schema and seed Optimus database.")
    parser.add_argument(
        "--reset",
        action="store_true",
        help="Drop and recreate all Optimus tables before reseeding (DESTRUCTIVE).",
    )
    args = parser.parse_args()

    if args.reset:
        print(f"[RESET] Dropping all tables on {engine.dialect.name} ({engine.url.render_as_string(hide_password=True)})...")
        SQLModel.metadata.drop_all(engine)

    print(f"[INIT] Ensuring schema & migrations on {engine.dialect.name}...")
    init_db()

    print("[SEED] Running idempotent Optimus seed (users, teams, CMDB apps, ITSM/Dynatrace data, skills, agents, providers, vault)...")
    with Session(engine) as session:
        seed(session)

    inspector = inspect(engine)
    tables = sorted(inspector.get_table_names())
    print(f"[OK] Ready with {len(tables)} tables:")
    with engine.connect() as conn:
        for tbl in tables:
            cnt = conn.execute(text(f'SELECT COUNT(*) FROM "{tbl}"')).scalar()
            print(f"  - {tbl:<22} {cnt} rows")


if __name__ == "__main__":
    main()

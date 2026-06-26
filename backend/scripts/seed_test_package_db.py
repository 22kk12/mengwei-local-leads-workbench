from __future__ import annotations

import argparse
from pathlib import Path

from sqlalchemy.orm import sessionmaker

from app.db.init_db import init_db
from app.db.session import build_engine
from app.models import LICENSE_ROLE_CLIENT, LICENSE_STATUS_UNUSED, LicenseCode


SEED_LICENSES = (
    {
        "code": "2WRA-R23R-P8ES-JSFG",
        "customer_name": "朋友测试机",
        "plan_name": "friend-test",
        "notes": "朋友测试包专用激活码",
    },
    {
        "code": "NAG3-TX2J-NB3U-NP88",
        "customer_name": "测试备用",
        "plan_name": "friend-test",
        "notes": "朋友测试包备用激活码",
    },
)


def seed_database(database_path: Path) -> None:
    database_path.parent.mkdir(parents=True, exist_ok=True)
    database_url = f"sqlite:///{database_path.as_posix()}"
    engine = build_engine(database_url, sql_echo=False)
    init_db(bind_engine=engine)
    session_factory = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)

    with session_factory() as db:
        existing_by_code = {
            record.code: record
            for record in db.query(LicenseCode).all()
        }

        for payload in SEED_LICENSES:
            record = existing_by_code.get(payload["code"])
            if record is None:
                record = LicenseCode(
                    code=payload["code"],
                    customer_name=payload["customer_name"],
                    plan_name=payload["plan_name"],
                    role=LICENSE_ROLE_CLIENT,
                    status=LICENSE_STATUS_UNUSED,
                    max_devices=1,
                    bound_devices=[],
                    notes=payload["notes"],
                )
                db.add(record)
                continue

            record.customer_name = payload["customer_name"]
            record.plan_name = payload["plan_name"]
            record.role = LICENSE_ROLE_CLIENT
            record.status = LICENSE_STATUS_UNUSED
            record.max_devices = 1
            record.bound_devices = []
            record.activated_at = None
            record.last_verified_at = None
            record.notes = payload["notes"]
            db.add(record)

        db.commit()

    engine.dispose()


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("database_path", help="Target SQLite database file path")
    args = parser.parse_args()
    seed_database(Path(args.database_path).resolve())


if __name__ == "__main__":
    main()

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy.orm import sessionmaker

from app.db.base import Base
from app.db.session import build_engine
from app.models import Merchant, SocialAccount, LocalTask


def build_sqlite_session_factory(database_file: Path):
    engine = build_engine(f"sqlite:///{database_file.as_posix()}", sql_echo=False)
    Base.metadata.create_all(engine)
    return engine, sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)


def seed_channels_task(
    session_factory,
    *,
    status: str,
    create_video_file: bool = False,
    base_dir: Path | None = None,
    edit_settings: dict | None = None,
) -> tuple[int, int, Path] | int:
    timestamp = datetime.now(timezone.utc).timestamp()
    merchant_name = f"channels-merchant-{timestamp}"
    account_uid = f"channels-account-{timestamp}"
    video_path = (base_dir or Path.cwd()) / f"channels-video-{int(timestamp * 1000)}.mp4"
    if create_video_file:
        video_path.write_bytes(b"channels-video")

    with session_factory() as db:
        merchant = Merchant(name=merchant_name)
        account = SocialAccount(
            merchant=merchant,
            platform="wechat_channels_web",
            account_uid=account_uid,
            target_city="Nanjing",
            area_keyword="Jianye",
            auth_status="connected",
        )
        task = LocalTask(
            account=account,
            original_video_path=str(video_path),
            obfuscated_video_path=str(video_path),
            fission_text="Channels publish text",
            target_city="Nanjing",
            target_zone_tag="Jianye",
            target_poi_name="Nanjing IFC",
            status=status,
            edit_settings=edit_settings or {},
        )
        db.add(task)
        db.commit()
        db.refresh(task)

        if create_video_file:
            return task.id, account.id, video_path
        return task.id

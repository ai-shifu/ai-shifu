"""Persist the shared image budget when Redis is disabled."""

from __future__ import annotations

from typing import TYPE_CHECKING

from flaskr.dao import db
from flaskr.dao.uow import autonomous_unit_of_work
from sqlalchemy import Column, Integer, String, case, select
from sqlalchemy.dialects.mysql import insert as mysql_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert

if TYPE_CHECKING:
    from flask import Flask


class ImageUploadCounter(db.Model):
    """Store the latest UTC hour's attempt count for an account and upload type."""

    __tablename__ = "sys_image_upload_counters"

    user_bid = Column(String(36), primary_key=True)
    purpose = Column(String(16), primary_key=True)
    window_hour = Column(Integer, nullable=False)
    attempt_count = Column(Integer, nullable=False)


def increment_image_upload_counter(
    app: Flask, user_bid: str, purpose: str, hour: int
) -> int:
    """Charge an attempt independently of any later upload or caller rollback."""
    table = ImageUploadCounter.__table__
    values = {
        "user_bid": user_bid,
        "purpose": purpose,
        "window_hour": hour,
        "attempt_count": 1,
    }
    new_window = table.c.window_hour < hour
    attempt_count = case((new_window, 1), else_=table.c.attempt_count + 1)
    window_hour = case((new_window, hour), else_=table.c.window_hour)

    with autonomous_unit_of_work(app):
        if db.engine.dialect.name == "sqlite":
            statement = (
                sqlite_insert(table)
                .values(**values)
                .on_conflict_do_update(
                    index_elements=[table.c.user_bid, table.c.purpose],
                    set_={"attempt_count": attempt_count, "window_hour": window_hour},
                )
            )
        else:
            # MySQL evaluates assignments in order. Use the previous hour to
            # decide whether to reset the count before updating the hour.
            statement = (
                mysql_insert(table)
                .values(**values)
                .on_duplicate_key_update(
                    [("attempt_count", attempt_count), ("window_hour", window_hour)]
                )
            )
        db.session.execute(statement)
        # The upsert holds the row lock until commit, so each worker reads its
        # own increment even when several requests arrive together.
        return db.session.execute(
            select(table.c.attempt_count).where(
                table.c.user_bid == user_bid, table.c.purpose == purpose
            )
        ).scalar_one()

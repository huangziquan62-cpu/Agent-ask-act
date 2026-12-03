import sqlite3
from contextlib import closing
from datetime import date, datetime
from pathlib import Path
from typing import Literal, cast

from ..domain import Event


def _open_database(path: Path, mode: Literal["ro", "rw"]) -> sqlite3.Connection:
    connection = sqlite3.connect(f"{path.resolve().as_uri()}?mode={mode}", uri=True)
    connection.row_factory = sqlite3.Row
    return connection


def _parse_timestamp(value: str) -> datetime:
    try:
        timestamp = datetime.fromisoformat(value)
        if timestamp.tzinfo is None and timestamp.isoformat(timespec="minutes") == value:
            return timestamp
    except (TypeError, ValueError):
        pass
    raise ValueError("Expected a timestamp in YYYY-MM-DDTHH:MM format")


def seed(path: Path, events: list[Event]) -> None:
    for event in events:
        if _parse_timestamp(event["end"]) < _parse_timestamp(event["start"]):
            raise ValueError(f"Event ends before it starts: {event['id']}")

    with path.open("xb"):
        pass
    try:
        with closing(_open_database(path, "rw")) as connection, connection:
            connection.execute("BEGIN")
            connection.execute(
                """
                CREATE TABLE events (
                    id TEXT PRIMARY KEY NOT NULL,
                    title TEXT NOT NULL,
                    start TEXT NOT NULL,
                    "end" TEXT NOT NULL
                )
                """
            )
            connection.executemany(
                'INSERT INTO events (id, title, start, "end") VALUES (:id, :title, :start, :end)',
                events,
            )
    except Exception:
        path.unlink()
        raise


def snapshot(path: Path) -> list[Event]:
    with closing(_open_database(path, "ro")) as connection:
        rows = connection.execute("SELECT * FROM events ORDER BY id")
        return [cast(Event, dict(row)) for row in rows]


def search_events(path: Path, day: str, title: str) -> list[Event]:
    try:
        if date.fromisoformat(day).isoformat() != day:
            raise ValueError
    except (TypeError, ValueError):
        raise ValueError("Expected a date in YYYY-MM-DD format") from None

    with closing(_open_database(path, "ro")) as connection:
        rows = connection.execute(
            "SELECT * FROM events WHERE substr(start, 1, 10) = ? AND title = ? ORDER BY start, id",
            (day, title),
        )
        return [cast(Event, dict(row)) for row in rows]


def update_event(path: Path, event_id: str, new_start: str) -> Event:
    start = _parse_timestamp(new_start)
    with closing(_open_database(path, "rw")) as connection, connection:
        connection.execute("BEGIN IMMEDIATE")
        row = connection.execute("SELECT * FROM events WHERE id = ?", (event_id,)).fetchone()
        if row is None:
            raise ValueError(f"Unknown event id: {event_id}")

        event = cast(Event, dict(row))
        duration = _parse_timestamp(event["end"]) - _parse_timestamp(event["start"])
        try:
            end = start + duration
        except OverflowError:
            raise ValueError("The updated end time is outside the supported date range") from None

        event["start"] = new_start
        event["end"] = end.isoformat(timespec="minutes")
        connection.execute(
            'UPDATE events SET start = ?, "end" = ? WHERE id = ?',
            (event["start"], event["end"], event_id),
        )
    return event

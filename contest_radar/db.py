from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Literal

from contest_radar.core.dates import KST
from contest_radar.models import (
    Classification,
    Contest,
    ContestStatus,
    RawContest,
    effective_deadline,
)

SCHEMA = """
CREATE TABLE IF NOT EXISTS contests (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    source TEXT NOT NULL,
    source_url TEXT NOT NULL,
    title TEXT NOT NULL,
    organizer TEXT,
    region TEXT NOT NULL,
    category_hint TEXT,
    deadline TEXT,
    event_start TEXT,
    event_end TEXT,
    prize_text TEXT,
    description TEXT NOT NULL,
    classification TEXT,
    status TEXT NOT NULL DEFAULT 'pending_classification',
    forum_thread_id INTEGER,
    card_message_id INTEGER,
    dedupe_key TEXT NOT NULL,
    created_at TEXT NOT NULL,
    image_url TEXT,
    popularity TEXT,
    location TEXT
);
CREATE INDEX IF NOT EXISTS idx_contests_url ON contests(source_url);
CREATE TABLE IF NOT EXISTS responses (
    contest_id INTEGER NOT NULL,
    user_id INTEGER NOT NULL,
    choice TEXT NOT NULL,
    role TEXT,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (contest_id, user_id)
);
CREATE TABLE IF NOT EXISTS projects (
    contest_id INTEGER PRIMARY KEY,
    channel_id INTEGER NOT NULL,
    member_ids TEXT NOT NULL DEFAULT '[]',
    event_ids TEXT NOT NULL DEFAULT '[]',
    dates TEXT NOT NULL DEFAULT '{}',
    result TEXT,
    retrospective TEXT,
    archived_at TEXT
);
CREATE TABLE IF NOT EXISTS fetch_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    source TEXT NOT NULL,
    fetched INTEGER NOT NULL,
    new INTEGER NOT NULL,
    error TEXT,
    ran_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS kv (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS reminders_sent (
    contest_id INTEGER NOT NULL,
    kind TEXT NOT NULL,
    PRIMARY KEY (contest_id, kind)
);
CREATE TABLE IF NOT EXISTS llm_usage (
    ran_at TEXT NOT NULL,
    input_tokens INTEGER NOT NULL,
    output_tokens INTEGER NOT NULL
);
"""

_DATE_COLS = {"deadline", "event_start", "event_end"}
_UPDATABLE = _DATE_COLS | {"title", "organizer", "prize_text", "description", "category_hint",
                                 "image_url", "popularity", "location"}
_POSTER_COLS = ("image_url", "popularity", "location")
_PROJECT_JSON = {"member_ids", "event_ids", "dates"}
_PROJECT_UPDATABLE = _PROJECT_JSON | {"channel_id", "result", "retrospective", "archived_at"}


@dataclass
class Response:
    user_id: int
    choice: Literal["join", "decline"]
    role: str | None


@dataclass
class Project:
    contest_id: int
    channel_id: int
    member_ids: list[int] = field(default_factory=list)
    event_ids: list[int] = field(default_factory=list)
    dates: dict = field(default_factory=dict)
    result: str | None = None
    retrospective: str | None = None
    archived_at: str | None = None


def _now() -> str:
    return datetime.now(KST).isoformat(timespec="microseconds")


def _d(v: date | None) -> str | None:
    return v.isoformat() if v else None


def _pd(v: str | None) -> date | None:
    return date.fromisoformat(v) if v else None


class Repo:
    def __init__(self, path: Path | str):
        if str(path) != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(str(path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA journal_mode=WAL")

    def init_schema(self) -> None:
        with self._conn:
            self._conn.executescript(SCHEMA)
            have = {r["name"] for r in self._conn.execute("PRAGMA table_info(contests)")}
            for col in _POSTER_COLS:
                if col not in have:
                    self._conn.execute(f"ALTER TABLE contests ADD COLUMN {col} TEXT")

    # --- contests ---
    def _contest(self, row: sqlite3.Row) -> Contest:
        cls = row["classification"]
        return Contest(
            source=row["source"], source_url=row["source_url"], title=row["title"],
            organizer=row["organizer"], region=row["region"],
            category_hint=row["category_hint"], deadline=_pd(row["deadline"]),
            event_start=_pd(row["event_start"]), event_end=_pd(row["event_end"]),
            prize_text=row["prize_text"], description=row["description"], id=row["id"],
            classification=Classification.model_validate_json(cls) if cls else None,
            status=row["status"], forum_thread_id=row["forum_thread_id"],
            card_message_id=row["card_message_id"], dedupe_key=row["dedupe_key"],
            created_at=datetime.fromisoformat(row["created_at"]),
            image_url=row["image_url"], popularity=row["popularity"],
            location=row["location"],
        )

    def insert_contest(self, raw: RawContest, dedupe_key: str) -> int:
        with self._conn:
            cur = self._conn.execute(
                "INSERT INTO contests (source, source_url, title, organizer, region,"
                " category_hint, deadline, event_start, event_end, prize_text, description,"
                " dedupe_key, created_at, image_url, popularity, location)"
                " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (raw.source, raw.source_url, raw.title, raw.organizer, raw.region,
                 raw.category_hint, _d(raw.deadline), _d(raw.event_start), _d(raw.event_end),
                 raw.prize_text, raw.description, dedupe_key, _now(),
                 raw.image_url, raw.popularity, raw.location),
            )
        return int(cur.lastrowid)

    def get(self, contest_id: int) -> Contest:
        row = self._conn.execute("SELECT * FROM contests WHERE id=?", (contest_id,)).fetchone()
        if row is None:
            raise KeyError(contest_id)
        return self._contest(row)

    def find_by_url(self, url: str) -> Contest | None:
        row = self._conn.execute(
            "SELECT * FROM contests WHERE source_url=? ORDER BY id LIMIT 1", (url,)).fetchone()
        return self._contest(row) if row else None

    def candidates_by_organizer(self, organizer: str | None) -> list[Contest]:
        if organizer is None:
            rows = self._conn.execute(
                "SELECT * FROM contests WHERE organizer IS NULL ORDER BY id").fetchall()
        else:
            rows = self._conn.execute(
                "SELECT * FROM contests WHERE organizer=? ORDER BY id", (organizer,)).fetchall()
        return [self._contest(r) for r in rows]

    def recent_contests(self, days: int) -> list[Contest]:
        since = (datetime.now(KST) - timedelta(days=days)).isoformat(timespec="microseconds")
        rows = self._conn.execute(
            "SELECT * FROM contests WHERE created_at>=? ORDER BY id", (since,)).fetchall()
        return [self._contest(r) for r in rows]

    def update_fields(self, contest_id: int, **fields: Any) -> None:
        if not fields:
            return
        bad = set(fields) - _UPDATABLE
        if bad:
            raise ValueError(f"cannot update: {sorted(bad)}")
        vals = [_d(v) if k in _DATE_COLS else v for k, v in fields.items()]
        sets = ", ".join(f"{k}=?" for k in fields)
        with self._conn:
            self._conn.execute(f"UPDATE contests SET {sets} WHERE id=?", (*vals, contest_id))

    def set_classification(self, contest_id: int, c: Classification) -> None:
        with self._conn:
            self._conn.execute("UPDATE contests SET classification=? WHERE id=?",
                               (c.model_dump_json(), contest_id))

    def set_status(self, contest_id: int, s: ContestStatus) -> None:
        with self._conn:
            self._conn.execute("UPDATE contests SET status=? WHERE id=?", (s, contest_id))

    def set_post(self, contest_id: int, thread_id: int, message_id: int) -> None:
        with self._conn:
            self._conn.execute(
                "UPDATE contests SET forum_thread_id=?, card_message_id=? WHERE id=?",
                (thread_id, message_id, contest_id))

    def mark_posted(self, contest_id: int, thread_id: int, message_id: int) -> None:
        """카드 위치와 posted 상태를 한 UPDATE로 기록한다(둘 중 하나만 남는 일이 없게)."""
        with self._conn:
            self._conn.execute(
                "UPDATE contests SET forum_thread_id=?, card_message_id=?, status='posted'"
                " WHERE id=?", (thread_id, message_id, contest_id))

    def posted_contest_ids(self) -> list[int]:
        rows = self._conn.execute(
            "SELECT id FROM contests WHERE status='posted' ORDER BY id").fetchall()
        return [r["id"] for r in rows]

    def contests_with_status(self, s: ContestStatus) -> list[Contest]:
        rows = self._conn.execute(
            "SELECT * FROM contests WHERE status=? ORDER BY id", (s,)).fetchall()
        return [self._contest(r) for r in rows]

    def pending_classification(self) -> list[Contest]:
        rows = self._conn.execute(
            "SELECT * FROM contests WHERE status='pending_classification' ORDER BY id"
        ).fetchall()
        return [self._contest(r) for r in rows]

    # --- responses ---
    def upsert_response(self, contest_id: int, user_id: int,
                        choice: Literal["join", "decline"], role: str | None) -> None:
        with self._conn:
            self._conn.execute(
                "INSERT INTO responses (contest_id, user_id, choice, role, updated_at)"
                " VALUES (?,?,?,?,?) ON CONFLICT(contest_id, user_id) DO UPDATE SET"
                " choice=excluded.choice, role=excluded.role, updated_at=excluded.updated_at",
                (contest_id, user_id, choice, role, _now()))

    def responses(self, contest_id: int) -> list[Response]:
        rows = self._conn.execute(
            "SELECT user_id, choice, role FROM responses WHERE contest_id=?"
            " ORDER BY updated_at, user_id", (contest_id,)).fetchall()
        return [Response(r["user_id"], r["choice"], r["role"]) for r in rows]

    # --- projects ---
    def create_project(self, contest_id: int, channel_id: int,
                       member_ids: list[int], dates: dict) -> None:
        with self._conn:
            self._conn.execute(
                "INSERT INTO projects (contest_id, channel_id, member_ids, dates)"
                " VALUES (?,?,?,?)",
                (contest_id, channel_id, json.dumps(member_ids), json.dumps(dates)))

    @staticmethod
    def _project(row: sqlite3.Row | None) -> Project | None:
        if row is None:
            return None
        return Project(
            contest_id=row["contest_id"], channel_id=row["channel_id"],
            member_ids=json.loads(row["member_ids"]), event_ids=json.loads(row["event_ids"]),
            dates=json.loads(row["dates"]), result=row["result"],
            retrospective=row["retrospective"], archived_at=row["archived_at"])

    def get_project(self, contest_id: int) -> Project | None:
        return self._project(self._conn.execute(
            "SELECT * FROM projects WHERE contest_id=?", (contest_id,)).fetchone())

    def get_project_by_channel(self, channel_id: int) -> Project | None:
        return self._project(self._conn.execute(
            "SELECT * FROM projects WHERE channel_id=?", (channel_id,)).fetchone())

    def update_project(self, contest_id: int, **fields: Any) -> None:
        if not fields:
            return
        bad = set(fields) - _PROJECT_UPDATABLE
        if bad:
            raise ValueError(f"cannot update: {sorted(bad)}")
        vals = [json.dumps(v) if k in _PROJECT_JSON else v for k, v in fields.items()]
        sets = ", ".join(f"{k}=?" for k in fields)
        with self._conn:
            self._conn.execute(f"UPDATE projects SET {sets} WHERE contest_id=?",
                               (*vals, contest_id))

    # --- reminders ---
    def reminder_candidates(self, today: date) -> list[tuple[Contest, int, str]]:
        """(공고, 남은 일수, 종류). 4~7일 남으면 d7, 0~3일 남으면 d3를 종류마다 한 번 보낸다.
        정확히 D-7/D-3에 실행되지 않아도(다운타임) 창 안이면 보낸다. d7 창을 놓치고 d3 창에
        들어왔으면 d3만 보낸다. 참여 희망자가 있고 확정 전(posted)인 공고만."""
        rows = self._conn.execute(
            "SELECT * FROM contests c WHERE c.status='posted'"
            " AND EXISTS (SELECT 1 FROM responses r WHERE r.contest_id=c.id"
            " AND r.choice='join') ORDER BY c.id").fetchall()
        out: list[tuple[Contest, int, str]] = []
        for row in rows:
            c = self._contest(row)
            deadline = effective_deadline(c)
            if deadline is None:
                continue
            days = (deadline - today).days
            if 4 <= days <= 7:
                kind = "d7"
            elif 0 <= days <= 3:
                kind = "d3"
            else:
                continue
            sent = self._conn.execute(
                "SELECT 1 FROM reminders_sent WHERE contest_id=? AND kind=?",
                (c.id, kind)).fetchone()
            if not sent:
                out.append((c, days, kind))
        return out

    def mark_reminder(self, contest_id: int, kind: str) -> None:
        with self._conn:
            self._conn.execute(
                "INSERT OR IGNORE INTO reminders_sent (contest_id, kind) VALUES (?,?)",
                (contest_id, kind))

    # --- fetch logs ---
    def log_fetch(self, source: str, fetched: int, new: int, error: str | None) -> None:
        with self._conn:
            self._conn.execute(
                "INSERT INTO fetch_logs (source, fetched, new, error, ran_at)"
                " VALUES (?,?,?,?,?)", (source, fetched, new, error, _now()))

    def consecutive_failures(self, source: str) -> int:
        rows = self._conn.execute(
            "SELECT error FROM fetch_logs WHERE source=? ORDER BY id DESC", (source,)
        ).fetchall()
        n = 0
        for r in rows:
            if r["error"] is None:
                break
            n += 1
        return n

    # --- kv ---
    def kv_get(self, key: str) -> str | None:
        row = self._conn.execute("SELECT value FROM kv WHERE key=?", (key,)).fetchone()
        return row["value"] if row else None

    def kv_set(self, key: str, value: str) -> None:
        with self._conn:
            self._conn.execute(
                "INSERT INTO kv (key, value) VALUES (?,?)"
                " ON CONFLICT(key) DO UPDATE SET value=excluded.value", (key, value))

    def kv_delete(self, key: str) -> None:
        with self._conn:
            self._conn.execute("DELETE FROM kv WHERE key=?", (key,))

    def is_first_run(self) -> bool:
        return self.kv_get("first_run_done") is None

    # --- llm usage ---
    def add_llm_usage(self, input_tokens: int, output_tokens: int) -> None:
        with self._conn:
            self._conn.execute(
                "INSERT INTO llm_usage (ran_at, input_tokens, output_tokens) VALUES (?,?,?)",
                (_now(), input_tokens, output_tokens))

    def llm_usage_since(self, dt: datetime) -> tuple[int, int]:
        # naive는 KST로 간주, aware는 KST로 변환해 저장 형식과 맞춘다.
        dt = dt.replace(tzinfo=KST) if dt.tzinfo is None else dt.astimezone(KST)
        row = self._conn.execute(
            "SELECT COALESCE(SUM(input_tokens),0) i, COALESCE(SUM(output_tokens),0) o"
            " FROM llm_usage WHERE ran_at>=?", (dt.isoformat(timespec="microseconds"),)
        ).fetchone()
        return int(row["i"]), int(row["o"])

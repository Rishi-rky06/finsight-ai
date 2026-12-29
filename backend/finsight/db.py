"""MongoDB access. Collections: sessions, documents, facts, evidence, events, scans, watched."""

import re
from datetime import datetime
from typing import Any

import structlog
from pymongo import ASCENDING, DESCENDING, AsyncMongoClient
from pymongo.asynchronous.database import AsyncDatabase
from pymongo.errors import DuplicateKeyError

from finsight.config import ToolSettings, get_settings
from finsight.schemas import now

log = structlog.get_logger()
EVENT_TTL_SECONDS = 30 * 24 * 3600
_SECRET = re.compile(r"(AIza[\w-]{20,}|gsk_\w{20,}|nvapi-[\w-]{20,}|sk-[\w-]{20,}|tvly-[\w-]{10,}|Bearer\s+\S+)")


def redact(text: str) -> str:
    return _SECRET.sub("[redacted]", text)


def connect(settings: ToolSettings | None = None) -> tuple[AsyncMongoClient, AsyncDatabase]:
    s = settings or get_settings()
    client: AsyncMongoClient = AsyncMongoClient(s.mongo_url, tz_aware=True, serverSelectionTimeoutMS=4000)
    return client, client[s.mongo_db]


async def create_indexes(db: AsyncDatabase) -> None:
    await db.sessions.create_index([("created_at", DESCENDING)])
    await db.sessions.create_index("company_ids")
    await db.scans.create_index([("created_at", DESCENDING)])
    await db.documents.create_index(
        "sha256", unique=True, partialFilterExpression={"sha256": {"$type": "string"}})
    await db.documents.create_index("url")
    await db.documents.create_index([("company_id", 1), ("doc_type", 1), ("periods", 1)])
    await db.facts.create_index(
        [(k, ASCENDING) for k in ("company_id", "metric", "period", "basis", "currency", "source", "source_ref")],
        unique=True)
    await db.evidence.create_index([("session_id", 1), ("ref", 1)], unique=True)
    await db.evidence.create_index("document_id")
    await db.events.create_index([("session_id", 1), ("seq", 1)], unique=True)
    await db.events.create_index([("provider", 1), ("ts", 1)])
    await db.events.create_index("ts", expireAfterSeconds=EVENT_TTL_SECONDS, name="ts_ttl")


async def log_event(db: AsyncDatabase, session_id: str, type: str, summary: str, **fields: Any) -> int:
    """Append one event and return its sequence number. Nothing else writes to `events`."""
    ts: datetime = now()
    doc = {"session_id": session_id, "type": type, "summary": redact(summary)[:1000], "ts": ts, **fields}
    while True:
        last = await db.events.find_one({"session_id": session_id}, {"seq": 1}, sort=[("seq", DESCENDING)])
        doc["seq"] = (last["seq"] if last else 0) + 1
        try:
            await db.events.insert_one(dict(doc))
        except DuplicateKeyError:  # another tool logged at the same moment
            continue
        log.info(type, session_id=session_id, seq=doc["seq"], summary=doc["summary"])
        return doc["seq"]

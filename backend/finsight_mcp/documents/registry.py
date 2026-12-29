"""The document registry: remembers what was found and read, so no work is done twice."""

import asyncio
from collections import defaultdict
from contextvars import ContextVar
from datetime import datetime, timedelta
from typing import Any

from pymongo.asynchronous.database import AsyncDatabase
from pymongo.errors import DuplicateKeyError

from finsight.schemas import now
from finsight_mcp.companies import Company, get_company
from finsight_mcp.documents.cache import Cache, sha256
from finsight_mcp.documents.discovery import discover, verify_report
from finsight_mcp.documents.extract import extract_pdf
from finsight_mcp.results import DocumentRef
from finsight_mcp.web.safe_fetch import FetchError, safe_fetch

RECHECK_PAST, RECHECK_CURRENT = timedelta(days=30), timedelta(days=1)
EXTRACT_SECONDS = 60


# Each tool call sets its own list, so calls that run side by side count only their own downloads.
downloaded: ContextVar[list[str]] = ContextVar("downloaded")


class Registry:
    def __init__(self, db: AsyncDatabase, cache: Cache):
        self.db, self.cache = db, cache
        self.locks: dict[str, asyncio.Lock] = defaultdict(asyncio.Lock)  # two tools may want one filing at once

    async def documents(self, company: Company, periods: list[str], latest: str) -> tuple[list[DocumentRef], list[str]]:
        """Known filings for a company. Its site is visited only when the last look is too old."""
        async with self.locks[company.id]:
            newest = await self.db.documents.find_one({"company_id": company.id, "source": "discovery"},
                                                      sort=[("last_verified_at", -1)])
            limit = RECHECK_CURRENT if latest in periods else RECHECK_PAST
            notes: list[str] = []
            if newest is None or now() - _aware(newest["last_verified_at"]) > limit:
                found, notes = await discover(company)
                for doc in found:
                    await self.db.documents.update_one(
                        {"_id": doc.id},
                        {"$set": {"last_verified_at": now(), "source": "discovery"},
                         "$setOnInsert": {**doc.model_dump(exclude={"id", "score", "decision"}), "discovered_at": now(),
                                          "version": 1, "stale": False}}, upsert=True)
            docs = [_ref(d) async for d in self.db.documents.find({"company_id": company.id, "stale": {"$ne": True}})]
            return docs, notes

    async def add(self, doc: DocumentRef) -> bool:
        """Keep a searched filing. It replaces an earlier find for the same year that could not be used.

        Returns whether the address is now the one to read. A failed address gets another chance after a day."""
        old = await self.db.documents.find_one({"_id": doc.id})
        if old:
            again = old["status"] == "failed" and now() - _aware(old["last_verified_at"]) > RECHECK_CURRENT
            tried = [] if again else [old["url"], *old.get("tried", [])]
            if old["status"] != "failed" or doc.url in tried:
                return False
            await self.db.documents.update_one({"_id": doc.id}, {"$set": {"url": doc.url, "title": doc.title,
                                                                          "status": "discovered", "tried": tried}})
            return True
        await self.db.documents.update_one(
            {"_id": doc.id}, {"$setOnInsert": {**doc.model_dump(exclude={"id", "score", "decision"}), "version": 1,
                                               "discovered_at": now(), "last_verified_at": now(), "stale": False,
                                               "source": "web_search"}}, upsert=True)
        return True

    async def get(self, document_id: str) -> DocumentRef:
        doc = await self.db.documents.find_one({"_id": document_id})
        if doc is None:
            raise ValueError(f"Unknown document {document_id!r}. Use discover_documents first.")
        return _ref(doc)

    async def content(self, document_id: str) -> tuple[DocumentRef, dict[str, Any]]:
        """Extracted pages, from the cache when possible, else downloaded and read."""
        async with self.locks[document_id]:
            record = await self.db.documents.find_one({"_id": document_id})
            if record is None:
                raise ValueError(f"Unknown document {document_id!r}. Use discover_documents first.")
            digest = record.get("sha256") or record.get("same_as")
            if digest and (pages := self.cache.get_json("text", digest)):
                return _ref(record), pages
            try:
                return await self._read(record)
            except (FetchError, ValueError, TimeoutError) as e:
                reason = str(e) or type(e).__name__
                # A network problem may pass, a broken file will not. For a searched file another address is tried.
                if not isinstance(e, FetchError) or record.get("source") == "web_search":
                    await self.db.documents.update_one({"_id": document_id},
                                                       {"$set": {"status": "failed", "failure_reason": reason,
                                                                 "last_verified_at": now()}})
                raise FetchError(f"{record['title']} could not be read: {reason}") from e

    async def _read(self, record: dict[str, Any]) -> tuple[DocumentRef, dict[str, Any]]:
        digest = record.get("sha256")
        data = self.cache.get("pdf", digest) if digest else None
        etag = record.get("etag")
        if data is None:
            page = await safe_fetch(record["url"])
            downloaded.get([]).append(record["_id"])
            data, etag = page.content, page.etag
        new_digest = sha256(data)
        pages = self.cache.get_json("text", new_digest)
        if pages is None:
            async with asyncio.timeout(EXTRACT_SECONDS):
                pages = await asyncio.to_thread(extract_pdf, data)
            if record.get("source") == "web_search":
                verify_report(get_company(record["company_id"]), record["periods"][-1], pages["pages"])
            self.cache.put("pdf", new_digest, data)
            self.cache.put_json("text", new_digest, pages)
        changes = {"sha256": new_digest, "etag": etag, "status": "ready", "last_verified_at": now(),
                   "page_count": len(pages["pages"]), "unreadable_pages": pages["unreadable"]}
        if digest and digest != new_digest:
            return _ref(await self._new_version(record, changes)), pages
        try:
            await self.db.documents.update_one({"_id": record["_id"]}, {"$set": changes})
        except DuplicateKeyError:  # the same file under another address
            changes.pop("sha256")
            await self.db.documents.update_one({"_id": record["_id"]}, {"$set": {**changes, "same_as": new_digest}})
        return _ref({**record, **changes}), pages

    async def _new_version(self, old: dict[str, Any], changes: dict[str, Any]) -> dict[str, Any]:
        """A revised filing gets a new record; whatever came from the old one is marked stale."""
        version = old.get("version", 1) + 1
        base = old["_id"].split("-v")[0]
        new = {**old, **changes, "_id": f"{base}-v{version}", "version": version, "supersedes": old["_id"], "stale": False}
        await self.db.documents.insert_one(new)
        await self.db.documents.update_one({"_id": old["_id"]}, {"$set": {"stale": True}})
        await self.db.facts.update_many({"document_id": old["_id"]}, {"$set": {"stale": True}})
        await self.db.evidence.update_many({"document_id": old["_id"]}, {"$set": {"stale": True}})
        return new


def _ref(d: dict[str, Any]) -> DocumentRef:
    return DocumentRef(id=d["_id"], **{k: d[k] for k in ("company_id", "title", "doc_type", "periods", "basis", "url", "status")})


def _aware(value: datetime) -> datetime:
    return value if value.tzinfo else value.replace(tzinfo=now().tzinfo)

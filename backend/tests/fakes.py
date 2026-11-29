"""Minimal in-memory stand-ins for Motor and outbound HTTP, for end-to-end tests."""
import copy
import json
import re
from typing import Any, Callable, Dict, List, Optional, Tuple

import httpx
from bson import ObjectId

_MISSING = object()


def _get(doc: Any, dotted: str) -> Any:
    cur = doc
    for part in dotted.split("."):
        if isinstance(cur, list):
            values = [_get(item, part) for item in cur]
            return [v for v in values if v is not _MISSING]
        if not isinstance(cur, dict) or part not in cur:
            return _MISSING
        cur = cur[part]
    return cur


def _match_value(value: Any, cond: Any) -> bool:
    if isinstance(cond, dict) and any(k.startswith("$") for k in cond):
        for op, arg in cond.items():
            if op == "$in":
                vals = value if isinstance(value, list) else [value]
                if not any(v in arg for v in vals if v is not _MISSING):
                    return False
            elif op == "$exists":
                if (value is not _MISSING) != bool(arg):
                    return False
            elif op == "$gte":
                if value is _MISSING or value is None or value < arg:
                    return False
            elif op == "$gt":
                if value is _MISSING or value is None or not value > arg:
                    return False
            elif op == "$lt":
                if value is _MISSING or value is None or not value < arg:
                    return False
            elif op == "$lte":
                if value is _MISSING or value is None or not value <= arg:
                    return False
            elif op == "$ne":
                vals = value if isinstance(value, list) else [value]
                if (arg in vals) if value is not _MISSING else arg is None:
                    return False
            elif op == "$nin":
                vals = value if isinstance(value, list) else [value]
                if any(v in arg for v in vals if v is not _MISSING):
                    return False
            elif op == "$regex":
                flags = re.I if "i" in cond.get("$options", "") else 0
                if value is _MISSING or not re.search(arg, str(value), flags):
                    return False
            elif op == "$options":
                continue
            else:
                raise NotImplementedError(op)
        return True
    if isinstance(value, list) and not isinstance(cond, list):
        return cond in value
    if cond is None:
        return value is _MISSING or value is None
    return value is not _MISSING and value == cond


def matches(doc: Dict, query: Dict) -> bool:
    for key, cond in (query or {}).items():
        if key == "$or":
            if not any(matches(doc, sub) for sub in cond):
                return False
            continue
        if key == "$and":
            if not all(matches(doc, sub) for sub in cond):
                return False
            continue
        if not _match_value(_get(doc, key), cond):
            return False
    return True


def _set(doc: Dict, dotted: str, value: Any) -> None:
    parts = dotted.split(".")
    for part in parts[:-1]:
        doc = doc.setdefault(part, {})
    doc[parts[-1]] = value


class _Result:
    def __init__(self, inserted_id=None, matched=0):
        self.inserted_id = inserted_id
        self.matched_count = matched
        self.modified_count = matched
        self.deleted_count = matched


class FakeCursor:
    def __init__(self, docs: List[Dict]):
        self.docs = docs

    def sort(self, key, direction=None):
        if isinstance(key, list):
            key, direction = key[0]
        self.docs.sort(key=lambda d: (_get(d, key) is _MISSING, _get(d, key) if _get(d, key) is not _MISSING else 0),
                       reverse=(direction == -1))
        return self

    def limit(self, n):
        if n:
            self.docs = self.docs[:n]
        return self

    def skip(self, n):
        self.docs = self.docs[n:]
        return self

    def __aiter__(self):
        self._iter = iter(copy.deepcopy(self.docs))
        return self

    async def __anext__(self):
        try:
            return next(self._iter)
        except StopIteration:
            raise StopAsyncIteration

    async def to_list(self, length=None):
        return copy.deepcopy(self.docs[:length] if length else self.docs)


class FakeCollection:
    def __init__(self):
        self.docs: List[Dict] = []

    def find(self, query=None, projection=None):
        return FakeCursor([d for d in self.docs if matches(d, query or {})])

    async def find_one(self, query=None, projection=None, sort=None):
        cursor = self.find(query)
        if sort:
            cursor.sort(sort)
        return copy.deepcopy(cursor.docs[0]) if cursor.docs else None

    async def insert_one(self, doc):
        doc = copy.deepcopy(doc)
        doc.setdefault("_id", ObjectId())
        if any(d.get("_id") == doc["_id"] for d in self.docs):
            from pymongo.errors import DuplicateKeyError
            raise DuplicateKeyError(f"duplicate _id {doc['_id']}")
        self.docs.append(doc)
        return _Result(inserted_id=doc["_id"])

    async def insert_many(self, docs):
        for d in docs:
            await self.insert_one(d)

    def _apply(self, doc, update):
        for key, value in (update.get("$set") or {}).items():
            _set(doc, key, copy.deepcopy(value))
        for key, value in (update.get("$push") or {}).items():
            current = _get(doc, key)
            _set(doc, key, (current if isinstance(current, list) else []) + [copy.deepcopy(value)])
        for key in (update.get("$unset") or {}):
            doc.pop(key, None)
        for key, value in (update.get("$inc") or {}).items():
            current = _get(doc, key)
            _set(doc, key, (0 if current is _MISSING else current) + value)
        for key, value in (update.get("$addToSet") or {}).items():
            current = _get(doc, key)
            current = current if isinstance(current, list) else []
            items = value["$each"] if isinstance(value, dict) and "$each" in value else [value]
            for item in items:
                if item not in current:
                    current = current + [copy.deepcopy(item)]
            _set(doc, key, current)
        for key, cond in (update.get("$pull") or {}).items():
            current = _get(doc, key)
            if isinstance(current, list):
                _set(doc, key, [v for v in current if not _match_value(v, cond)])
        for key, value in (update.get("$setOnInsert") or {}).items():
            pass

    async def update_one(self, query, update, upsert=False):
        for doc in self.docs:
            if matches(doc, query):
                self._apply(doc, update)
                return _Result(matched=1)
        if upsert:
            doc = {k: v for k, v in query.items() if not isinstance(v, dict)}
            self._apply(doc, update)
            for key, value in (update.get("$setOnInsert") or {}).items():
                _set(doc, key, copy.deepcopy(value))
            await self.insert_one(doc)
        return _Result()

    async def update_many(self, query, update, upsert=False):
        count = 0
        for doc in self.docs:
            if matches(doc, query):
                self._apply(doc, update)
                count += 1
        return _Result(matched=count)

    async def find_one_and_update(self, query, update, return_document=False, sort=None, upsert=False):
        candidates = [d for d in self.docs if matches(d, query)]
        if sort:
            FakeCursor(candidates).sort(sort)
        if candidates:
            doc = candidates[0]
            before = copy.deepcopy(doc)
            self._apply(doc, update)
            return copy.deepcopy(doc) if return_document else before
        if upsert:
            doc = {k: v for k, v in query.items() if not isinstance(v, dict) and not k.startswith("$")}
            self._apply(doc, update)
            for key, value in (update.get("$setOnInsert") or {}).items():
                _set(doc, key, copy.deepcopy(value))
            await self.insert_one(doc)
            return copy.deepcopy(doc) if return_document else None
        return None

    async def delete_many(self, query):
        before = len(self.docs)
        self.docs = [d for d in self.docs if not matches(d, query)]
        return _Result(matched=before - len(self.docs))

    async def create_index(self, *args, **kwargs):
        return "idx"

    async def distinct(self, key, query=None):
        out = []
        for d in self.docs:
            if matches(d, query or {}):
                v = _get(d, key)
                for item in (v if isinstance(v, list) else [v]):
                    if item is not _MISSING and item not in out:
                        out.append(item)
        return out

    def aggregate(self, pipeline):
        raise NotImplementedError("aggregate")

    async def count_documents(self, query):
        return len([d for d in self.docs if matches(d, query)])

    async def delete_one(self, query):
        for i, doc in enumerate(self.docs):
            if matches(doc, query):
                del self.docs[i]
                return _Result(matched=1)
        return _Result()


class FakeDB:
    def __init__(self):
        self.collections: Dict[str, FakeCollection] = {}

    def __getitem__(self, name):
        return self.collections.setdefault(name, FakeCollection())

    def get_collection(self, name):
        return self[name]

    async def list_collection_names(self):
        return list(self.collections)

    async def command(self, *args, **kwargs):
        return {"ok": 1}


Handler = Callable[[httpx.Request], Optional[httpx.Response]]


class HttpRouter:
    """Route outbound httpx calls to handlers; records every request; unknown hosts get 404."""

    def __init__(self):
        self.routes: List[Tuple[str, str, Handler]] = []
        self.calls: List[httpx.Request] = []

    def add(self, method: str, pattern: str, handler):
        if not callable(handler):
            payload = handler
            handler = lambda request, payload=payload: httpx.Response(200, json=payload)
        self.routes.append((method.upper(), pattern, handler))

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.calls.append(request)
        url = str(request.url)
        for method, pattern, handler in self.routes:
            if method in (request.method, "*") and re.search(pattern, url):
                response = handler(request)
                if response is not None:
                    return response
        return httpx.Response(404, json={"message": "not mocked"})

    def requests_to(self, pattern: str, method: Optional[str] = None) -> List[httpx.Request]:
        return [r for r in self.calls if re.search(pattern, str(r.url)) and (method is None or r.method == method)]

    @staticmethod
    def body(request: httpx.Request) -> Any:
        return json.loads(request.content.decode() or "null")

    def install(self, monkeypatch):
        transport = httpx.MockTransport(self)
        real = httpx.AsyncClient

        class Patched(real):
            def __init__(self, *args, **kwargs):
                kwargs["transport"] = transport
                super().__init__(*args, **kwargs)

        monkeypatch.setattr(httpx, "AsyncClient", Patched)
        return real

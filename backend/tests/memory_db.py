"""In-memory stand-ins for the MongoDB collections the backend uses.

routes.py binds its collections when it is imported. isolate_routes_collections
swaps every one of them for an empty in-memory collection for the duration of a
test, so a test only has to set up the collections it is actually about and can
never reach a real database.
"""
import copy
from types import SimpleNamespace
from unittest.mock import patch

from bson import ObjectId
from pymongo.collection import Collection


def _get(document, dotted):
    value = document
    for part in dotted.split("."):
        if not isinstance(value, dict):
            return None
        value = value.get(part)
    return value


def _matches(document, query):
    for key, expected in (query or {}).items():
        if key == "$or":
            if not any(_matches(document, item) for item in expected):
                return False
            continue
        if key == "$and":
            if not all(_matches(document, item) for item in expected):
                return False
            continue
        if key == "$nor":
            if any(_matches(document, item) for item in expected):
                return False
            continue
        actual = _get(document, key)
        if isinstance(expected, dict) and any(op.startswith("$") for op in expected):
            for op, value in expected.items():
                if op == "$in" and actual not in value:
                    return False
                if op == "$nin" and actual in value:
                    return False
                if op == "$ne" and actual == value:
                    return False
                if op == "$exists" and (actual is not None) != bool(value):
                    return False
                if op in ("$gt", "$gte", "$lt", "$lte"):
                    if actual is None:
                        return False
                    if op == "$gt" and not actual > value:
                        return False
                    if op == "$gte" and not actual >= value:
                        return False
                    if op == "$lt" and not actual < value:
                        return False
                    if op == "$lte" and not actual <= value:
                        return False
        elif actual != expected:
            return False
    return True


class MemoryCursor(list):
    def sort(self, key, direction=1):
        keys = key if isinstance(key, list) else [(key, direction)]
        items = list(self)
        for field, order in reversed(keys):
            items.sort(key=lambda item: (_get(item, field) is None, _get(item, field)), reverse=order < 0)
        return MemoryCursor(items)

    def limit(self, count):
        return MemoryCursor(self[:count] if count else self)

    def skip(self, count):
        return MemoryCursor(self[count:])


class MemoryCollection:
    def __init__(self, documents=()):
        self.documents = [copy.deepcopy(document) for document in documents]

    def _apply(self, document, update):
        for key, value in update.get("$set", {}).items():
            document[key] = copy.deepcopy(value)
        for key, value in update.get("$inc", {}).items():
            document[key] = document.get(key, 0) + value
        for key in update.get("$unset", {}):
            document.pop(key, None)

    def find(self, query=None, projection=None, sort=None, **_kwargs):
        cursor = MemoryCursor(copy.deepcopy(item) for item in self.documents if _matches(item, query))
        return cursor.sort(sort) if sort else cursor

    def find_one(self, query=None, projection=None, sort=None, **_kwargs):
        return next(iter(self.find(query, sort=sort)), None)

    def count_documents(self, query=None, **_kwargs):
        return sum(1 for item in self.documents if _matches(item, query))

    def estimated_document_count(self):
        return len(self.documents)

    def distinct(self, key, query=None):
        return sorted({_get(item, key) for item in self.documents if _matches(item, query)} - {None}, key=str)

    def aggregate(self, *_args, **_kwargs):
        return iter([])

    def insert_one(self, document, **_kwargs):
        document.setdefault("_id", ObjectId())
        self.documents.append(copy.deepcopy(document))
        return SimpleNamespace(inserted_id=document["_id"], acknowledged=True)

    def insert_many(self, documents, **_kwargs):
        return SimpleNamespace(inserted_ids=[self.insert_one(item).inserted_id for item in documents])

    def update_one(self, query, update, upsert=False, **_kwargs):
        match = next((item for item in self.documents if _matches(item, query)), None)
        if match is not None:
            self._apply(match, update)
            return SimpleNamespace(matched_count=1, modified_count=1, upserted_id=None)
        if upsert:
            document = {k: v for k, v in query.items() if not k.startswith("$") and not isinstance(v, dict)}
            document.update(copy.deepcopy(update.get("$setOnInsert", {})))
            self._apply(document, update)
            document.setdefault("_id", ObjectId())
            self.documents.append(document)
            return SimpleNamespace(matched_count=0, modified_count=0, upserted_id=document["_id"])
        return SimpleNamespace(matched_count=0, modified_count=0, upserted_id=None)

    def update_many(self, query, update, **_kwargs):
        matches = [item for item in self.documents if _matches(item, query)]
        for item in matches:
            self._apply(item, update)
        return SimpleNamespace(matched_count=len(matches), modified_count=len(matches))

    def replace_one(self, query, replacement, upsert=False, **_kwargs):
        self.delete_one(query)
        if upsert or replacement:
            self.insert_one(dict(replacement))
        return SimpleNamespace(matched_count=1, modified_count=1, upserted_id=None)

    def find_one_and_update(self, query, update, upsert=False, return_document=False, **_kwargs):
        match = next((item for item in self.documents if _matches(item, query)), None)
        if match is None:
            if not upsert:
                return None
            self.update_one(query, update, upsert=True)
            return copy.deepcopy(self.documents[-1]) if return_document else None
        before = copy.deepcopy(match)
        self._apply(match, update)
        return copy.deepcopy(match) if return_document else before

    def delete_one(self, query, **_kwargs):
        for index, item in enumerate(self.documents):
            if _matches(item, query):
                del self.documents[index]
                return SimpleNamespace(deleted_count=1)
        return SimpleNamespace(deleted_count=0)

    def delete_many(self, query, **_kwargs):
        before = len(self.documents)
        self.documents = [item for item in self.documents if not _matches(item, query)]
        return SimpleNamespace(deleted_count=before - len(self.documents))

    def create_index(self, *_args, **_kwargs):
        return "index"


def isolate_routes_collections(test_case, routes_module):
    """Replace every real collection on routes_module with an empty MemoryCollection."""
    for name in dir(routes_module):
        if isinstance(getattr(routes_module, name), Collection):
            patcher = patch.object(routes_module, name, MemoryCollection())
            patcher.start()
            test_case.addCleanup(patcher.stop)

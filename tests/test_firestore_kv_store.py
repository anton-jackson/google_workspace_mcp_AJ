"""Tests for the Firestore-backed OAuth proxy key/value store.

Uses an in-memory fake of the Firestore AsyncClient so no GCP access is needed.
"""

from datetime import datetime, timedelta, timezone

import pytest

pytest.importorskip("google.cloud.firestore")

from auth import firestore_kv_store  # noqa: E402
from auth.firestore_kv_store import FirestoreStore  # noqa: E402


class _FakeSnapshot:
    def __init__(self, data):
        self._data = data
        self.exists = data is not None

    def to_dict(self):
        return dict(self._data) if self._data is not None else None


class _FakeDocRef:
    def __init__(self, docs, doc_id):
        self._docs = docs
        self._id = doc_id

    async def get(self):
        return _FakeSnapshot(self._docs.get(self._id))

    async def set(self, payload):
        self._docs[self._id] = dict(payload)

    async def delete(self):
        self._docs.pop(self._id, None)


class _FakeCollection:
    def __init__(self, docs):
        self._docs = docs

    def document(self, doc_id):
        return _FakeDocRef(self._docs, doc_id)


class _FakeAsyncClient:
    def __init__(self, project=None, database=None):
        self.collections = {}

    def collection(self, name):
        return _FakeCollection(self.collections.setdefault(name, {}))


@pytest.fixture
def store(monkeypatch):
    monkeypatch.setattr(firestore_kv_store.firestore, "AsyncClient", _FakeAsyncClient)
    return FirestoreStore(collection="test_kv")


@pytest.mark.asyncio
async def test_put_get_delete_round_trip(store):
    await store.put(key="k1", value={"token": "abc"}, collection="clients", ttl=60)

    assert await store.get(key="k1", collection="clients") == {"token": "abc"}
    assert await store.get(key="missing", collection="clients") is None

    assert await store.delete(key="k1", collection="clients") is True
    assert await store.get(key="k1", collection="clients") is None
    assert await store.delete(key="k1", collection="clients") is False


@pytest.mark.asyncio
async def test_expired_entry_not_returned_before_ttl_cleanup(store):
    await store.put(key="k2", value={"token": "old"}, collection="clients", ttl=60)

    # Firestore TTL deletion lags; simulate a doc whose expires_at has passed.
    docs = store._client.collections["test_kv"]
    (doc_id,) = docs
    docs[doc_id]["expires_at"] = datetime.now(tz=timezone.utc) - timedelta(seconds=1)

    assert await store.get(key="k2", collection="clients") is None

"""A tiny in-memory stand-in for the Firestore client, with only the calls AI Bit uses.

It lets the hosted storage code run in the tests without a Google account.
"""
import itertools

from google.api_core.exceptions import AlreadyExists


class Snapshot:
    def __init__(self, doc_id, data):
        self.id, self._data, self.exists = doc_id, data, data is not None

    def to_dict(self):
        return dict(self._data) if self._data is not None else None

    def get(self, field):
        return self._data.get(field)


class Document:
    def __init__(self, store, path):
        self.store, self.path, self.id = store, path, path[-1]

    def get(self, transaction=None):
        return Snapshot(self.id, self.store.get(self.path))

    def set(self, data):
        self.store[self.path] = dict(data)

    def create(self, data):
        if self.path in self.store:
            raise AlreadyExists("document exists")
        self.set(data)

    def update(self, data):
        self.store[self.path].update(data)

    def delete(self):
        self.store.pop(self.path, None)

    def collection(self, name):
        return Collection(self.store, self.path + (name,))


class Collection:
    counter = itertools.count()

    def __init__(self, store, path, filters=(), order=None):
        self.store, self.path, self.filters, self.order = store, path, filters, order

    def document(self, doc_id):
        return Document(self.store, self.path + (doc_id,))

    def add(self, data):
        self.document(f"auto{next(self.counter)}").set(data)

    def where(self, field, op, value):
        assert op == "=="
        return Collection(self.store, self.path, self.filters + ((field, value),), self.order)

    def select(self, fields):
        return self

    def order_by(self, field):
        return Collection(self.store, self.path, self.filters, field)

    def stream(self):
        docs = [Snapshot(path[-1], data) for path, data in self.store.items()
                if path[:-1] == self.path and all(data.get(f) == v for f, v in self.filters)]
        return sorted(docs, key=lambda d: d.get(self.order)) if self.order else docs


class Batch:
    def __init__(self):
        self.writes = []

    def set(self, ref, data):
        self.writes.append((ref, data))

    def commit(self):
        for ref, data in self.writes:
            ref.set(data)


class Transaction:
    def update(self, ref, data):
        ref.update(data)


class FakeFirestore:
    def __init__(self):
        self.store = {}

    def collection(self, name):
        return Collection(self.store, (name,))

    def batch(self):
        return Batch()

    def transaction(self):
        return Transaction()

    def get_all(self, refs):
        return [ref.get() for ref in refs]

"""Evidence store. `STORE=memory|postgres|alloydb` picks the backend."""

from __future__ import annotations

import os

from saakshi.store.base import Store
from saakshi.store.memory import MemoryStore


def make_store() -> Store:
    kind = os.environ.get("STORE", "memory").lower()
    if kind == "memory":
        return MemoryStore()
    if kind in ("postgres", "alloydb"):
        from saakshi.store.postgres import PostgresStore

        return PostgresStore(alloydb=(kind == "alloydb"))
    raise ValueError(f"unknown STORE {kind!r}")


__all__ = ["Store", "MemoryStore", "make_store"]

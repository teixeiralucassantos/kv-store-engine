"""A key-value store engine with disk persistence via a write-ahead log."""

from .store import KVStore

__version__ = "0.1.0"

__all__ = ["KVStore"]

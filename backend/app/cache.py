"""Tiny in-memory TTL cache.

This is deliberately not Redis: Redis costs money on every free tier we're
using, and a process-local cache is enough to stop a burst of dashboard
requests from re-hitting Supabase or an external API within the same TTL
window. The durable cache is the Supabase table itself, written by the
scheduled refresh jobs — this decorator just avoids redundant reads on top
of that within a short window.
"""
import time
from collections import OrderedDict
import functools
from typing import Any, Callable

MAX_CACHE_ENTRIES = 256
_store: OrderedDict[str, tuple[float, Any]] = OrderedDict()


def ttl_cache(seconds: int = 900):
    def decorator(func: Callable):
        @functools.wraps(func)
        async def wrapper(*args, **kwargs):
            key = f"{func.__module__}.{func.__qualname__}:{args}:{sorted(kwargs.items())}"
            now = time.monotonic()
            cached = _store.get(key)
            if cached and now - cached[0] < seconds:
                _store.move_to_end(key)
                return cached[1]
            result = await func(*args, **kwargs)
            _store[key] = (time.monotonic(), result)
            _store.move_to_end(key)
            while len(_store) > MAX_CACHE_ENTRIES:
                _store.popitem(last=False)
            return result

        return wrapper

    return decorator


def clear_cache() -> None:
    _store.clear()

"""Bounded process-local TTL cache with same-key request coalescing.

The database is still the durable source. Cache invalidation never allows
an older in-flight response to repopulate a newer generation.
"""
import asyncio
import functools
import time
from collections import OrderedDict
from typing import Any, Callable

MAX_CACHE_ENTRIES=256
MAX_IN_FLIGHT=32
_store:OrderedDict[str,tuple[float,Any]]=OrderedDict()
_pending:dict[tuple,asyncio.Task]={}
_generation=0

def ttl_cache(seconds:int=900):
    def decorator(func:Callable):
        @functools.wraps(func)
        async def wrapper(*args,**kwargs):
            key=f"{func.__module__}.{func.__qualname__}:{args}:{sorted(kwargs.items())}"
            now=time.monotonic()
            cached=_store.get(key)
            if cached and now-cached[0]<seconds:
                _store.move_to_end(key)
                return cached[1]
            if cached:_store.pop(key,None)
            generation=_generation
            loop=asyncio.get_running_loop()
            pending_key=(loop,generation,key)
            existing=_pending.get(pending_key)
            if existing:return await asyncio.shield(existing)
            # Bound expensive simultaneous distinct requests, including older
            # generations still completing. Do not spawn unbounded tasks.
            if len(_pending)>=MAX_IN_FLIGHT:
                from fastapi import HTTPException
                raise HTTPException(503,"Service busy; retry shortly",headers={"Retry-After":"5"})
            async def fetch():
                result=await func(*args,**kwargs)
                if generation==_generation:
                    _store[key]=(time.monotonic(),result)
                    _store.move_to_end(key)
                    while len(_store)>MAX_CACHE_ENTRIES:_store.popitem(last=False)
                return result
            task=loop.create_task(fetch())
            _pending[pending_key]=task
            def done(t):
                if _pending.get(pending_key) is t:_pending.pop(pending_key,None)
                # Retrieve exceptions even if every waiting client disconnected.
                if not t.cancelled():t.exception()
            task.add_done_callback(done)
            return await asyncio.shield(task)
        return wrapper
    return decorator

def clear_cache()->None:
    global _generation
    _generation+=1
    _store.clear()


def cache_stats():
    return {"entries":len(_store),"max_entries":MAX_CACHE_ENTRIES,"pending":len(_pending),"max_pending":MAX_IN_FLIGHT}

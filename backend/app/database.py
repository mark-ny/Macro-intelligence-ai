"""Shared server-only Supabase client; bounded HTTP/1.1 PostgREST transport.

The pinned postgrest 0.19.3 default uses HTTP/2. Production has observed
ConnectionTerminated and Server disconnected on unrelated queries.
Use its session factory override, preserving all auth/schema headers.
Only GET/HEAD may be retried; writes and RPC POSTs are never replayed here.
"""
from functools import lru_cache
from time import sleep
import httpx
from supabase import Client
from postgrest import SyncPostgrestClient
from postgrest.utils import SyncClient
from app.config import get_settings


class ResilientReadSession(SyncClient):
    def request(self, method, url, *args, **kwargs):
        attempts = 2 if method.upper() in ("GET", "HEAD") else 1
        for attempt in range(attempts):
            try:
                return super().request(method, url, *args, **kwargs)
            except httpx.TransportError:
                if attempt + 1 == attempts:
                    raise
                sleep(0.5)


class StablePostgrestClient(SyncPostgrestClient):
    def create_session(self, base_url, headers, timeout, verify=True, proxy=None):
        return ResilientReadSession(
            base_url=base_url, headers=headers, timeout=timeout,
            verify=verify, proxy=proxy, follow_redirects=False,
            http1=True, http2=False,
            limits=httpx.Limits(max_connections=12, max_keepalive_connections=4, keepalive_expiry=3.0),
        )


class StableSupabaseClient(Client):
    @staticmethod
    def _init_postgrest_client(rest_url, headers, schema, timeout=30, verify=True, proxy=None):
        return StablePostgrestClient(
            rest_url, headers=headers, schema=schema, timeout=timeout,
            verify=verify, proxy=proxy,
        )


@lru_cache
def get_supabase() -> Client:
    settings = get_settings()
    if not settings.supabase_url or not settings.supabase_service_key:
        raise RuntimeError(
            "SUPABASE_URL / SUPABASE_SERVICE_KEY are not set. Copy .env.example to "
            ".env and fill them in (see README > Local development)."
        )
    return StableSupabaseClient.create(settings.supabase_url, settings.supabase_service_key)

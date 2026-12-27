"""Verify a configured Redis URL without printing credentials or key values."""
from __future__ import annotations

import os
import sys
import time
import uuid


def main() -> int:
    url=os.getenv("RATE_LIMIT_REDIS_URL")
    if not url:
        print("BLOCKED: RATE_LIMIT_REDIS_URL is not configured")
        return 2
    try:
        from redis import Redis
        first=Redis.from_url(url,socket_connect_timeout=3,socket_timeout=3,decode_responses=True)
        second=Redis.from_url(url,socket_connect_timeout=3,socket_timeout=3,decode_responses=True)
        first.ping(); second.ping()
        key=f"studentflex:verification:{uuid.uuid4().hex}"
        try:
            first.incr(key)
            first.expire(key,4)
            shared_count=second.incr(key)
            if shared_count!=2: raise RuntimeError("Independent Redis clients did not share a counter")
            ttl=second.ttl(key)
            if ttl is None or ttl<=0: raise RuntimeError("Redis counter has no active expiry")
            time.sleep(4.2)
            if second.get(key) is not None: raise RuntimeError("Redis counter did not expire")
            reset_count=second.incr(key)
            if reset_count!=1: raise RuntimeError("Redis counter did not reset after expiry")
        finally:
            first.delete(key)
        first.close(); second.close()
        print("VERIFIED: Redis ping, shared counter, TTL expiry and counter reset passed")
        return 0
    except Exception as exc:
        print(f"BLOCKED: Redis verification failed ({type(exc).__name__}); credentials were not printed")
        return 1


if __name__=="__main__":
    sys.exit(main())

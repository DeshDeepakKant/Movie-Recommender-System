"""Fixed-window request limits, counted in Redis so that they hold across processes."""

import logging
from collections.abc import Awaitable, Callable

from fastapi import HTTPException, Request, status
from redis.asyncio import Redis
from redis.exceptions import RedisError

logger = logging.getLogger(__name__)


async def check_limit(redis: Redis, name: str, who: str, limit: int, window_s: int) -> None:
    key = f"rate:{name}:{who}"
    try:
        async with redis.pipeline(transaction=True) as pipe:
            # Creating the counter with its expiry in one step means it can never outlive it
            pipe.set(key, 0, ex=window_s, nx=True)
            pipe.incr(key)
            pipe.ttl(key)
            _, used, retry_after = await pipe.execute()
    except RedisError:
        logger.warning("rate limit %s not applied: Redis is unavailable", name)
        return
    if used > limit:
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS,
            "Too many requests. Please wait a moment and try again.",
            {"Retry-After": str(max(retry_after, 1))},
        )


def limit_by_ip(name: str, limit: int, window_s: int) -> Callable[[Request], Awaitable[None]]:
    async def guard(request: Request) -> None:
        who = request.client.host if request.client else "unknown"
        await check_limit(request.app.state.redis, name, who, limit, window_s)

    return guard

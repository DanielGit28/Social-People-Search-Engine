"""Fixed-window rate limit per client IP on /v1/* (Redis `rl:{ip}:{minute}`). Fails open."""

import json
import time

from starlette.types import ASGIApp, Receive, Scope, Send

from api.client_ip import client_ip
from core.logs import get_logger

log = get_logger(__name__)


class RateLimitMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or not scope["path"].startswith("/v1/"):
            await self.app(scope, receive, send)
            return
        app = scope["app"]
        limit = app.state.settings.rate_limit_per_min
        if limit <= 0:
            await self.app(scope, receive, send)
            return

        headers = {k.decode().lower(): v.decode() for k, v in scope["headers"]}
        peer = scope["client"][0] if scope.get("client") else None
        ip = client_ip(headers, peer, app.state.settings.trust_proxy_headers)
        minute = int(time.time() // 60)
        key = f"rl:{ip}:{minute}"
        try:
            redis = app.state.clients.redis
            pipe = redis.pipeline(transaction=False)
            pipe.incr(key)
            pipe.expire(key, 70, nx=True)
            count, _ = await pipe.execute()
        except Exception as exc:  # Redis down: never take search down with the limiter
            log.warning("ratelimit.unavailable", error=str(exc))
            await self.app(scope, receive, send)
            return

        if count > limit:
            retry_after = str(60 - int(time.time()) % 60)
            body = json.dumps(
                {
                    "type": "about:blank",
                    "title": "Too many requests",
                    "status": 429,
                    "detail": f"limit is {limit} requests/minute",
                    "instance": scope["path"],
                }
            ).encode()
            await send(
                {
                    "type": "http.response.start",
                    "status": 429,
                    "headers": [
                        (b"content-type", b"application/problem+json"),
                        (b"retry-after", retry_after.encode()),
                    ],
                }
            )
            await send({"type": "http.response.body", "body": body})
            log.warning("ratelimit.exceeded", client_ip=ip, count=count, limit=limit)
            return
        await self.app(scope, receive, send)

"""Per-address rate limits that answer instead of dropping (public deployment).

Before this module the only per-address limit was fail2ban, and a fail2ban
ban drops packets: the client sees a timeout, indistinguishable from a
crash. On 2026-12-11 a court user's link checker was banned three times in
half an hour and reported the site as "crashing" (JT 2026-12-11). Here the
app refuses politely first, and fail2ban is left to ban only the clients
that keep going after being refused.

Two budgets, each per client address over a sliding 60-second window:

- ``NDLAW_WEB_RATE=N`` — web-interface pages SERVED (2xx responses to
  GET/HEAD outside ``/mcp``). Redirects and 304s are not counted, matching
  the fail2ban filter ``apache-ndlaw-web-served``: a /cite/ hop is a cheap
  lookup, and the page behind it is counted when it is served. Over budget,
  the request gets **429** with ``Retry-After`` and a short HTML note.
- ``NDLAW_MCP_RATE=N`` — MCP ``tools/call`` requests. Over budget, the call
  gets a normal JSON-RPC tool result with ``isError`` and the seconds to
  wait (HTTP 200), the same shape as the capacity refusal in
  ``concurrency.py``, because an HTTP error mid-session tends to surface in
  LLM clients as a broken connector. The handshake and bookkeeping
  (``initialize``, ``tools/list``, notifications) are never refused.

Unset or 0 turns a budget off, so stdio and local HTTP use are unchanged.

``NDLAW_RATE_EXEMPT`` lists networks (comma or space separated CIDRs) that
skip both budgets — on ndlaw.org the State of North Dakota network, whose
NAT addresses each carry many court employees (JT 2026-12-11). Keep it in
step with the ``ignoreip`` of the 1-minute fail2ban jails in
``deploy/fail2ban/jail.d/apache-ndlaw.conf``.

How the layers fit (ndlaw.org, 2026-12-11 design):

  ============  ===========================  =================================
  traffic       app (this module)            fail2ban 1-minute jail
  ============  ===========================  =================================
  web pages     429 after 40 served/min      ban at 60 of (served + 429)/min
  MCP calls     refusal after 60 calls/min   ban at 90 /mcp 2xx/min
  ============  ===========================  =================================

A client that backs off on the first refusal never reaches the jail; one
that ignores refusals does. The 15-minute burst jails are unchanged.

Client address: behind Apache the peer is loopback and mod_proxy APPENDS
the address it saw to ``X-Forwarded-For``, so the LAST hop is the one to
trust. The first hop is whatever the client claimed (toollog.py logs that
one; it is fine for a log and wrong for a limit). Both ndlaw.org and
mcp.ndconst.org resolve straight to the droplet, not through a CDN, so the
appended hop is the real client.
"""

from __future__ import annotations

import ipaddress
import math
import os
import time
from collections import deque

from .concurrency import _parse, _read_body, _replay, _send_json

WINDOW = 60.0
_PRUNE_EVERY = 512


def _retry_text(seconds: int, limit: int) -> str:
    return (
        f"Rate limit: this address has made {limit} tool calls to ndlaw.org "
        f"in the last minute. Wait {seconds} seconds, then retry this tool "
        "call. Issue calls one at a time; an address that keeps calling "
        "after this message is temporarily blocked at the firewall."
    )


def _page_429(seconds: int, limit: int) -> bytes:
    return (
        "<!DOCTYPE html><html><head><meta charset=\"utf-8\">"
        "<title>429 Too Many Requests</title></head><body>"
        "<h1>Too many requests</h1>"
        f"<p>ndlaw.org serves up to {limit} pages a minute to one address. "
        f"Please wait {seconds} seconds and try again.</p>"
        "<p>Automated tools: pace requests and honor the "
        "<code>Retry-After</code> header. An address that keeps requesting "
        "after this page is temporarily blocked at the firewall. For bulk "
        "use, download the database: "
        "<a href=\"https://github.com/jet52/ndlaw/releases/latest\">"
        "github.com/jet52/ndlaw/releases</a>.</p>"
        "</body></html>\n"
    ).encode()


def parse_networks(raw: str) -> list:
    nets = []
    for tok in raw.replace(",", " ").split():
        nets.append(ipaddress.ip_network(tok, strict=False))
    return nets


def client_ip(scope) -> str | None:
    """The address to rate-limit: the last X-Forwarded-For hop when the peer
    is a loopback proxy, otherwise the peer itself."""
    peer = (scope.get("client") or (None, None))[0]
    loopback = False
    if peer:
        try:
            loopback = ipaddress.ip_address(peer).is_loopback
        except ValueError:
            loopback = False
    if loopback:
        for name, value in scope.get("headers") or ():
            if name == b"x-forwarded-for":
                last = value.decode("latin-1").split(",")[-1].strip()
                if last:
                    return last
    return peer


class _Window:
    """Per-key timestamps of counted events in the last WINDOW seconds."""

    def __init__(self, limit: int):
        self.limit = limit
        self._hits: dict[str, deque] = {}
        self._ops = 0

    def _trim(self, q: deque, now: float) -> None:
        while q and q[0] <= now - WINDOW:
            q.popleft()

    def wait_seconds(self, key: str, now: float) -> int:
        """0 if one more event fits, else whole seconds until one does."""
        q = self._hits.get(key)
        if not q:
            return 0
        self._trim(q, now)
        if len(q) < self.limit:
            return 0
        return max(1, math.ceil(q[-self.limit] + WINDOW - now))

    def add(self, key: str, now: float) -> None:
        self._hits.setdefault(key, deque()).append(now)
        self._ops += 1
        if self._ops % _PRUNE_EVERY == 0:
            self.prune(now)

    def discard(self, key: str, stamp: float) -> None:
        """Release a reserved slot (the response turned out not to count)."""
        q = self._hits.get(key)
        if q is not None:
            try:
                q.remove(stamp)
            except ValueError:
                pass

    def prune(self, now: float) -> None:
        for k in [k for k, q in self._hits.items() if not q or q[-1] <= now - WINDOW]:
            del self._hits[k]

    def __len__(self) -> int:
        return len(self._hits)


class RateLimit:
    """Pure ASGI middleware: per-address page and tool-call budgets."""

    def __init__(self, app, web_rate: int = 0, mcp_rate: int = 0,
                 exempt=(), clock=time.monotonic):
        self.app = app
        self.web = _Window(web_rate) if web_rate > 0 else None
        self.mcp = _Window(mcp_rate) if mcp_rate > 0 else None
        self.exempt = list(exempt)
        self.clock = clock
        self.refused = {"web": 0, "mcp": 0}  # since start (inspected by tests)

    def _is_exempt(self, ip: str | None) -> bool:
        if not ip:
            return True  # no address to key on: never refuse
        try:
            addr = ipaddress.ip_address(ip)
        except ValueError:
            return True
        return any(addr in net for net in self.exempt)

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        path = scope.get("path", "")
        is_mcp = path == "/mcp" or path.startswith("/mcp/")
        if is_mcp:
            await self._mcp(scope, receive, send)
        elif scope.get("method") in ("GET", "HEAD") and self.web is not None:
            await self._web(scope, receive, send)
        else:
            await self.app(scope, receive, send)

    async def _web(self, scope, receive, send):
        ip = client_ip(scope)
        if self._is_exempt(ip):
            await self.app(scope, receive, send)
            return
        wait = self.web.wait_seconds(ip, self.clock())
        if wait:
            self.refused["web"] += 1
            body = b"" if scope.get("method") == "HEAD" else _page_429(wait, self.web.limit)
            await send({
                "type": "http.response.start",
                "status": 429,
                "headers": [
                    (b"content-type", b"text/html; charset=utf-8"),
                    (b"content-length", str(len(body)).encode()),
                    (b"retry-after", str(wait).encode()),
                    (b"cache-control", b"no-store"),
                    (b"x-robots-tag", b"noindex, nofollow"),
                ],
            })
            await send({"type": "http.response.body", "body": body})
            return

        # Reserve the slot at admission, so concurrent requests cannot all
        # pass the check before any is counted; release it if the response
        # is not a 2xx (a redirect, a 304, a 404) or never starts.
        window = self.web
        stamp = self.clock()
        window.add(ip, stamp)
        counted = False

        async def counting_send(message):
            nonlocal counted
            if message["type"] == "http.response.start":
                counted = 200 <= message["status"] < 300
            await send(message)

        try:
            await self.app(scope, receive, counting_send)
        finally:
            if not counted:
                window.discard(ip, stamp)

    async def _mcp(self, scope, receive, send):
        if self.mcp is None or scope.get("method") != "POST":
            await self.app(scope, receive, send)
            return
        ip = client_ip(scope)
        if self._is_exempt(ip):
            await self.app(scope, receive, send)
            return
        body = await _read_body(receive)
        receive = _replay(body, receive)
        msg = _parse(body)
        if not (isinstance(msg, dict) and msg.get("method") == "tools/call"):
            await self.app(scope, receive, send)
            return
        now = self.clock()
        wait = self.mcp.wait_seconds(ip, now)
        if wait:
            self.refused["mcp"] += 1
            await _send_json(send, 200, {
                "jsonrpc": "2.0",
                "id": msg.get("id"),
                "result": {
                    "content": [{"type": "text", "text": _retry_text(wait, self.mcp.limit)}],
                    "isError": True,
                },
            })
            return
        self.mcp.add(ip, now)
        await self.app(scope, receive, send)


def _int_env(name: str) -> int:
    raw = os.environ.get(name, "").strip()
    return int(raw) if raw else 0


def middleware_from_env() -> list:
    """Starlette ``Middleware`` entries (possibly none) for the rate limits."""
    web, mcp_rate = _int_env("NDLAW_WEB_RATE"), _int_env("NDLAW_MCP_RATE")
    if web <= 0 and mcp_rate <= 0:
        return []
    exempt = parse_networks(os.environ.get("NDLAW_RATE_EXEMPT", ""))
    from starlette.middleware import Middleware

    return [Middleware(RateLimit, web_rate=web, mcp_rate=mcp_rate, exempt=exempt)]

"""Who is calling, for the request limits (sign-in attempts, the demo sandbox).

X-Forwarded-For is a list that every proxy on the way adds the address it saw to, on the right. The first entries are whatever the caller
chose to send, so they must not be trusted: a caller who connects directly can write anything, and one behind our proxies can still put
extra addresses in front of the real one. The rule here: believe the header only when the connection comes from inside (a proxy of ours),
and then take the right-most address that is not itself one of our own, which is the one our outermost proxy saw."""
import ipaddress
from typing import Any


def _inside(value: str) -> bool:
    try:
        ip = ipaddress.ip_address((value or "").strip())
    except ValueError:
        return False
    return ip.is_private or ip.is_loopback or ip.is_link_local


def client_ip(request: Any) -> str:
    peer = request.client.host if getattr(request, "client", None) else ""
    chain = [p.strip() for p in request.headers.get("x-forwarded-for", "").split(",") if p.strip()]
    if not chain or not _inside(peer):
        return peer or "unknown"  # a direct visitor's header is ignored: they cannot pick their own address
    for hop in reversed(chain):
        if not _inside(hop):
            return hop
    return chain[0]  # everything on the chain is internal (someone on the office network): the first one

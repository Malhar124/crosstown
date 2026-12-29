import ipaddress
import time
from collections import Counter

from starlette.requests import Request


def address_of(request: Request) -> str:
    """The host in front of the web app must write X-Real-IP, so that a visitor cannot select it."""
    try:
        ip = ipaddress.ip_address(request.headers.get("x-real-ip", ""))
    except ValueError:
        return "unknown"  # all requests without an address share one limit
    if isinstance(ip, ipaddress.IPv4Address):
        return str(ip)
    # One customer has a full /64 network.
    return str(ip.ipv4_mapped or ipaddress.ip_network((ip, 64), strict=False))


class Limit:
    """Counts the requests of each address. In memory only: no address goes to the database or the log."""

    def __init__(self, most: int, seconds: int):
        self.most = most
        self.seconds = seconds
        self.window = 0
        self.used: Counter[str] = Counter()

    def take(self, address: str) -> bool:
        window = int(time.time() // self.seconds)
        if window != self.window:
            self.window, self.used = window, Counter()
        self.used[address] += 1
        return self.used[address] <= self.most

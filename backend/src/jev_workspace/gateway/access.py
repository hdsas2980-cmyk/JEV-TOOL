"""Single-instance gateway admission policy with bounded process-local rate state."""
from __future__ import annotations

import math
import threading
import time
from collections import OrderedDict
from ipaddress import ip_address, ip_network

from .sql import GatewayError


def canonical_networks(values: list[str]) -> list[str]:
    result = []
    for value in values:
        try:
            network = str(ip_network(value.strip(), strict=False))
        except ValueError:
            raise ValueError(f"IP或CIDR格式不正确：{value}") from None
        if network not in result:
            result.append(network)
    return result


class AccessController:
    """Deny-first IP policy and token buckets for one managed JEV process.

    Buckets intentionally reset when the service process restarts. JEV is a
    single-instance desktop service; this class never claims cluster-wide
    consistency and keeps a hard bound on valid-application bucket entries.
    """

    def __init__(self, *, clock=time.monotonic, capacity: int = 512):
        self.clock = clock
        self.capacity = capacity
        self.lock = threading.Lock()
        self.buckets: OrderedDict[str, tuple[float, float]] = OrderedDict()
        self._policy_key = None
        self._allow = ()
        self._deny = ()

    def reset(self, app_id: str) -> None:
        with self.lock:
            self.buckets.pop(app_id, None)

    def _networks(self, policy: dict):
        key = (
            policy.get("version", 0),
            tuple(policy.get("allow_cidrs", [])),
            tuple(policy.get("deny_cidrs", [])),
        )
        if key != self._policy_key:
            self._allow = tuple(ip_network(value, strict=False) for value in key[1])
            self._deny = tuple(ip_network(value, strict=False) for value in key[2])
            self._policy_key = key
        return self._allow, self._deny

    def check_ip(self, policy: dict, client_ip: str) -> None:
        if not policy.get("enabled", False):
            return
        try:
            address = ip_address(client_ip)
        except ValueError:
            raise GatewayError("无法确认直连客户端地址，访问策略已拒绝请求。", 403, "ip_denied") from None
        allow, deny = self._networks(policy)
        if any(address in network for network in deny):
            raise GatewayError("直连客户端地址已被网关策略拒绝。", 403, "ip_denied")
        if allow and not any(address in network for network in allow):
            raise GatewayError("直连客户端地址不在网关允许范围内。", 403, "ip_denied")

    def check_rate(self, app: dict) -> None:
        limit = int(app.get("rate_limit_per_minute", 0) or 0)
        if limit <= 0:
            return
        burst = int(app.get("rate_limit_burst", 10) or 10)
        now = self.clock()
        rate = limit / 60.0
        app_id = app["id"]
        with self.lock:
            previous = self.buckets.pop(app_id, None)
            tokens = float(burst) if previous is None else min(
                float(burst), previous[0] + max(0.0, now - previous[1]) * rate
            )
            if tokens < 1.0:
                retry_after = max(1, math.ceil((1.0 - tokens) / rate))
                self.buckets[app_id] = (tokens, now)
                raise GatewayError(
                    "应用调用频率超过限制，请稍后重试。",
                    429,
                    "rate_limited",
                    retry_after=retry_after,
                )
            self.buckets[app_id] = (tokens - 1.0, now)
            while len(self.buckets) > self.capacity:
                self.buckets.popitem(last=False)

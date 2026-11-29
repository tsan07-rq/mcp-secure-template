"""Límite de llamadas por (usuario, tool) con el algoritmo token bucket.

Evita que un agente en bucle (o un atacante) dispare cientos de llamadas.
En memoria: sirve para un solo proceso. En serverless o con varias réplicas,
implementa la misma interfaz sobre Redis o KV.
"""

from __future__ import annotations

import threading
import time


class RateLimiter:
    def __init__(self, per_minute: int, clock=time.monotonic):
        self.capacity = float(per_minute)
        self.refill_per_sec = per_minute / 60.0
        self._clock = clock
        self._buckets: dict[tuple[str, str], tuple[float, float]] = {}
        self._lock = threading.Lock()

    def allow(self, principal: str, tool: str, cost: float = 1.0) -> tuple[bool, float]:
        """Devuelve (permitido, segundos_a_esperar_si_no)."""
        now = self._clock()
        key = (principal, tool)
        with self._lock:
            tokens, last = self._buckets.get(key, (self.capacity, now))
            tokens = min(self.capacity, tokens + (now - last) * self.refill_per_sec)
            if tokens >= cost:
                self._buckets[key] = (tokens - cost, now)
                return True, 0.0
            self._buckets[key] = (tokens, now)
            return False, (cost - tokens) / self.refill_per_sec

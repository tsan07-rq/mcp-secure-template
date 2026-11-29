"""Confirmación en dos pasos para acciones destructivas o financieras.

1. preparar_*  -> valida, muestra un borrador y entrega un confirm_token.
2. confirmar_* -> solo con ese token, dentro del plazo, el mismo usuario y la
   misma acción. El token sirve una sola vez.

OJO: el token lo recibe el LLM, así que por sí solo NO prueba que un humano
aprobó (un agente manipulado puede preparar y confirmar seguido). La
aprobación humana real la da Guard.approval_resolver(), que le pregunta al
usuario directamente a través del cliente MCP (elicitation), fuera del LLM.
"""

from __future__ import annotations

import hashlib
import secrets
import threading
import time
from dataclasses import dataclass
from typing import Any


class ConfirmationError(Exception):
    pass


@dataclass
class _Pending:
    principal: str
    action: str
    payload: dict[str, Any]
    expires_at: float


class ConfirmationStore:
    def __init__(self, ttl_seconds: int = 300, clock=time.time):
        self.ttl = ttl_seconds
        self._clock = clock
        self._pending: dict[str, _Pending] = {}
        self._lock = threading.Lock()

    @staticmethod
    def _key(token: str) -> str:
        # Guardamos el hash del token, no el token: si se filtra la memoria o
        # el almacén externo, los tokens siguen sin poder usarse.
        return hashlib.sha256(token.encode()).hexdigest()

    MAX_PENDING_PER_PRINCIPAL = 20

    def issue(self, principal: str, action: str, payload: dict[str, Any]) -> tuple[str, int]:
        token = "cfm_" + secrets.token_urlsafe(24)
        now = self._clock()
        with self._lock:
            self._purge(now)
            if sum(1 for p in self._pending.values() if p.principal == principal) >= self.MAX_PENDING_PER_PRINCIPAL:
                raise ConfirmationError(
                    "Hay demasiadas acciones preparadas sin confirmar. Confirma o deja expirar las anteriores."
                )
            self._pending[self._key(token)] = _Pending(principal, action, payload, now + self.ttl)
        return token, self.ttl

    def peek(self, token: str, principal: str, action: str) -> dict[str, Any]:
        """Lee una acción pendiente SIN consumirla (para armar el mensaje de aprobación)."""
        with self._lock:
            pending = self._pending.get(self._key(token))
        if pending is None or pending.expires_at < self._clock():
            raise ConfirmationError("El confirm_token no existe o expiró.")
        if pending.principal != principal or pending.action != action:
            raise ConfirmationError("El confirm_token no corresponde a este usuario o a esta acción.")
        return pending.payload

    def consume(self, token: str, principal: str, action: str) -> dict[str, Any]:
        now = self._clock()
        with self._lock:
            pending = self._pending.pop(self._key(token), None)
        if pending is None:
            raise ConfirmationError(
                "El confirm_token no existe o ya fue usado. Vuelve a llamar a la tool de preparar."
            )
        if pending.expires_at < now:
            raise ConfirmationError("El confirm_token expiró. Vuelve a preparar la acción.")
        if pending.principal != principal or pending.action != action:
            raise ConfirmationError("El confirm_token no corresponde a este usuario o a esta acción.")
        return pending.payload

    def _purge(self, now: float) -> None:
        for k in [k for k, p in self._pending.items() if p.expires_at < now]:
            del self._pending[k]

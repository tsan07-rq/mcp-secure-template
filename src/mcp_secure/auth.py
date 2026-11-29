"""Identidad (quién llama) y verificación de tokens.

- Modo stdio: el servidor corre en la máquina del usuario; la identidad y los
  scopes vienen de la configuración local.
- Modo HTTP: cada petición trae un Bearer token. Aquí usamos API keys guardadas
  como hash SHA-256 (si roban la config, no obtienen las keys). Para clientes
  empresariales esto se reemplaza por OAuth 2.1 (ver SECURITY.md); la interfaz
  TokenVerifier es la misma, así que el resto del código no cambia.
"""

from __future__ import annotations

import hashlib
import hmac
from dataclasses import dataclass

from mcp.server.auth.middleware.auth_context import get_access_token
from mcp.server.auth.provider import AccessToken

from .config import Settings


@dataclass(frozen=True)
class Principal:
    id: str
    scopes: frozenset[str]
    via: str  # "local" o "bearer"


class AuthError(Exception):
    pass


# El modo de transporte se fija al arrancar. En HTTP, una petición sin token
# NUNCA cae al usuario local (eso daría permisos a cualquiera).
_transport_mode = {"value": "stdio"}


def set_transport_mode(mode: str) -> None:
    if mode not in ("stdio", "http"):
        raise ValueError(mode)
    _transport_mode["value"] = mode


def current_principal(settings: Settings) -> Principal:
    token = get_access_token()
    if token is not None:
        return Principal(
            id=token.subject or token.client_id,
            scopes=frozenset(token.scopes),
            via="bearer",
        )
    if _transport_mode["value"] == "http":
        raise AuthError("Petición HTTP sin token válido.")
    return Principal(id=settings.local_principal, scopes=settings.local_scopes, via="local")


def hash_key(raw_key: str) -> str:
    return hashlib.sha256(raw_key.encode()).hexdigest()


@dataclass(frozen=True)
class _KeyEntry:
    key_hash: str
    client_id: str
    scopes: tuple[str, ...]


def parse_api_keys(raw: str) -> list[_KeyEntry]:
    """Formato: 'hash:cliente:scope1,scope2;hash2:cliente2:scope'."""
    entries = []
    for chunk in raw.split(";"):
        chunk = chunk.strip()
        if not chunk:
            continue
        # maxsplit=2: los scopes pueden contener ':' (ej. blog:read)
        parts = chunk.split(":", 2)
        if len(parts) != 3 or len(parts[0]) != 64 or not parts[1]:
            raise ValueError("Entrada de MCP_API_KEYS mal formada (esperado hash:cliente:scopes).")
        key_hash, client_id, scopes = parts
        entries.append(
            _KeyEntry(key_hash.lower(), client_id, tuple(s for s in scopes.split(",") if s))
        )
    return entries


class ApiKeyVerifier:
    """TokenVerifier para el modo HTTP basado en API keys hasheadas."""

    def __init__(self, settings: Settings):
        self._entries = parse_api_keys(settings.api_keys)
        self._resource = settings.resource_url
        if not self._entries:
            raise ValueError("Modo HTTP requiere al menos una API key en MCP_API_KEYS.")

    async def verify_token(self, token: str) -> AccessToken | None:
        candidate = hash_key(token)
        match = None
        # Comparamos contra TODAS las entradas en tiempo constante para no
        # filtrar información por diferencias de tiempo (timing attack).
        for entry in self._entries:
            if hmac.compare_digest(candidate, entry.key_hash):
                match = entry
        if match is None:
            return None
        return AccessToken(
            token="redacted",  # no guardamos el secreto en memoria más de lo necesario
            client_id=match.client_id,
            subject=match.client_id,
            scopes=list(match.scopes),
            resource=self._resource,
        )

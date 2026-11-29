"""Configuración leída desde variables de entorno.

Todo secreto vive en el entorno (o en .env), nunca en el código.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field


def load_dotenv(path: str | None = None) -> None:
    """Carga .env sin pisar variables ya definidas en el entorno.

    Busca en el directorio actual y, si no existe, en la raíz del proyecto
    (los clientes MCP suelen lanzar el servidor desde otro directorio).
    """
    from pathlib import Path

    candidates = [Path(path)] if path else [Path(".env"), Path(__file__).resolve().parents[2] / ".env"]
    p = next((c for c in candidates if c.is_file()), None)
    if p is None:
        return
    for line in p.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, _, value = line.partition("=")
            os.environ.setdefault(key.strip(), value.strip())


def _scopes(raw: str) -> frozenset[str]:
    return frozenset(s.strip() for s in raw.split(",") if s.strip())


@dataclass(frozen=True)
class Settings:
    local_principal: str = "usuario-local"
    # Por defecto, solo lectura: si alguien olvida configurar scopes, no puede escribir nada.
    local_scopes: frozenset[str] = field(default_factory=lambda: frozenset({"blog:read"}))
    api_keys: str = ""
    resource_url: str = "http://127.0.0.1:8000/mcp"
    audit_log: str = "logs/audit.jsonl"
    rate_limit_per_minute: int = 30
    confirm_ttl_seconds: int = 300
    # Exige que el CLIENTE MCP pregunte directamente al humano (elicitation) antes
    # de ejecutar una acción destructiva. Si el cliente no lo soporta, se rechaza.
    require_human_confirmation: bool = True

    @classmethod
    def from_env(cls, default_scopes: str = "blog:read") -> "Settings":
        return cls(
            local_principal=os.getenv("MCP_LOCAL_PRINCIPAL", "usuario-local"),
            local_scopes=_scopes(os.getenv("MCP_LOCAL_SCOPES", default_scopes)),
            api_keys=os.getenv("MCP_API_KEYS", ""),
            resource_url=os.getenv("MCP_RESOURCE_URL", "http://127.0.0.1:8000/mcp"),
            audit_log=os.getenv("MCP_AUDIT_LOG", "logs/audit.jsonl"),
            rate_limit_per_minute=int(os.getenv("MCP_RATE_LIMIT_PER_MINUTE", "30")),
            confirm_ttl_seconds=int(os.getenv("MCP_CONFIRM_TTL_SECONDS", "300")),
            require_human_confirmation=os.getenv("MCP_REQUIRE_HUMAN_CONFIRMATION", "true").lower() != "false",
        )


_LOOPBACK = {"127.0.0.1", "localhost", "::1"}


def http_transport_security(host: str):
    """Protección DNS rebinding / Host header para el modo HTTP.

    En 127.0.0.1 el SDK la activa solo. En cualquier otra interfaz exigimos una
    lista explícita de hosts permitidos: sin ella, el servidor no arranca.
    """
    from mcp.server.transport_security import TransportSecuritySettings

    if host in _LOOPBACK:
        return None
    hosts = [h.strip() for h in os.getenv("MCP_ALLOWED_HOSTS", "").split(",") if h.strip()]
    if not hosts:
        raise SystemExit(
            f"Escuchar en '{host}' expone el servidor a la red. Define MCP_ALLOWED_HOSTS "
            "(ej. mcp.miempresa.com:443) y publícalo solo detrás de un proxy con TLS."
        )
    origins = [o.strip() for o in os.getenv("MCP_ALLOWED_ORIGINS", "").split(",") if o.strip()]
    return TransportSecuritySettings(enable_dns_rebinding_protection=True, allowed_hosts=hosts, allowed_origins=origins)

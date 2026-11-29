"""Configuración leída desde variables de entorno.

Todo secreto vive en el entorno (o en .env), nunca en el código.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field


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

    @classmethod
    def from_env(cls) -> "Settings":
        return cls(
            local_principal=os.getenv("MCP_LOCAL_PRINCIPAL", "usuario-local"),
            local_scopes=_scopes(os.getenv("MCP_LOCAL_SCOPES", "blog:read")),
            api_keys=os.getenv("MCP_API_KEYS", ""),
            resource_url=os.getenv("MCP_RESOURCE_URL", "http://127.0.0.1:8000/mcp"),
            audit_log=os.getenv("MCP_AUDIT_LOG", "logs/audit.jsonl"),
            rate_limit_per_minute=int(os.getenv("MCP_RATE_LIMIT_PER_MINUTE", "30")),
            confirm_ttl_seconds=int(os.getenv("MCP_CONFIRM_TTL_SECONDS", "300")),
        )

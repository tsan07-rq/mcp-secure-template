"""Configuración leída desde variables de entorno.

Todo secreto vive en el entorno (o en .env), nunca en el código.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field


def load_dotenv(path: str = ".env") -> None:
    """Carga .env si existe, sin pisar variables ya definidas en el entorno."""
    from pathlib import Path

    p = Path(path)
    if not p.exists():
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
        )

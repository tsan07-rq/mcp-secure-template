"""El decorador @guard.tool: aplica todos los controles a cada tool.

En cada llamada, en este orden:
  1. Identifica al usuario (Principal).
  2. Verifica que tenga TODOS los scopes que la tool exige (mínimo privilegio).
  3. Aplica el rate limit por usuario y tool.
  4. Ejecuta la tool.
  5. Registra el resultado en la auditoría (ok, denied, rate_limited, error).

Los errores inesperados NO se devuelven tal cual al LLM (podrían filtrar
rutas, SQL o secretos): se registran y se responde con un mensaje genérico
y un id para buscarlo en el log.
"""

from __future__ import annotations

import functools
import inspect
import secrets
import time
from typing import Any, Callable

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations

from .audit import AuditLog
from .auth import AuthError, Principal, current_principal
from .config import Settings
from .confirm import ConfirmationError, ConfirmationStore
from .ratelimit import RateLimiter
from .ssrf import SSRFError


class Guard:
    def __init__(self, settings: Settings, *, audit: AuditLog | None = None):
        self.settings = settings
        self.audit = audit or AuditLog(settings.audit_log)
        self.limiter = RateLimiter(settings.rate_limit_per_minute)
        self.confirmations = ConfirmationStore(settings.confirm_ttl_seconds)
        # Registro de scopes por tool: sirve para documentar y auditar permisos.
        self.tool_scopes: dict[str, tuple[str, ...]] = {}

    def principal(self) -> Principal:
        return current_principal(self.settings)

    def tool(
        self,
        server: MCPServer,
        *,
        scopes: list[str],
        destructive: bool = False,
        idempotent: bool = False,
        open_world: bool = True,
        title: str | None = None,
    ) -> Callable:
        if not scopes:
            raise ValueError("Toda tool debe declarar al menos un scope.")

        def decorator(fn: Callable) -> Callable:
            name = fn.__name__
            self.tool_scopes[name] = tuple(scopes)
            is_async = inspect.iscoroutinefunction(fn)

            @functools.wraps(fn)
            async def wrapper(*args: Any, **kwargs: Any) -> Any:
                started = time.monotonic()
                params = dict(kwargs)
                principal_id = "desconocido"

                def log(outcome: str, detail: str = "") -> None:
                    self.audit.record(
                        principal=principal_id,
                        tool=name,
                        params=params,
                        outcome=outcome,
                        detail=detail,
                        duration_ms=int((time.monotonic() - started) * 1000),
                    )

                try:
                    principal = self.principal()
                except AuthError as e:
                    log("denied", str(e))
                    raise ToolError("No autenticado.") from None
                principal_id = principal.id

                missing = sorted(set(scopes) - principal.scopes)
                if missing:
                    log("denied", f"faltan scopes: {missing}")
                    raise ToolError(
                        f"Permiso denegado: esta tool requiere los scopes {missing}. "
                        "No reintentes; informa al usuario que debe pedir ese permiso."
                    )

                allowed, wait = self.limiter.allow(principal.id, name)
                if not allowed:
                    log("rate_limited")
                    raise ToolError(f"Límite de uso alcanzado. Espera {wait:.0f} segundos antes de reintentar.")

                try:
                    result = await fn(*args, **kwargs) if is_async else fn(*args, **kwargs)
                except (ToolError, ConfirmationError, SSRFError) as e:
                    # Errores esperados: su mensaje ya está pensado para el LLM.
                    log("error", str(e))
                    raise ToolError(str(e)) from None
                except Exception as e:  # noqa: BLE001
                    error_id = secrets.token_hex(4)
                    log("error", f"[{error_id}] {type(e).__name__}: {e}")
                    raise ToolError(
                        f"Error interno (id {error_id}). No es un problema de tus parámetros; "
                        "informa al usuario y no reintentes en bucle."
                    ) from None
                log("ok")
                return result

            annotations = ToolAnnotations(
                title=title,
                read_only_hint=not destructive and all(s.endswith(":read") for s in scopes),
                destructive_hint=destructive,
                idempotent_hint=idempotent,
                open_world_hint=open_world,
            )
            server.tool(name=name, title=title, annotations=annotations)(wrapper)
            return wrapper

        return decorator

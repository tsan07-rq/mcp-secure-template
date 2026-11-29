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
import logging
import secrets
import time
from typing import Any, Callable

from mcp.server.mcpserver import AcceptedElicitation, CancelledElicitation, Context, Elicit, MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations
from pydantic import BaseModel, Field

logger = logging.getLogger("mcp_secure")


def supports_elicitation(ctx: Context | None) -> bool:
    try:
        caps = ctx.client_capabilities if ctx is not None else None
    except ValueError:  # fuera de una petición MCP (p. ej. tests directos)
        return False
    return caps is not None and getattr(caps, "elicitation", None) is not None


class AprobacionHumana(BaseModel):
    aprobar: bool = Field(description="Marca para APROBAR esta acción. Déjalo sin marcar para rechazarla.")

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

    def approval_resolver(self, action: str) -> Callable:
        """Crea el 'resolver' que pide aprobación DIRECTA al humano (elicitation).

        El SDK lo ejecuta ANTES del cuerpo de la tool: en el protocolo 2026-07-28 la
        pregunta viaja como InputRequiredResult y el cliente se la muestra al
        usuario, fuera del LLM. El mensaje lo arma el servidor en 'preparar'
        (payload['resumen']), así que el LLM no puede maquillarlo.
        Uso en la tool:
            aprobacion: Annotated[ElicitationResult[AprobacionHumana], Resolve(resolver)]
        """
        guard = self

        async def resolver(confirm_token: str, ctx: Context):
            if not supports_elicitation(ctx):
                return CancelledElicitation()
            try:
                payload = guard.confirmations.peek(confirm_token, guard.principal().id, action)
            except (ConfirmationError, AuthError):
                # Token inválido: no se pregunta nada; el cuerpo de la tool
                # rechazará el token con un mensaje claro.
                return CancelledElicitation()
            return Elicit(str(payload.get("resumen", action))[:1000], AprobacionHumana)

        resolver.__name__ = f"aprobacion_{action}"
        return resolver

    def check_approval(self, ctx: Context | None, result: Any) -> str:
        """Valida, dentro del cuerpo de la tool, la respuesta del humano."""
        if not supports_elicitation(ctx):
            if self.settings.require_human_confirmation:
                raise ToolError(
                    "Este servidor exige confirmación humana directa y tu cliente MCP no soporta "
                    "'elicitation'. La acción NO se ejecutó. Informa al usuario: debe usar un cliente "
                    "compatible o hacer la acción manualmente."
                )
            return "no_verificada"
        if isinstance(result, AcceptedElicitation) and result.data.aprobar:
            return "aprobada_por_usuario"
        raise ToolError("El usuario NO aprobó la acción; no se ejecutó. No la reintentes salvo que el usuario lo pida.")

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
                # El Context del SDK no es un parámetro del usuario: no va al log.
                params = {k: v for k, v in kwargs.items() if not isinstance(v, (Context, BaseModel))}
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
                    # En la auditoría solo el tipo: el mensaje de una excepción puede
                    # contener datos (valores, rutas). El detalle completo va a stderr,
                    # que solo ve el operador, nunca el LLM.
                    log("error", f"[{error_id}] {type(e).__name__}")
                    logger.exception("Error interno %s en %s", error_id, name)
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

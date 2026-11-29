"""Cliente HTTP endurecido para hablar con la API de origen.

- Valida el host contra SSRF antes de la primera petición.
- Timeouts cortos, sin seguir redirecciones (una redirección podría llevar a
  un host interno y saltarse la validación).
- Los links absolutos que devuelve la API (paginación) solo se siguen si
  apuntan al MISMO esquema y host: si no, es un posible SSRF.
- Convierte errores HTTP en mensajes que el LLM puede entender y corregir.
"""

from __future__ import annotations

import time
from typing import Any
from urllib.parse import urlsplit

import anyio
import httpx
from mcp.server.mcpserver.exceptions import ToolError

from .ssrf import validate_outbound_url
from .untrusted import scan


class SafeApiClient:
    def __init__(
        self,
        base_url: str,
        *,
        headers: dict[str, str] | None = None,
        auth: httpx.Auth | tuple[str, str] | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
        validate_host: bool = True,
        timeout: float = 10.0,
    ):
        self.base_url = base_url.rstrip("/")
        parts = urlsplit(self.base_url)
        self._scheme = parts.scheme
        self._host = parts.hostname or ""
        self._validated = not validate_host
        self._client = httpx.AsyncClient(
            base_url=self.base_url,
            headers=headers or {},
            auth=auth,
            timeout=timeout,
            follow_redirects=False,
            transport=transport,
        )

    def _ensure_validated(self) -> None:
        if not self._validated:
            validate_outbound_url(self.base_url, {self._host})
            self._validated = True

    def same_origin(self, url: str) -> bool:
        parts = urlsplit(url)
        base = urlsplit(self.base_url)
        try:
            same_port = parts.port == base.port
        except ValueError:  # puerto malformado
            return False
        return (
            parts.scheme == self._scheme
            and (parts.hostname or "") == self._host
            and same_port
            and not parts.username
            and not parts.password
        )

    async def request(self, method: str, path: str, **kwargs: Any) -> Any:
        if not path.startswith("/") or ".." in path or "://" in path:
            raise ToolError("Ruta de API inválida.")
        return await self._send(method, path, **kwargs)

    async def get_absolute(self, url: str) -> Any:
        """GET a un link absoluto devuelto por la API (p. ej. 'links.next')."""
        if not self.same_origin(url):
            raise ToolError("La API devolvió un link a otro dominio; se bloqueó por seguridad.")
        return await self._send("GET", url)

    async def _send(self, method: str, url: str, **kwargs: Any) -> Any:
        self._ensure_validated()
        # Solo los GET se reintentan: repetir un POST/PATCH podría duplicar una cita.
        attempts = 2 if method == "GET" else 1
        for attempt in range(attempts):
            last = attempt == attempts - 1
            try:
                resp = await self._client.request(method, url, **kwargs)
            except httpx.TimeoutException:
                if last:
                    raise ToolError("La API de origen tardó demasiado. Intenta de nuevo en unos segundos.") from None
            except httpx.HTTPError:
                if last:
                    raise ToolError("No se pudo conectar con la API de origen.") from None
            else:
                if resp.status_code in (502, 503, 504) and not last:
                    await anyio.sleep(0.5)
                    continue
                break
            await anyio.sleep(0.5)
        if resp.status_code == 404:
            raise ToolError("El recurso no existe. Verifica el ID (puedes buscarlo primero con una tool de búsqueda).")
        if resp.status_code in (401, 403):
            raise ToolError("La API de origen rechazó las credenciales del servidor. Informa al administrador.")
        if resp.status_code == 429:
            wait = _seconds_until(resp.headers.get("X-RateLimit-Reset"))
            raise ToolError(f"La API de origen está limitando las peticiones. Espera {wait} segundos.")
        if resp.status_code == 422:
            detail = _short(resp.text)
            # El texto de error de la API también es dato externo: si trae patrones
            # de inyección, no se reenvía al LLM.
            if scan(detail):
                detail = "(detalle omitido por seguridad)"
            raise ToolError(f"La API rechazó los datos enviados: {detail}")
        if resp.status_code >= 400:
            raise ToolError(f"La API de origen respondió con error {resp.status_code}.")
        return resp.json() if resp.content else None

    async def get(self, path: str, **kwargs: Any) -> Any:
        return await self.request("GET", path, **kwargs)

    async def post(self, path: str, **kwargs: Any) -> Any:
        return await self.request("POST", path, **kwargs)

    async def patch(self, path: str, **kwargs: Any) -> Any:
        return await self.request("PATCH", path, **kwargs)

    async def delete(self, path: str, **kwargs: Any) -> Any:
        return await self.request("DELETE", path, **kwargs)


def _seconds_until(reset_header: str | None) -> int:
    try:
        return max(1, int(float(reset_header) - time.time()))
    except (TypeError, ValueError):
        return 60


def _short(text: str, limit: int = 200) -> str:
    text = " ".join(text.split())
    return text[:limit] + ("…" if len(text) > limit else "")

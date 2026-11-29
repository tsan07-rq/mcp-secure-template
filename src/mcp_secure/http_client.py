"""Cliente HTTP endurecido para hablar con la API de origen.

- Valida el host contra SSRF antes de la primera petición.
- Timeouts cortos, sin seguir redirecciones (una redirección podría llevar a
  un host interno y saltarse la validación).
- Convierte errores HTTP en mensajes que el LLM puede entender y corregir.
"""

from __future__ import annotations

from typing import Any
from urllib.parse import urlsplit

import httpx
from mcp.server.mcpserver.exceptions import ToolError

from .ssrf import validate_outbound_url


class SafeApiClient:
    def __init__(
        self,
        base_url: str,
        *,
        headers: dict[str, str] | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
        validate_host: bool = True,
        timeout: float = 10.0,
    ):
        self.base_url = base_url.rstrip("/")
        self._host = urlsplit(self.base_url).hostname or ""
        self._validated = not validate_host
        self._client = httpx.AsyncClient(
            base_url=self.base_url,
            headers=headers or {},
            timeout=timeout,
            follow_redirects=False,
            transport=transport,
        )

    def _ensure_validated(self) -> None:
        if not self._validated:
            validate_outbound_url(self.base_url, {self._host})
            self._validated = True

    async def request(self, method: str, path: str, **kwargs: Any) -> Any:
        if not path.startswith("/") or ".." in path or "://" in path:
            raise ToolError("Ruta de API inválida.")
        self._ensure_validated()
        try:
            resp = await self._client.request(method, path, **kwargs)
        except httpx.TimeoutException:
            raise ToolError("La API de origen tardó demasiado. Intenta de nuevo en unos segundos.") from None
        except httpx.HTTPError:
            raise ToolError("No se pudo conectar con la API de origen.") from None
        if resp.status_code == 404:
            raise ToolError("El recurso no existe. Verifica el ID (puedes buscarlo primero con una tool de búsqueda).")
        if resp.status_code in (401, 403):
            raise ToolError("La API de origen rechazó las credenciales del servidor. Informa al administrador.")
        if resp.status_code == 429:
            raise ToolError("La API de origen está limitando las peticiones. Espera un minuto.")
        if resp.status_code >= 400:
            raise ToolError(f"La API de origen respondió con error {resp.status_code}.")
        return resp.json() if resp.content else None

    async def get(self, path: str, **kwargs: Any) -> Any:
        return await self.request("GET", path, **kwargs)

    async def delete(self, path: str, **kwargs: Any) -> Any:
        return await self.request("DELETE", path, **kwargs)

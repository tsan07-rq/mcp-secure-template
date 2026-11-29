"""Prueba un servidor en modo HTTP con el cliente oficial del SDK.

Uso:
  python scripts/probar_http.py <url> <api_key>
  python scripts/probar_http.py http://127.0.0.1:8000/mcp mcpk_...
"""

import asyncio
import json
import sys

import httpx2
from mcp import Client
from mcp.client.streamable_http import streamable_http_client


async def main(url: str, key: str) -> None:
    http = httpx2.AsyncClient(headers={"Authorization": f"Bearer {key}"}, timeout=30)
    async with Client(streamable_http_client(url, http_client=http)) as client:
        tools = await client.list_tools()
        print("Tools:", [t.name for t in tools.tools])
        r = await client.call_tool("blog_resumen_usuario", {"usuario_id": 1})
        print("blog_resumen_usuario ->", json.loads(r.content[0].text)["nombre"])
        r = await client.call_tool("blog_preparar_eliminar_publicacion", {"publicacion_id": 1})
        print("blog_preparar_eliminar_publicacion -> is_error =", r.is_error, "|", r.content[0].text[:120])


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    asyncio.run(main(sys.argv[1], sys.argv[2]))

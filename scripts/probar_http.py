"""Prueba el servidor del blog en modo HTTP con el cliente oficial del SDK.

Uso:
  python scripts/probar_http.py <url> <api_key> [aprobar|rechazar]

Con una key que tenga blog:write, prueba también el flujo de eliminación con
aprobación humana (elicitation) sobre HTTP real. 'aprobar' simula que el humano
aprueba; 'rechazar', que no.
"""

import asyncio
import json
import sys

import httpx2
from mcp import Client, types
from mcp.client.streamable_http import streamable_http_client


async def main(url: str, key: str, respuesta: str) -> None:
    async def humano(context, params):
        print(f"  [el cliente le pregunta al humano] {params.message}")
        return types.ElicitResult(action="accept", content={"aprobar": respuesta == "aprobar"})

    http = httpx2.AsyncClient(headers={"Authorization": f"Bearer {key}"}, timeout=30)
    async with Client(streamable_http_client(url, http_client=http), elicitation_callback=humano) as client:
        tools = await client.list_tools()
        print("Tools:", [t.name for t in tools.tools])
        r = await client.call_tool("blog_resumen_usuario", {"usuario_id": 1})
        print("blog_resumen_usuario ->", json.loads(r.content[0].text)["nombre"])
        r = await client.call_tool("blog_preparar_eliminar_publicacion", {"publicacion_id": 1})
        print("preparar -> is_error =", r.is_error, "|", r.content[0].text[:100])
        if not r.is_error:
            token = json.loads(r.content[0].text)["confirm_token"]
            r = await client.call_tool("blog_confirmar_eliminar_publicacion", {"confirm_token": token})
            print("confirmar -> is_error =", r.is_error, "|", r.content[0].text[:160])


if __name__ == "__main__":
    if len(sys.argv) not in (3, 4):
        sys.exit(__doc__)
    asyncio.run(main(sys.argv[1], sys.argv[2], sys.argv[3] if len(sys.argv) == 4 else "aprobar"))

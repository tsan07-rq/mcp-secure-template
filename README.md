# mcp-secure-template

Plantilla base para construir **servidores MCP seguros y auditables** en Python
(SDK oficial `mcp` 2.x). Cada servidor nuevo para un cliente parte de aquí:
cambias la API y las tools, y los controles de seguridad ya vienen puestos.

Incluye un servidor de ejemplo sobre la API pública de pruebas JSONPlaceholder
(un blog falso) con los patrones clave:

| Tool | Patrón que enseña |
|------|-------------------|
| `blog_buscar_publicaciones` | Lectura filtrada y paginada, con texto externo marcado como no confiable |
| `blog_resumen_usuario` | Flujo de trabajo: 3 endpoints en una sola llamada |
| `blog_preparar_eliminar_publicacion` | Paso 1 de una acción destructiva: borrador y `confirm_token` |
| `blog_confirmar_eliminar_publicacion` | Paso 2: solo con el token, de un solo uso |

Los controles de seguridad están detallados en [SECURITY.md](SECURITY.md).

## Instalación

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"
copy .env.example .env
```

## Probar

```powershell
.\.venv\Scripts\python.exe -m pytest -q
```

## Usarlo con Claude Code (modo local, stdio)

```powershell
claude mcp add blog-seguro --env MCP_LOCAL_SCOPES=blog:read -- "$PWD\.venv\Scripts\python.exe" -m mcp_secure.server
```

Para permitir también eliminar (siempre con confirmación en dos pasos), usa
`MCP_LOCAL_SCOPES=blog:read,blog:write`.

## Modo remoto (Streamable HTTP)

1. Genera una API key para el cliente (la key en claro se muestra una sola vez):
   ```powershell
   .\.venv\Scripts\python.exe -m mcp_secure.keys cliente-demo blog:read
   ```
2. Copia la línea `hash:cliente:scopes` en `MCP_API_KEYS` dentro de `.env`.
3. Arranca el servidor:
   ```powershell
   .\.venv\Scripts\python.exe -m mcp_secure.server --transport http --port 8000
   ```
4. Pruébalo con el cliente oficial:
   ```powershell
   .\.venv\Scripts\python.exe scripts\probar_http.py http://127.0.0.1:8000/mcp <tu_api_key>
   ```

En producción va detrás de un proxy con TLS (https), nunca expuesto directamente.

## Estructura

```
src/mcp_secure/
  config.py       configuración desde variables de entorno
  auth.py         identidad, API keys hasheadas, verificador de tokens
  keys.py         generador de API keys
  guard.py        decorador @guard.tool: scopes + rate limit + auditoría + errores
  audit.py        auditoría JSONL con cadena de hashes
  confirm.py      confirmación en dos pasos
  untrusted.py    marcado de texto externo y detección de inyecciones
  ssrf.py         validación de URLs salientes
  http_client.py  cliente HTTP endurecido para la API de origen
  server.py       servidor de ejemplo (lo que cambias por cada cliente)
tests/            tests de las tools y de cada control
scripts/          utilidades de prueba
```

## Adaptarlo a un cliente nuevo

1. Copia `server.py` y cambia `API_BASE`, las credenciales (en `.env`) y las tools.
2. Diseña tools por **tarea**, no por endpoint, y escribe docstrings que digan cuándo usarlas y cuándo no.
3. Toda acción que escriba, borre o mueva dinero va con el patrón preparar → confirmar.
4. Envuelve con `untrusted()` todo texto libre que venga de la API.
5. Agrega tests con la API simulada (ver `tests/conftest.py`) y actualiza `SECURITY.md`.

# Seguridad — mcp-secure-template

Checklist de controles implementados, en qué archivo están y qué riesgo
cubren. Referencias: guía de la NSA *"Model Context Protocol (MCP): Security
Design Considerations for AI-Driven Automation"* (mayo 2026), notas de
investigación de la Cloud Security Alliance (2026) y la taxonomía MCP-38.

> Este documento también sirve como entregable: cada servidor para un
> cliente se entrega con una copia actualizada de este checklist.

## Controles implementados

| # | Control | Riesgo que mitiga | Dónde | Test |
|---|---------|-------------------|-------|------|
| 1 | **Mínimo privilegio por tool**: cada tool declara scopes; sin el scope, se deniega | Agente o usuario con más permisos de los necesarios | `guard.py` | `test_sin_scope_de_escritura_se_deniega_y_audita` |
| 2 | **Solo lectura por defecto** en modo local si no se configuran scopes | Configuración olvidada que da escritura | `config.py` | — |
| 3 | **Auditoría de cada llamada**: quién, qué tool, parámetros resumidos, resultado, duración | Falta de trazabilidad (requisito central de la NSA) | `audit.py` | `test_*audita`, `test_rate_limit` |
| 4 | **Auditoría a prueba de manipulación** (cadena de hashes SHA-256) | Borrado o edición de registros para ocultar acciones | `audit.py` | `test_auditoria_detecta_manipulacion` |
| 5 | **Sin secretos en la auditoría**: los campos tipo token/key/password se ocultan | Filtración de credenciales por los logs | `audit.py` | `test_resumen_de_parametros_oculta_secretos`, `test_flujo_de_dos_pasos` |
| 6 | **Confirmación humana en dos pasos** para acciones destructivas (token de un solo uso, con expiración, ligado al usuario y a la acción) | Prompt injection que ejecuta una acción peligrosa en un solo paso | `confirm.py` | `test_flujo_de_dos_pasos`, `test_confirmacion_*` |
| 7 | **Marcado de texto no confiable** + recorte + detección de patrones de inyección y caracteres invisibles | Indirect prompt injection desde datos de la API | `untrusted.py` | `test_detecta_inyecciones` |
| 8 | **Anti-SSRF**: solo https, allowlist de hosts, sin credenciales en la URL, IPs resueltas deben ser públicas | Que el servidor llame a servicios internos o a la metadata de la nube | `ssrf.py` | `test_ssrf_*` |
| 9 | **Cliente HTTP endurecido**: timeouts, sin seguir redirecciones, validación de rutas | Redirecciones a hosts internos, path traversal, cuelgues | `http_client.py` | — |
| 10 | **Rate limiting** por usuario y tool | Agentes en bucle, abuso, costos | `ratelimit.py` | `test_rate_limit*` |
| 11 | **Errores sin filtrar internos**: los inesperados se registran con un id y se responde un mensaje genérico | Fuga de rutas, SQL o trazas al LLM | `guard.py` | — |
| 12 | **Validación estricta de entradas** (Pydantic: rangos, patrones, longitudes) | Parámetros alucinados o maliciosos | `server.py` | `test_parametro_fuera_de_rango_se_rechaza` |
| 13 | **API keys guardadas como hash** + comparación en tiempo constante | Robo de la configuración; timing attacks | `auth.py` | `test_verificador_de_api_keys` |
| 14 | **HTTP sin token nunca usa la identidad local** | Escalada de privilegios en modo remoto | `auth.py` | `test_http_sin_token_no_cae_al_usuario_local` |
| 15 | **Validación de audiencia** del token (`validate_token_resource`) | Tokens emitidos para otro servicio | `server.py` | — |
| 16 | **Escucha en 127.0.0.1 por defecto** en modo HTTP | Exponer el servidor a la red por accidente | `server.py` | — |
| 17 | **Anotaciones MCP** (`readOnlyHint`, `destructiveHint`) para que el cliente pida confirmación | El cliente trata igual tools inofensivas y peligrosas | `guard.py` | `test_anotaciones_de_las_tools` |
| 18 | **Logs de httpx en nivel WARNING** | URLs con datos sensibles en los logs | `server.py` | — |

## Pendiente (siguiente etapa). No se debe prometer al cliente hasta que esté hecho

- **OAuth 2.1 real** (PKCE, refresh tokens con rotación, validación de `iss` según RFC 9207) con un proveedor de identidad (Auth0, Keycloak, Entra ID). Hoy el modo HTTP usa API keys; sirve para pilotos e integraciones máquina a máquina, no para usuarios finales de una empresa.
- **Ocultar las tools** que el usuario no tiene permiso de usar (hoy se ven pero se deniegan al llamarlas).
- **Almacenes compartidos** (Redis o KV) para el rate limit y las confirmaciones cuando haya varias réplicas o serverless. Hoy están en memoria.
- **Auditar también los errores de validación** de Pydantic, que hoy ocurren antes de que corra el guard.
- **Fijar la IP resuelta** (DNS pinning) en el cliente HTTP para cerrar la ventana de DNS rebinding.
- **Releases firmadas** y hash publicado de las definiciones de las tools (protección contra rug pulls).
- **Escaneo de dependencias** en CI (`pip-audit`) y un Dockerfile con usuario no root.

## Límites honestos

- La detección de prompt injection es **heurística**: reduce el riesgo, no lo elimina. Las defensas fuertes son el mínimo privilegio y la confirmación humana.
- La cadena de hashes **detecta** manipulación, pero no la impide: alguien con acceso al disco podría reescribir el archivo completo. Para eso, envía los logs a un sistema externo (SIEM o almacenamiento WORM).

## Reportar una vulnerabilidad

Escribe al responsable del proyecto por un canal privado. No abras un issue público.

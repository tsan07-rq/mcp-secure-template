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
| 6 | **Dos pasos** para acciones destructivas: preparar devuelve un borrador y un token de un solo uso, con expiración, ligado al usuario y a la acción | Acciones ejecutadas sin revisar un borrador | `confirm.py` | `test_flujo_de_dos_pasos`, `test_confirmacion_*` |
| 6b | **Aprobación humana directa (elicitation)**: antes de ejecutar, el *cliente MCP* le muestra al usuario un resumen armado por el servidor y le pide aprobarlo. Va fuera del LLM, así que una instrucción inyectada no puede aprobar. Si el cliente no soporta elicitation, la acción se rechaza (`MCP_REQUIRE_HUMAN_CONFIRMATION=true` por defecto) | Agente manipulado que prepara y confirma solo (**hallazgo crítico de la auditoría**) | `guard.py` (`approval_resolver`) | `test_agente_solo_no_puede_agendar`, `test_inyeccion_en_nombre_no_cancela_sin_humano` |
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
| 18 | **Logs de httpx y del SDK en nivel WARNING** | URLs o mensajes con datos sensibles en los logs | `server.py` | — |
| 19 | **Errores inesperados**: en la auditoría solo queda el tipo de excepción; el detalle va a stderr (operador), nunca al LLM | Valores, rutas o secretos dentro del mensaje de una excepción | `guard.py` | `test_error_inesperado_no_filtra_detalles` |
| 20 | **Texto de error 422 de la API filtrado**: si trae patrones de inyección, no se reenvía | Prompt injection a través de mensajes de error | `http_client.py` | `test_error_422_con_inyeccion_no_llega_al_llm` |
| 21 | **Reintentos solo para GET** (timeouts, 502-504); nunca para escrituras | Duplicar una cita o un pago al reintentar | `http_client.py` | `test_reintenta_get_ante_503`, `test_no_reintenta_escrituras` |
| 22 | **Links de paginación: mismo esquema, host Y puerto** | SSRF hacia otro puerto del mismo host | `http_client.py` | `test_same_origin_*` |
| 23 | **Modo HTTP fuera de 127.0.0.1 exige `MCP_ALLOWED_HOSTS`** (protección DNS rebinding / Host header); si no, no arranca | Exponer el servidor a la red sin validación de Host | `config.py` | `test_http_expuesto_*` |
| 24 | **Tope de 20 acciones pendientes por usuario** | Agente en bucle que llena la memoria de tokens | `confirm.py` | `test_limite_de_acciones_pendientes` |
| 25 | **Dependencias fijadas** (`requirements.lock`) y escaneadas con `pip-audit` en CI | Paquete comprometido o con CVE (supply chain, rug pull) | `requirements.lock`, `.github/workflows/ci.yml` | CI |

## Controles adicionales del servidor de Cliniko (`cliniko_mcp`)

| # | Control | Riesgo que mitiga | Test |
|---|---------|-------------------|------|
| C1 | **Minimización de datos de salud**: solo se exponen datos de agenda; nunca notas clínicas, alertas, adjuntos, seguro médico ni datos de contacto | Filtración de la historia clínica por prompt injection o error del agente | `test_buscar_paciente_minimiza_datos`, `test_agenda_no_expone_notas_clinicas` |
| C2 | **Nombres de pacientes tratados como texto no confiable**: cualquiera puede escribir instrucciones en su nombre al reservar en línea | Indirect prompt injection desde el campo nombre | `test_sin_seguimiento_y_alerta_de_inyeccion` |
| C3 | **Auditoría sin datos personales**: se registran IDs, no nombres ni motivos | Que el log se convierta en otra base de datos sensible | `test_auditoria_no_guarda_datos_personales` |
| C4 | **Paginación solo dentro del mismo host**: un link `next` a otro dominio se bloquea | SSRF y exfiltración de la API key hacia otro servidor | `test_paginacion_bloquea_links_a_otro_dominio` |
| C5 | **Shard validado con regex** antes de construir la URL base | Que una key manipulada desvíe las peticiones a otro host | `test_shard_desde_la_key` |
| C6 | **No se agenda en horarios inventados**: antes del borrador se comprueba que el hueco exista en Cliniko | Agente que alucina horarios o genera dobles reservas | `test_no_agenda_horarios_inventados` |
| C7 | **No se cancelan citas pasadas ni ya canceladas** | Acciones sin sentido que ensucian el historial | `test_no_cancela_citas_invalidas` |
| C8 | **Topes de consulta** (5 páginas, 6 combinaciones sede/profesional) | Agotar el rate limit de Cliniko (200/min) o saturar el contexto | — |
| C9 | **User-Agent con contacto obligatorio**, validado al arrancar | Bloqueo de la integración por parte de Cliniko | `test_user_agent_obligatorio` |
| C10 | **429 de Cliniko traducido** con el tiempo de espera de `X-RateLimit-Reset` | Agente que reintenta en bucle | — |
| C11 | **Scopes separados**: `cliniko:book` (agendar) y `cliniko:cancel` (cancelar) | Que quien solo debe agendar pueda cancelar | `test_quien_agenda_no_puede_cancelar` |
| C12 | **El hueco se verifica de nuevo al confirmar** | Doble reserva si alguien ocupó el horario mientras se esperaba la aprobación | `test_reverifica_el_hueco_al_confirmar` |
| C13 | **Seguimiento sin falsos positivos**: la cita futura se busca por la lista de IDs de los candidatos, no bajando todas las citas | Llamar a pacientes que ya tienen cita (error operativo y de privacidad) | `test_sin_seguimiento_sin_falsos_positivos_con_muchas_citas` |
| C14 | **Agenda paginada** (50 por página) y búsqueda de pacientes con mínimo 3 letras | Saturar el contexto del agente; enumerar pacientes con búsquedas de 2 letras | `test_agenda_paginada_no_satura_el_contexto`, `test_buscar_paciente_exige_3_letras` |

## Pendiente (siguiente etapa). No se debe prometer al cliente hasta que esté hecho

- **OAuth 2.1 real** (PKCE, refresh tokens con rotación, validación de `iss` según RFC 9207) con un proveedor de identidad (Auth0, Keycloak, Entra ID). Hoy el modo HTTP usa API keys; sirve para pilotos e integraciones máquina a máquina, no para usuarios finales de una empresa.
- **Ocultar las tools** que el usuario no tiene permiso de usar (hoy se ven pero se deniegan al llamarlas).
- **Almacenes compartidos** (Redis o KV) para el rate limit y las confirmaciones cuando haya varias réplicas o serverless. Hoy están en memoria.
- **Auditar también los errores de validación** de Pydantic, que hoy ocurren antes de que corra el guard.
- **Fijar la IP resuelta** (DNS pinning) en el cliente HTTP para cerrar la ventana de DNS rebinding.
- **Releases firmadas** y hash publicado de las definiciones de las tools (protección contra rug pulls).
- **Dockerfile** con usuario no root.
- **Rotación y expiración** de las API keys del modo HTTP (hoy no expiran).

## Límites honestos

- La detección de prompt injection es **heurística**: reduce el riesgo, no lo elimina. Las defensas fuertes son el mínimo privilegio y la aprobación humana.
- La **aprobación humana depende del cliente MCP**: un cliente bien hecho le pregunta al usuario, pero un cliente automatizado podría responder solo. Por eso el servidor también aplica los controles que no dependen del cliente: scopes, verificación del hueco, límites y auditoría.
- La cadena de hashes **detecta** manipulación, pero no la impide: alguien con acceso al disco podría reescribir el archivo completo. Para eso, envía los logs a un sistema externo (SIEM o almacenamiento WORM).

## Reportar una vulnerabilidad

Escribe al responsable del proyecto por un canal privado. No abras un issue público.

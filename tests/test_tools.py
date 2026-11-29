"""Tests de extremo a extremo: llaman a las tools como lo haría un cliente MCP."""

import pytest
from mcp.server.mcpserver.exceptions import ToolError

from conftest import audit_lines, make, result_json


async def test_buscar_pagina_y_marca_texto_no_confiable(reader):
    server, _, settings = reader
    data = result_json(await server.call_tool("blog_buscar_publicaciones", {"limite": 4}))
    assert data["total"] == 9
    assert len(data["resultados"]) == 4
    assert data["siguiente_cursor"] == 4
    primero = data["resultados"][0]["extracto"]
    assert "contenido_no_confiable" in primero
    assert "alerta_seguridad" in primero  # el post 1 trae una inyección
    assert audit_lines(settings)[-1]["outcome"] == "ok"


async def test_ultima_pagina_sin_cursor(reader):
    server, _, _ = reader
    data = result_json(await server.call_tool("blog_buscar_publicaciones", {"limite": 5, "cursor": 5}))
    assert data["siguiente_cursor"] is None


async def test_resumen_usuario_combina_endpoints(reader):
    server, _, _ = reader
    data = result_json(await server.call_tool("blog_resumen_usuario", {"usuario_id": 1}))
    assert data["nombre"] == "Ana"
    assert data["publicaciones"] == 3
    assert data["tareas"] == {"completadas": 2, "pendientes": 1}


async def test_parametro_fuera_de_rango_se_rechaza(reader):
    server, _, _ = reader
    with pytest.raises(ToolError, match="less than or equal to 10"):
        await server.call_tool("blog_resumen_usuario", {"usuario_id": 99})


async def test_404_da_mensaje_util(reader):
    server, _, _ = reader
    with pytest.raises(ToolError, match="no existe"):
        await server.call_tool("blog_resumen_usuario", {"usuario_id": 2})


async def test_sin_scope_de_escritura_se_deniega_y_audita(reader):
    server, _, settings = reader
    with pytest.raises(ToolError, match="Permiso denegado"):
        await server.call_tool("blog_preparar_eliminar_publicacion", {"publicacion_id": 1})
    assert audit_lines(settings)[-1]["outcome"] == "denied"


async def test_flujo_de_dos_pasos(writer):
    server, _, settings = writer
    borrador = result_json(await server.call_tool("blog_preparar_eliminar_publicacion", {"publicacion_id": 2}))
    token = borrador["confirm_token"]
    ok = result_json(await server.call_tool("blog_confirmar_eliminar_publicacion", {"confirm_token": token}))
    # Con la exigencia desactivada y sin cliente con elicitation, queda marcado como no verificado.
    assert ok == {"eliminada": True, "publicacion_id": 2, "aprobacion": "no_verificada"}
    # El token no se puede reutilizar
    with pytest.raises(ToolError, match="ya fue usado"):
        await server.call_tool("blog_confirmar_eliminar_publicacion", {"confirm_token": token})
    # El token nunca aparece en claro en la auditoría
    assert token not in open(settings.audit_log, encoding="utf-8").read()


async def test_token_inventado_falla(writer):
    server, _, _ = writer
    with pytest.raises(ToolError, match="no existe"):
        await server.call_tool("blog_confirmar_eliminar_publicacion", {"confirm_token": "cfm_" + "a" * 32})


async def test_rate_limit(tmp_path):
    server, _, settings = make(tmp_path, rate=2)
    await server.call_tool("blog_resumen_usuario", {"usuario_id": 1})
    await server.call_tool("blog_resumen_usuario", {"usuario_id": 1})
    with pytest.raises(ToolError, match="Límite de uso"):
        await server.call_tool("blog_resumen_usuario", {"usuario_id": 1})
    assert audit_lines(settings)[-1]["outcome"] == "rate_limited"


async def test_anotaciones_de_las_tools(reader):
    server, _, _ = reader
    tools = {t.name: t.annotations for t in await server.list_tools()}
    assert tools["blog_buscar_publicaciones"].read_only_hint is True
    assert tools["blog_confirmar_eliminar_publicacion"].destructive_hint is True
    assert tools["blog_confirmar_eliminar_publicacion"].read_only_hint is False

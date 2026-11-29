"""Tests del servidor de Cliniko contra la API simulada."""

import base64
import json

import pytest
from mcp.server.mcpserver.exceptions import ToolError

from cliniko_fake import NOW, FakeCliniko
from cliniko_mcp.api import make_client
from cliniko_mcp.config import ClinikoSettings, shard_from_key
from cliniko_mcp.server import create_server
from mcp_secure.audit import AuditLog
from mcp_secure.config import Settings
from mcp_secure.guard import Guard

UA = "ClinicaDemo MCP (demo@ejemplo.com)"


def build(tmp_path, scopes=("cliniko:read",), page_size=100):
    fake = FakeCliniko(page_size=page_size)
    settings = Settings(local_principal="recepcion", local_scopes=frozenset(scopes), audit_log=str(tmp_path / "audit.jsonl"))
    cliniko = ClinikoSettings(api_key="MS0xMjM0NTY3ODk-au1", user_agent=UA)
    api = make_client(cliniko, transport=fake.transport)
    guard = Guard(settings, audit=AuditLog(settings.audit_log))
    server, _ = create_server(settings, cliniko, api=api, guard=guard, now=lambda: NOW)
    return server, fake, settings


async def call(server, tool, args=None):
    r = await server.call_tool(tool, args or {})
    return json.loads(r.content[0].text)


@pytest.fixture
def ro(tmp_path):
    return build(tmp_path)


@pytest.fixture
def rw(tmp_path):
    return build(tmp_path, scopes=("cliniko:read", "cliniko:write"))


# ---------------------------------------------------------------- configuración

def test_shard_desde_la_key():
    assert shard_from_key("abc123-uk2") == "uk2"
    assert shard_from_key("abc123") == "au1"
    assert shard_from_key("abc-evil.com/x") == "au1"  # sufijo manipulado: no cambia el host
    assert ClinikoSettings(api_key="k-ca1", user_agent=UA).base_url == "https://api.ca1.cliniko.com/v1"


@pytest.mark.parametrize("ua", ["", "MiApp", "MiApp (sin-email)", "MiApp(a@b.com)"])
def test_user_agent_obligatorio(ua):
    with pytest.raises(ValueError):
        ClinikoSettings(api_key="k", user_agent=ua)


async def test_cabeceras_y_basic_auth(ro):
    server, fake, _ = ro
    await call(server, "cliniko_catalogo_clinica")
    req = fake.requests[0]
    assert req.headers["User-Agent"] == UA
    assert req.headers["Accept"] == "application/json"
    assert base64.b64decode(req.headers["Authorization"].split()[1]).decode() == "MS0xMjM0NTY3ODk-au1:"


# ---------------------------------------------------------------- lectura

async def test_catalogo_excluye_inactivos(ro):
    server, _, _ = ro
    data = await call(server, "cliniko_catalogo_clinica")
    assert data["profesionales"] == ["Dra. Laura Vega", "Pablo Ríos"]
    assert data["sedes"][0]["zona_horaria"] == "America/Guayaquil"


async def test_agenda_de_hoy_en_hora_local(ro):
    server, _, _ = ro
    data = await call(server, "cliniko_agenda_del_dia")
    assert data["fecha"] == "2026-12-01"
    assert [c["hora"] for c in data["citas"]] == ["09:00", "14:00"]  # UTC-5
    assert data["citas"][0]["profesional"] == "Dra. Laura Vega"
    assert data["citas"][0]["tipo_cita"] == "Fisioterapia"
    assert "contenido_no_confiable" in data["citas"][0]["paciente"]
    con = await call(server, "cliniko_agenda_del_dia", {"incluir_canceladas": True})
    assert con["por_estado"] == {"programada": 2, "cancelada": 1}


async def test_agenda_no_expone_notas_clinicas(ro):
    server, _, _ = ro
    text = json.dumps(await call(server, "cliniko_agenda_del_dia"))
    assert "NOTA CLINICA PRIVADA" not in text


async def test_nombre_desconocido_lista_opciones(ro):
    server, _, _ = ro
    with pytest.raises(ToolError, match="Opciones válidas: Dra. Laura Vega, Pablo Ríos"):
        await call(server, "cliniko_agenda_del_dia", {"profesional": "Dr. House"})


async def test_huecos_combinan_profesionales_y_ordenan(ro):
    server, _, _ = ro
    data = await call(server, "cliniko_buscar_huecos_libres", {"tipo_cita": "consulta", "desde": "2026-12-02", "dias": 2})
    assert [(h["inicio"], h["profesional"]) for h in data["huecos"]] == [
        ("2026-12-02T08:00", "Pablo Ríos"),
        ("2026-12-02T09:00", "Dra. Laura Vega"),
        ("2026-12-02T10:00", "Dra. Laura Vega"),
    ]
    assert data["huecos"][0]["dia"] == "miércoles"


async def test_huecos_no_acepta_fechas_pasadas(ro):
    server, _, _ = ro
    with pytest.raises(ToolError, match="anterior a hoy"):
        await call(server, "cliniko_buscar_huecos_libres", {"tipo_cita": "Consulta inicial", "desde": "2026-11-01"})


async def test_buscar_paciente_minimiza_datos(ro):
    server, _, _ = ro
    data = await call(server, "cliniko_buscar_paciente", {"nombre": "Pérez"})
    assert data["total"] == 2
    ana = next(p for p in data["pacientes"] if p["paciente_id"] == 1)
    assert ana["anio_nacimiento"] == "1990"
    assert ana["proxima_cita"]["cita_id"] == 3
    text = json.dumps(data, ensure_ascii=False)
    for secreto in ("MEDICARE-SECRETO-123", "Calle Falsa", "ana@correo.com", "penicilina", "1990-05-10"):
        assert secreto not in text


async def test_sin_seguimiento_y_alerta_de_inyeccion(ro):
    server, _, _ = ro
    data = await call(server, "cliniko_pacientes_sin_seguimiento", {"dias_atras": 30})
    # Ana tiene cita futura; Juan no asistió; solo queda el paciente 2.
    assert [p["paciente_id"] for p in data["pacientes"]] == [2]
    assert "alerta_seguridad" in data["pacientes"][0]["paciente"]


# ---------------------------------------------------------------- escritura

async def test_escritura_requiere_scope(ro):
    server, _, _ = ro
    with pytest.raises(ToolError, match="Permiso denegado"):
        await call(server, "cliniko_preparar_cita",
                   {"paciente_id": 1, "tipo_cita": "Consulta inicial", "profesional": "Laura", "inicio": "2026-12-02T09:00"})


async def test_agendar_en_dos_pasos(rw):
    server, fake, settings = rw
    draft = await call(server, "cliniko_preparar_cita",
                       {"paciente_id": 1, "tipo_cita": "Consulta inicial", "profesional": "Laura", "inicio": "2026-12-02T09:00"})
    assert draft["borrador"]["sede"] == "Sede Centro"
    assert not any(r.method == "POST" for r in fake.requests)  # todavía no se creó nada
    ok = await call(server, "cliniko_confirmar_cita", {"confirm_token": draft["confirm_token"]})
    assert ok == {"agendada": True, "cita_id": 99}
    post = next(r for r in fake.requests if r.method == "POST")
    assert json.loads(post.content) == {
        "appointment_type_id": 1, "business_id": 1, "patient_id": 1, "practitioner_id": 1,
        "starts_at": "2026-12-02T14:00:00Z",
    }
    with pytest.raises(ToolError, match="ya fue usado"):
        await call(server, "cliniko_confirmar_cita", {"confirm_token": draft["confirm_token"]})


async def test_no_agenda_horarios_inventados(rw):
    server, _, _ = rw
    with pytest.raises(ToolError, match="Horarios libres ese día: 09:00, 10:00"):
        await call(server, "cliniko_preparar_cita",
                   {"paciente_id": 1, "tipo_cita": "Consulta inicial", "profesional": "Laura", "inicio": "2026-12-02T11:30"})


async def test_cancelar_en_dos_pasos(rw):
    server, fake, _ = rw
    draft = await call(server, "cliniko_preparar_cancelacion", {"cita_id": 6, "motivo": "paciente viaja"})
    assert draft["cita"]["hora"] == "14:00"
    await call(server, "cliniko_confirmar_cancelacion", {"confirm_token": draft["confirm_token"]})
    patch = next(r for r in fake.requests if r.method == "PATCH")
    assert patch.url.path == "/v1/individual_appointments/6/cancel"
    assert json.loads(patch.content) == {"cancellation_note": "paciente viaja"}


@pytest.mark.parametrize("cita,error", [(4, "ya está cancelada"), (1, "ya ocurrió")])
async def test_no_cancela_citas_invalidas(rw, cita, error):
    server, _, _ = rw
    with pytest.raises(ToolError, match=error):
        await call(server, "cliniko_preparar_cancelacion", {"cita_id": cita})


# ---------------------------------------------------------------- seguridad

async def test_paginacion_sigue_links_del_mismo_host(tmp_path):
    server, fake, _ = build(tmp_path, page_size=1)
    data = await call(server, "cliniko_catalogo_clinica")
    assert len(data["tipos_de_cita"]) == 2
    assert sum(1 for r in fake.requests if r.url.path == "/v1/appointment_types") == 2


async def test_paginacion_bloquea_links_a_otro_dominio(tmp_path):
    server, fake, _ = build(tmp_path, page_size=1)
    fake.evil_next = True
    with pytest.raises(ToolError, match="otro dominio"):
        await call(server, "cliniko_catalogo_clinica")
    assert all(r.url.host == "api.au1.cliniko.com" for r in fake.requests)


async def test_auditoria_no_guarda_datos_personales(rw):
    server, _, settings = rw
    await call(server, "cliniko_buscar_paciente", {"nombre": "Pérez"})
    await call(server, "cliniko_preparar_cancelacion", {"cita_id": 6, "motivo": "paciente viaja"})
    log = open(settings.audit_log, encoding="utf-8").read()
    assert "Pérez" not in log and "viaja" not in log
    assert '"cita_id": 6' in log

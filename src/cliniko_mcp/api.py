"""Acceso a la API de Cliniko: paginación segura, catálogo en caché y utilidades.

La API devuelve las referencias como links ({"links": {"self": ".../practitioners/7"}}),
no como IDs, así que aquí se convierten a enteros.
"""

from __future__ import annotations

import re
import time
from dataclasses import dataclass
from datetime import date, datetime, time as dtime, timedelta, timezone
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import httpx
from mcp.server.mcpserver.exceptions import ToolError

from mcp_secure.http_client import SafeApiClient

from .config import ClinikoSettings

MAX_PAGES = 5  # tope de páginas por consulta: protege el rate limit (200/min) y el contexto del LLM
_ID_AT_END = re.compile(r"/(\d+)/?$")


def make_client(settings: ClinikoSettings, transport: httpx.AsyncBaseTransport | None = None) -> SafeApiClient:
    return SafeApiClient(
        settings.base_url,
        headers={"Accept": "application/json", "User-Agent": settings.user_agent},
        # Basic auth: la API key es el usuario y la contraseña va vacía.
        auth=(settings.api_key, ""),
        transport=transport,
        validate_host=transport is None,
    )


def ref_id(ref: Any) -> int | None:
    """Extrae el ID de una referencia {'links': {'self': '.../recurso/123'}}."""
    try:
        m = _ID_AT_END.search(ref["links"]["self"])
    except (TypeError, KeyError):
        return None
    return int(m.group(1)) if m else None


def utc_iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_dt(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def zone(name: str | None, fallback: str) -> ZoneInfo:
    for candidate in (name, fallback, "UTC"):
        if candidate:
            try:
                return ZoneInfo(candidate)
            except ZoneInfoNotFoundError:
                continue
    return ZoneInfo("UTC")


def day_bounds_utc(day: date, tz: ZoneInfo) -> tuple[str, str]:
    start = datetime.combine(day, dtime.min, tzinfo=tz)
    return utc_iso(start), utc_iso(start + timedelta(days=1))


async def list_all(
    api: SafeApiClient, path: str, key: str, params: list[tuple[str, str]] | None = None
) -> tuple[list[dict], bool]:
    """Recorre la paginación siguiendo 'links.next' (solo mismo host).

    Devuelve (elementos, truncado). 'truncado' indica que había más páginas.
    """
    params = list(params or []) + [("per_page", "100")]
    data = await api.get(path, params=params)
    items = list(data.get(key, []))
    pages = 1
    while (nxt := (data.get("links") or {}).get("next")) and pages < MAX_PAGES:
        data = await api.get_absolute(nxt)
        items.extend(data.get(key, []))
        pages += 1
    truncated = bool((data.get("links") or {}).get("next"))
    return items, truncated


def practitioner_label(p: dict) -> str:
    if p.get("display_name"):
        return p["display_name"]
    parts = [p.get("title"), p.get("first_name"), p.get("last_name")]
    return " ".join(x for x in parts if x) or f"Profesional {p.get('id')}"


def business_label(b: dict) -> str:
    return b.get("business_name") or b.get("display_name") or f"Sede {b.get('id')}"


@dataclass
class Catalog:
    businesses: dict[int, dict]
    practitioners: dict[int, dict]
    appointment_types: dict[int, dict]
    loaded_at: float


class CatalogCache:
    """Sedes, profesionales y tipos de cita cambian poco: se cachean 10 minutos."""

    def __init__(self, api: SafeApiClient, ttl: float = 600, clock=time.monotonic):
        self.api = api
        self.ttl = ttl
        self._clock = clock
        self._catalog: Catalog | None = None

    async def get(self) -> Catalog:
        if self._catalog and self._clock() - self._catalog.loaded_at < self.ttl:
            return self._catalog
        businesses, _ = await list_all(self.api, "/businesses", "businesses")
        practitioners, _ = await list_all(self.api, "/practitioners", "practitioners")
        types, _ = await list_all(self.api, "/appointment_types", "appointment_types")
        self._catalog = Catalog(
            businesses={b["id"]: b for b in businesses},
            practitioners={p["id"]: p for p in practitioners if p.get("active", True) is not False},
            appointment_types={t["id"]: t for t in types},
            loaded_at=self._clock(),
        )
        return self._catalog


def resolve(kind: str, query: str, items: dict[int, dict], label) -> dict:
    """Busca un elemento del catálogo por nombre (sin distinguir mayúsculas).

    Si no hay coincidencia o es ambigua, el error lista las opciones válidas
    para que el LLM se corrija solo en el siguiente intento.
    """
    q = query.strip().casefold()
    exact = [it for it in items.values() if label(it).casefold() == q]
    if len(exact) == 1:
        return exact[0]
    partial = [it for it in items.values() if q in label(it).casefold()]
    if len(partial) == 1:
        return partial[0]
    options = ", ".join(sorted(label(it) for it in items.values()))[:400]
    if not partial:
        raise ToolError(f"No encontré {kind} '{query}'. Opciones válidas: {options}.")
    names = ", ".join(sorted(label(it) for it in partial))
    raise ToolError(f"'{query}' coincide con varios {kind}s: {names}. Usa el nombre completo.")

"""Configuración específica de Cliniko."""

from __future__ import annotations

import os
import re
from dataclasses import dataclass

_SHARD = re.compile(r"^[a-z]{2}\d$")
# Cliniko exige "NOMBRE_APP (EMAIL_CONTACTO)"; sin eso puede bloquear las peticiones.
_USER_AGENT = re.compile(r"^[^()]{2,80} \([^@\s()]+@[^@\s()]+\.[^@\s()]+\)$")


def shard_from_key(api_key: str) -> str:
    """El shard es el sufijo tras el último guion (ej. '...-au2'). Sin sufijo: au1.

    Se valida con una regex estricta: el shard termina dentro de la URL base,
    así que un valor manipulado no puede redirigir las peticiones a otro host.
    """
    suffix = api_key.rsplit("-", 1)[-1] if "-" in api_key else ""
    return suffix if _SHARD.match(suffix) else "au1"


@dataclass(frozen=True)
class ClinikoSettings:
    api_key: str
    user_agent: str
    fallback_timezone: str = "UTC"

    def __post_init__(self) -> None:
        if not self.api_key:
            raise ValueError("Falta CLINIKO_API_KEY.")
        if not _USER_AGENT.match(self.user_agent):
            raise ValueError("CLINIKO_USER_AGENT debe tener el formato 'NombreApp (email@dominio.com)'.")

    @property
    def base_url(self) -> str:
        return f"https://api.{shard_from_key(self.api_key)}.cliniko.com/v1"

    @classmethod
    def from_env(cls) -> "ClinikoSettings":
        return cls(
            api_key=os.getenv("CLINIKO_API_KEY", ""),
            user_agent=os.getenv("CLINIKO_USER_AGENT", ""),
            fallback_timezone=os.getenv("CLINIKO_TIMEZONE", "UTC"),
        )

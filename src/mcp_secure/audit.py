"""Registro de auditoría: qué tool se usó, quién la pidió y qué resultado dio.

Cada línea del archivo JSONL incluye el hash de la línea anterior (una "cadena
de hashes"). Si alguien edita o borra una línea del medio, verify_chain() lo
detecta. No guardamos respuestas completas ni secretos: solo metadatos.
"""

from __future__ import annotations

import hashlib
import json
import threading
import time
from pathlib import Path
from typing import Any

_SECRET_HINTS = ("token", "key", "password", "secret", "clave", "contrasena", "pin")
# Datos personales: no van al log (minimización). Se registran IDs, no nombres.
_PII_HINTS = ("nombre", "name", "email", "correo", "telefono", "phone", "nota", "motivo", "direccion", "address")
_MAX_VALUE_LEN = 64
GENESIS = "0" * 64


def summarize_params(params: dict[str, Any]) -> dict[str, Any]:
    """Resume los parámetros: oculta secretos y datos personales, recorta textos largos."""
    out: dict[str, Any] = {}
    for k, v in params.items():
        if any(h in k.lower() for h in _SECRET_HINTS):
            out[k] = "***"
        elif any(h in k.lower() for h in _PII_HINTS) and v is not None:
            out[k] = "[dato personal]"
        elif isinstance(v, str) and len(v) > _MAX_VALUE_LEN:
            out[k] = v[:_MAX_VALUE_LEN] + "…"
        elif isinstance(v, (str, int, float, bool)) or v is None:
            out[k] = v
        else:
            out[k] = f"<{type(v).__name__}>"
    return out


class AuditLog:
    def __init__(self, path: str | Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._last_hash = self._read_last_hash()

    def _read_last_hash(self) -> str:
        if not self.path.exists():
            return GENESIS
        last = GENESIS
        with self.path.open("r", encoding="utf-8") as f:
            for line in f:
                if line.strip():
                    last = json.loads(line)["hash"]
        return last

    def record(
        self,
        *,
        principal: str,
        tool: str,
        params: dict[str, Any],
        outcome: str,
        detail: str = "",
        duration_ms: int | None = None,
    ) -> dict[str, Any]:
        with self._lock:
            entry = {
                "ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                "principal": principal,
                "tool": tool,
                "params": summarize_params(params),
                "outcome": outcome,  # ok | denied | rate_limited | error
                "detail": detail[:200],
                "duration_ms": duration_ms,
                "prev": self._last_hash,
            }
            entry["hash"] = _entry_hash(entry)
            with self.path.open("a", encoding="utf-8") as f:
                f.write(json.dumps(entry, ensure_ascii=False) + "\n")
            self._last_hash = entry["hash"]
            return entry


def _entry_hash(entry: dict[str, Any]) -> str:
    body = {k: v for k, v in entry.items() if k != "hash"}
    return hashlib.sha256(json.dumps(body, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def verify_chain(path: str | Path) -> tuple[bool, int]:
    """Devuelve (íntegro, número_de_línea_con_problema o total_de_líneas)."""
    prev = GENESIS
    n = 0
    with Path(path).open("r", encoding="utf-8") as f:
        for n, line in enumerate((l for l in f if l.strip()), start=1):
            entry = json.loads(line)
            if entry["prev"] != prev or entry["hash"] != _entry_hash(entry):
                return False, n
            prev = entry["hash"]
    return True, n

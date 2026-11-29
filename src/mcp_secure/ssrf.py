"""Prevención de SSRF (Server-Side Request Forgery).

Si una tool hace peticiones a URLs que pueden venir del LLM (o de datos
inyectados), un atacante podría hacer que el servidor llame a servicios
internos: 127.0.0.1, la red de la empresa o el endpoint de metadata de la
nube (169.254.169.254), que entrega credenciales.

Reglas: solo https, solo hosts de una allowlist, sin usuario:clave en la URL,
y TODAS las IPs a las que resuelve el host deben ser públicas.
"""

from __future__ import annotations

import ipaddress
import socket
from urllib.parse import urlsplit


class SSRFError(Exception):
    pass


def _is_public(ip: ipaddress._BaseAddress) -> bool:
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped:
        ip = ip.ipv4_mapped
    return ip.is_global and not (ip.is_multicast or ip.is_reserved or ip.is_loopback or ip.is_link_local)


def validate_outbound_url(url: str, allowed_hosts: set[str], resolver=socket.getaddrinfo) -> str:
    parts = urlsplit(url)
    if parts.scheme != "https":
        raise SSRFError("Solo se permiten URLs https.")
    if parts.username or parts.password:
        raise SSRFError("La URL no puede incluir usuario o contraseña.")
    host = (parts.hostname or "").lower().rstrip(".")
    if host not in allowed_hosts:
        raise SSRFError(f"Host '{host}' no está en la lista permitida.")
    if parts.port not in (None, 443):
        raise SSRFError("Solo se permite el puerto 443.")
    try:
        infos = resolver(host, 443, proto=socket.IPPROTO_TCP)
    except socket.gaierror as e:
        raise SSRFError(f"No se pudo resolver '{host}'.") from e
    ips = {ipaddress.ip_address(info[4][0]) for info in infos}
    if not ips or not all(_is_public(ip) for ip in ips):
        raise SSRFError(f"'{host}' resuelve a una dirección privada o reservada.")
    return url

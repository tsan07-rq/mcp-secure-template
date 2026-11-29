"""Genera una API key nueva y la línea para MCP_API_KEYS.

Uso:  python -m mcp_secure.keys <cliente> <scope1,scope2>

La key en claro se muestra UNA sola vez: entrégasela al cliente por un canal
seguro. En la configuración del servidor solo se guarda su hash.
"""

import secrets
import sys

from .auth import hash_key


def main() -> None:
    if len(sys.argv) != 3:
        print(__doc__)
        sys.exit(1)
    client, scopes = sys.argv[1], sys.argv[2]
    if ":" in client or ";" in client:
        sys.exit("El nombre del cliente no puede contener ':' ni ';'.")
    raw = "mcpk_" + secrets.token_urlsafe(32)
    print(f"API key (entrégala al cliente, no se vuelve a mostrar):\n  {raw}\n")
    print(f"Agrega esto a MCP_API_KEYS:\n  {hash_key(raw)}:{client}:{scopes}")


if __name__ == "__main__":
    main()

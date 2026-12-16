from __future__ import annotations

import sys
from collections.abc import Sequence

from .cli import run_cli
from .config import get_settings
from .domain.errors import SdlcError
from .mcp.errors import error_json
from .mcp.server import create_server
from .mcp.server import main as run_server


def main(argv: Sequence[str] | None = None) -> int:
    arguments = list(sys.argv[1:] if argv is None else argv)
    if arguments:
        return run_cli(arguments, sys.stdin.buffer, sys.stdout, sys.stderr)

    settings = get_settings()
    try:
        # build_container comprueba catalogo y marca de ambito antes de migrar (D-39).
        server = create_server(settings, initialize_schema=False, migrate=settings.auto_migrate)
    except SdlcError as error:
        # Rechazo estable (D-10) en stderr, sin traza; stdout queda para JSON-RPC.
        sys.stderr.write(f"sdlc-manager: {error_json(error.code, error.message)}\n")
        return 1
    run_server(server)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

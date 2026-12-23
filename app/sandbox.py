"""
Aislamiento para todo lo que toca contenido de repos ajenos: el código de un PR
es entrada no confiable y el proceso del bot tiene secretos en su entorno.
"""
from __future__ import annotations

import os
import tempfile
from pathlib import Path

# Lista blanca: lo único que heredan eslint, ruff y git. Ninguna credencial.
_ENV_ALLOWLIST = ("PATH", "LANG", "LC_ALL", "TMPDIR")


def safe_env(extra: dict[str, str] | None = None) -> dict[str, str]:
    env = {k: os.environ[k] for k in _ENV_ALLOWLIST if k in os.environ}
    env["HOME"] = tempfile.gettempdir()
    env.update(extra or {})
    return env


def resolve_in_repo(repo_path: str, filename: str) -> str | None:
    """
    Ruta absoluta de `filename` dentro del repo clonado, o None si no es un
    archivo regular propio del repo (symlink en cualquier tramo, `..`, ruta
    absoluta). Sin esto, un PR puede apuntar a /proc/self/environ.
    """
    root = Path(repo_path).resolve()
    candidate = root / filename
    try:
        resolved = candidate.resolve(strict=True)
    except (OSError, RuntimeError):
        return None
    # Si resolver cambia la ruta, había un symlink o un `..` en el camino.
    if resolved != candidate or root not in resolved.parents or not resolved.is_file():
        return None
    return str(resolved)

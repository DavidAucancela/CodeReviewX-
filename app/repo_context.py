from __future__ import annotations

import base64
import logging
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

from app.sandbox import resolve_in_repo, safe_env
from config.settings import CLONE_TIMEOUT_SECONDS

logger = logging.getLogger(__name__)


def clone_pr_repo(repo: str, head_sha: str, token: str) -> str | None:
    """
    Clona el repo exactamente en el SHA del PR (no en la rama — la rama pudo
    haber avanzado desde que se disparó el webhook). Usa fetch --depth 1 al
    SHA en vez de `git clone --branch` por eso mismo.

    Devuelve la ruta al working tree clonado, o None si falla por cualquier
    motivo (git no instalado, timeout, permisos, red) — nunca debe tumbar
    el pipeline; el caller cae al fallback de Contents API.
    """
    if not re.fullmatch(r"[\w.-]+/[\w.-]+", repo) or not re.fullmatch(r"[0-9a-f]{40}", head_sha):
        logger.warning("Repo o SHA con formato inesperado — no se clona")
        return None

    repo_dir = tempfile.mkdtemp(prefix="pr-")
    url = f"https://github.com/{repo}.git"
    basic = base64.b64encode(f"x-access-token:{token}".encode()).decode()

    # El token viaja solo por el entorno del fetch: ni en .git/config ni en
    # los argumentos del proceso.
    base_env = safe_env({
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_CONFIG_GLOBAL": "/dev/null",
        "GIT_TERMINAL_PROMPT": "0",
    })
    auth_env = {
        **base_env,
        "GIT_CONFIG_COUNT": "1",
        "GIT_CONFIG_KEY_0": "http.https://github.com/.extraheader",
        "GIT_CONFIG_VALUE_0": f"Authorization: Basic {basic}",
    }

    git = ["git", "-C", repo_dir, "-c", "core.hooksPath=/dev/null", "-c", "core.symlinks=false"]
    steps = [
        (["git", "init", "-q", "--template=", repo_dir], base_env),
        (git + ["fetch", "--depth", "1", "--no-recurse-submodules", url, head_sha], auth_env),
        (git + ["checkout", "-q", "FETCH_HEAD"], base_env),
    ]

    try:
        for step, env in steps:
            subprocess.run(
                step,
                env=env,
                capture_output=True,
                text=True,
                timeout=CLONE_TIMEOUT_SECONDS,
                check=True,
            )
        logger.info(f"Repo clonado: {repo}@{head_sha[:8]} → {repo_dir}")
        return repo_dir
    except subprocess.TimeoutExpired:
        logger.warning(f"Timeout clonando {repo}@{head_sha[:8]} (>{CLONE_TIMEOUT_SECONDS}s)")
    except subprocess.CalledProcessError as e:
        logger.warning(f"Error clonando {repo}@{head_sha[:8]}: {e.stderr.strip()}")
    except FileNotFoundError:
        logger.warning("git no encontrado — saltando clonado de repo")
    except Exception as e:
        logger.warning(f"Error inesperado clonando {repo}@{head_sha[:8]}: {e}")

    cleanup_repo(repo_dir)
    return None


def cleanup_repo(repo_path: str | None) -> None:
    if repo_path:
        shutil.rmtree(repo_path, ignore_errors=True)


def read_file(repo_path: str, filename: str) -> str | None:
    """Lee un archivo del working tree clonado. None si no existe, no es legible
    o no es un archivo regular propio del repo (ver resolve_in_repo)."""
    try:
        path = resolve_in_repo(repo_path, filename)
        if not path:
            return None
        return Path(path).read_text(encoding="utf-8", errors="replace")
    except Exception as e:
        logger.warning(f"Error leyendo {filename} del clon: {e}")
        return None

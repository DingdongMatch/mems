#!/usr/bin/env python3
"""Reset only Mems development state after an explicit confirmation."""

from __future__ import annotations

import argparse
import os
import shutil
import sys
from pathlib import Path
from typing import Callable
from urllib.parse import quote, urlsplit

import httpx
import redis
from pydantic import SecretStr
from sqlalchemy import text
from sqlalchemy.engine import make_url

sys.path.insert(0, str(Path(__file__).parent.parent / "src"))

from mems.config import settings
from mems.infrastructure.persistence.database import engine
from mems.infrastructure.persistence.schema import rebuild_database

ROOT = Path(__file__).resolve().parent.parent


def _secret_text(value: SecretStr | str) -> str:
    return value.get_secret_value() if isinstance(value, SecretStr) else value


def _redis_client():
    return redis.Redis(
        host=settings.REDIS_HOST,
        port=settings.REDIS_PORT,
        db=settings.REDIS_DB,
        password=_secret_text(settings.REDIS_PASSWORD) or None,
        decode_responses=True,
        socket_connect_timeout=5,
        socket_timeout=30,
    )


def reset_database() -> None:
    """Drop all Mems-prefixed tables and create the current schema atomically."""
    rebuild_database(engine)


def storage_path() -> Path:
    path = Path(settings.storage_l3_path)
    resolved = path.resolve()
    if path.is_symlink() or ROOT.is_relative_to(resolved) or resolved == Path.home().resolve():
        raise ValueError("L3 archive path must be a dedicated directory, not a project/home/root directory or symlink")
    if path.exists() and not path.is_dir():
        raise ValueError("L3 archive path is not a directory")
    return path


def reset_storage() -> None:
    path = storage_path()
    path.mkdir(parents=True, exist_ok=True)
    for child in path.iterdir():
        if child.is_symlink() or not child.is_dir():
            child.unlink()
        else:
            shutil.rmtree(child)


def reset_redis() -> None:
    client = _redis_client()
    try:
        batch = []
        for key in client.scan_iter(match="mems:*", count=500):
            batch.append(key)
            if len(batch) == 500:
                client.unlink(*batch)
                batch.clear()
        if batch:
            client.unlink(*batch)
        if settings.L0_PIPELINE_STREAM:
            client.unlink(settings.L0_PIPELINE_STREAM)
    finally:
        client.close()


def qdrant_base_url() -> str:
    if settings.QDRANT_URL:
        return settings.QDRANT_URL.rstrip("/")
    scheme = "https" if settings.QDRANT_HTTPS else "http"
    return f"{scheme}://{settings.QDRANT_HOST}:{settings.QDRANT_PORT}"


def _qdrant_client():
    api_key = _secret_text(settings.QDRANT_API_KEY)
    return httpx.Client(
        timeout=settings.QDRANT_TIMEOUT,
        headers={"api-key": api_key} if api_key else {},
    )


def _collections(client: httpx.Client) -> list[str]:
    response = client.get(f"{qdrant_base_url()}/collections")
    response.raise_for_status()
    return [collection["name"] for collection in response.json()["result"]["collections"]]


def reset_qdrant() -> None:
    with _qdrant_client() as client:
        for name in _collections(client):
            if name.startswith("agent_"):
                response = client.delete(f"{qdrant_base_url()}/collections/{quote(name, safe='')}")
                if response.status_code != 404:
                    response.raise_for_status()


def _walk_error(error: OSError) -> None:
    raise error


def preflight() -> None:
    """Read-only checks of every target before starting any destructive step."""
    with engine.connect() as connection:
        connection.execute(text("SELECT 1"))
    client = _redis_client()
    try:
        client.ping()
    finally:
        client.close()
    with _qdrant_client() as client:
        _collections(client)
    path = storage_path()
    parent = path
    while not parent.exists():
        parent = parent.parent
    if not os.access(parent, os.R_OK | os.W_OK | os.X_OK):
        raise ValueError("L3 archive directory is not accessible and writable")
    if path.exists():
        # Traverse without following symlinks; symlinks themselves are removed.
        for directory, _dirs, _files in os.walk(path, onerror=_walk_error):
            if not os.access(directory, os.R_OK | os.W_OK | os.X_OK):
                raise ValueError("L3 archive subdirectory is not accessible and writable")


def reset_targets() -> dict[str, str]:
    url = make_url(settings.DATABASE_URL)
    qdrant = urlsplit(qdrant_base_url())
    qdrant_target = f"{qdrant.scheme}://{qdrant.hostname}"
    if qdrant.port:
        qdrant_target += f":{qdrant.port}"
    return {
        "PostgreSQL (Mems tables only)": f"{url.host}:{url.port or 5432}/{url.database}",
        "Redis (mems:* and configured event stream)": f"{settings.REDIS_HOST}:{settings.REDIS_PORT}/{settings.REDIS_DB}",
        "Qdrant (agent_* only)": qdrant_target,
        "L3 (directory contents)": str(storage_path()),
    }


def validate_environment() -> None:
    app_env = settings.APP_ENV.lower()
    if app_env not in {"development", "test"}:
        raise ValueError("APP_ENV must be development or test")
    database = make_url(settings.DATABASE_URL).database or ""
    if app_env == "test" and not database.endswith("_test"):
        raise ValueError("APP_ENV=test requires a database name ending with _test")
    if database.endswith("_test") and app_env != "test":
        raise ValueError("Resetting a _test database requires APP_ENV=test")
    storage_path()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--yes", action="store_true", help="confirm destructive reset; stop API/worker first")
    args = parser.parse_args(argv)
    try:
        validate_environment()
    except ValueError as exc:
        print(f"Refusing reset: {exc}", file=sys.stderr)
        return 2

    print("Reset targets (API and workers must be stopped):")
    for name, target in reset_targets().items():
        print(f"  {name}: {target}")
    if not args.yes:
        print("Dry run only. Re-run with --yes to execute.")
        return 0

    steps: list[tuple[str, Callable[[], None]]] = [
        ("preflight", preflight),
        ("Redis", reset_redis),
        ("Qdrant", reset_qdrant),
        ("L3", reset_storage),
        ("PostgreSQL", reset_database),
    ]
    for name, step in steps:
        try:
            step()
        except Exception as exc:
            # Raw exceptions may contain credentials or private paths/SQL values.
            print(f"Reset stopped at {name} ({type(exc).__name__}); remaining steps were not run. "
                  "After fixing the cause, rerun --yes; completed cleanup steps are repeatable.", file=sys.stderr)
            return 1
        print(f"Completed {name}.")
    print("Mems development state reset complete; empty PostgreSQL schema initialized.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

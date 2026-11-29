"""Download the newest data files from a public GitHub Release (free hosting without a disk).

A GitHub Actions workflow (.github/workflows/publish-data.yml) rebuilds the data every day and uploads
it to the release `data-latest`, with a manifest.json listing each file, its size and a sha256. When
CRIMERADAR_DATA_RELEASE_URL points at that release's download folder, the server:

  - downloads every file it is missing or that changed, before it starts answering requests, and
  - checks again every CRIMERADAR_DATA_CHECK_MINUTES (default 60) while it is awake.

Files are written to a temporary name, checked against the manifest's sha256, then moved into place,
so a request never reads a half-written file. The risk model, geodata and the exposure grid notice
the new files and reload themselves. Off when the setting is empty or in offline mode (tests).
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import os
from pathlib import Path

import httpx

from . import config

log = logging.getLogger(__name__)
MANIFEST = "manifest.json"
_last: dict = {}


def release_url() -> str | None:
    if config.offline():
        return None
    return os.environ.get("CRIMERADAR_DATA_RELEASE_URL", "").strip().rstrip("/") or None


def _local_path(rel: str) -> Path:
    path = (config.data_dir() / rel).resolve()
    if config.data_dir().resolve() not in path.parents:
        raise ValueError(f"unexpected path in manifest: {rel}")
    return path


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def sync(client: httpx.Client | None = None) -> dict:
    """Bring local files in line with the release manifest. Never raises; returns what happened."""
    base = release_url()
    if not base:
        return {"enabled": False}
    own = client is None
    client = client or httpx.Client(timeout=httpx.Timeout(60.0, connect=10.0), follow_redirects=True,
                                    headers={"User-Agent": config.USER_AGENT})
    result = {"enabled": True, "downloaded": [], "error": None}
    try:
        r = client.get(f"{base}/{MANIFEST}")
        r.raise_for_status()
        manifest = r.json()
        for entry in manifest.get("files", []):
            rel, name, digest = entry["path"], entry["name"], entry["sha256"]
            local = _local_path(rel)
            if local.exists() and local.stat().st_size == entry.get("size") and _sha256(local) == digest:
                continue
            local.parent.mkdir(parents=True, exist_ok=True)
            tmp = local.with_name(local.name + ".part")
            with client.stream("GET", f"{base}/{name}") as resp:
                resp.raise_for_status()
                with tmp.open("wb") as f:
                    for chunk in resp.iter_bytes(1 << 20):
                        f.write(chunk)
            if _sha256(tmp) != digest:
                tmp.unlink(missing_ok=True)
                raise ValueError(f"{name}: checksum mismatch")
            tmp.replace(local)
            result["downloaded"].append(rel)
        result["dataAsOf"] = manifest.get("dataAsOf")
        result["builtAt"] = manifest.get("builtAt")
    except Exception as exc:  # noqa: BLE001 - keep serving what we have
        result["error"] = f"{type(exc).__name__}: {exc}"[:300]
        log.warning("data download failed; keeping the current files: %s", result["error"])
    finally:
        if own:
            client.close()
    if result["downloaded"]:
        log.info("downloaded newer data: %s", ", ".join(result["downloaded"]))
    _last.clear()
    _last.update(result)
    return result


def last() -> dict:
    return dict(_last)


async def _loop() -> None:
    minutes = float(os.environ.get("CRIMERADAR_DATA_CHECK_MINUTES", "60"))
    while True:
        await asyncio.sleep(max(minutes, 1) * 60)
        await asyncio.to_thread(sync)


def start() -> asyncio.Task | None:
    """Blocking first sync (so the first request has data), then an hourly check."""
    if not release_url():
        return None
    sync()
    return asyncio.get_event_loop().create_task(_loop(), name="data-download")


async def stop(task: asyncio.Task | None) -> None:
    if task:
        task.cancel()
        try:
            await task
        except (asyncio.CancelledError, Exception):  # noqa: BLE001
            pass


def write_manifest(folder: Path, files: dict[str, Path], data_as_of: str | None, built_at: str) -> Path:
    """Used by the publish workflow: files maps a data-relative path to the local file."""
    entries = [{"path": rel, "name": Path(rel).name, "size": p.stat().st_size, "sha256": _sha256(p)}
               for rel, p in files.items()]
    out = folder / MANIFEST
    out.write_text(json.dumps({"dataAsOf": data_as_of, "builtAt": built_at, "files": entries}, indent=1))
    return out

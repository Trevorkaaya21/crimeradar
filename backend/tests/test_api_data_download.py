"""Downloading the published data from a GitHub Release (offline: httpx.MockTransport)."""

from __future__ import annotations

import json

import httpx

from app import data_download


def _release(tmp_path, files: dict[str, bytes]):
    """Write files + manifest into a fake release folder; return a client that serves it."""
    folder = tmp_path / "release"
    folder.mkdir()
    paths = {}
    for rel, body in files.items():
        p = folder / rel.rsplit("/", 1)[-1]
        p.write_bytes(body)
        paths[rel] = p
    data_download.write_manifest(folder, paths, "2026-11-27T23:00:00", "2026-11-28T18:10:00+00:00")
    hits = []

    def handler(request):
        name = request.url.path.rsplit("/", 1)[-1]
        hits.append(name)
        f = folder / name
        return httpx.Response(200, content=f.read_bytes()) if f.exists() else httpx.Response(404)

    return folder, httpx.Client(transport=httpx.MockTransport(handler)), hits


def _enable(monkeypatch, tmp_path):
    monkeypatch.delenv("CRIMERADAR_OFFLINE")
    monkeypatch.setenv("CRIMERADAR_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("CRIMERADAR_DATA_RELEASE_URL", "https://example.test/releases/download/data-latest")


def test_off_without_the_setting(monkeypatch):
    monkeypatch.delenv("CRIMERADAR_DATA_RELEASE_URL", raising=False)
    assert data_download.sync() == {"enabled": False}


def test_downloads_missing_files_then_only_changed_ones(tmp_path, monkeypatch):
    _enable(monkeypatch, tmp_path)
    folder, client, hits = _release(tmp_path, {"exports/app/incidents.parquet": b"v1", "backend/sources.json": b"{}"})
    out = data_download.sync(client)
    assert out["error"] is None and sorted(out["downloaded"]) == ["backend/sources.json", "exports/app/incidents.parquet"]
    assert (tmp_path / "data" / "exports" / "app" / "incidents.parquet").read_bytes() == b"v1"
    assert out["dataAsOf"] == "2026-11-27T23:00:00"
    hits.clear()
    assert data_download.sync(client)["downloaded"] == [] and hits == ["manifest.json"]   # nothing changed
    (folder / "incidents.parquet").write_bytes(b"v2")
    data_download.write_manifest(folder, {"exports/app/incidents.parquet": folder / "incidents.parquet",
                                          "backend/sources.json": folder / "sources.json"}, "2026-11-28T23:00:00", "x")
    assert data_download.sync(client)["downloaded"] == ["exports/app/incidents.parquet"]


def test_a_corrupt_download_is_rejected_and_old_file_kept(tmp_path, monkeypatch):
    _enable(monkeypatch, tmp_path)
    folder, client, _ = _release(tmp_path, {"exports/app/incidents.parquet": b"good"})
    data_download.sync(client)
    (folder / "incidents.parquet").write_bytes(b"tampered")      # manifest still has the old checksum...
    manifest = json.loads((folder / "manifest.json").read_text())
    manifest["files"][0]["size"] = 99                            # ...and claims a change
    (folder / "manifest.json").write_text(json.dumps(manifest))
    out = data_download.sync(client)
    assert "checksum mismatch" in out["error"]
    assert (tmp_path / "data" / "exports" / "app" / "incidents.parquet").read_bytes() == b"good"


def test_manifest_paths_cannot_escape_the_data_folder(tmp_path, monkeypatch):
    _enable(monkeypatch, tmp_path)
    folder, client, _ = _release(tmp_path, {"exports/app/incidents.parquet": b"x"})
    manifest = json.loads((folder / "manifest.json").read_text())
    manifest["files"][0]["path"] = "../../etc/evil"
    (folder / "manifest.json").write_text(json.dumps(manifest))
    out = data_download.sync(client)
    assert "unexpected path" in out["error"] and not (tmp_path / "etc").exists()


def test_network_failure_keeps_serving(tmp_path, monkeypatch):
    _enable(monkeypatch, tmp_path)
    client = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(503)))
    out = data_download.sync(client)
    assert out["error"] and out["downloaded"] == []

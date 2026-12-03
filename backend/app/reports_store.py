"""Crime reports from CrimeRadar users: what happened, where, an optional photo and a short story.

Reports are shared with every user (GET /api/reports, /api/live) and expire after a day. They are
unverified and the app always says so. Anyone can mark a report "not accurate"; three marks hide it.
The person who made a report can remove it with the token they got back when they posted it.

Storage is a JSON file plus one JPEG per photo in the backend data folder (CRIMERADAR_BACKEND_DATA).
On a free host with no persistent disk, reports last until the server restarts.

Privacy:
- Photos are decoded and saved again as JPEG, which drops EXIF metadata (GPS position, camera, time).
- Locations are rounded to 4 decimals (about 10 m).
- The poster's IP address is never stored: rate limits and "not accurate" marks use a salted hash that
  changes every time the server starts.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import io
import json
import logging
import os
import secrets
import threading
import time
from collections import deque
from datetime import datetime, timedelta, timezone
from pathlib import Path

from . import config

log = logging.getLogger(__name__)

REPORT_TYPES: dict[str, str] = {
    "assault": "Assault or fight",
    "robbery": "Robbery or mugging",
    "shooting": "Shots fired or a weapon",
    "theft": "Theft or pickpocketing",
    "car": "Car break-in or car theft",
    "harassment": "Harassment or threats",
    "vandalism": "Vandalism",
    "suspicious": "Suspicious activity",
    "other": "Other crime",
}
KEEP = timedelta(hours=24)
MAX_ACTIVE = 300
HIDE_AFTER_FLAGS = 3
PHOTO_MAX_BYTES = 3_000_000      # decoded upload
PHOTO_MAX_SIDE = 1280
RATE_WINDOW_S, RATE_MAX = 600, 5   # at most 5 reports per device in 10 minutes
FILE_NAME, PHOTO_DIR = "reports.json", "report_photos"
_SALT = secrets.token_bytes(16)


class ReportError(ValueError):
    """A report that cannot be accepted (bad photo, too many reports, unknown type)."""

    def __init__(self, message: str, status: int = 422):
        super().__init__(message)
        self.status = status


def client_key(ip: str | None) -> str:
    """A salted hash of the client address, for rate limits and marks only (never stored with a report)."""
    return hashlib.sha256(_SALT + (ip or "unknown").encode()).hexdigest()[:24]


def _iso(value: datetime) -> str:
    return value.astimezone(timezone.utc).isoformat(timespec="seconds")


def clean_photo(data_url: str) -> bytes:
    """A data: URL of a JPEG, PNG or WebP picture -> a JPEG of at most 1280 px, without metadata."""
    from PIL import Image, ImageOps, UnidentifiedImageError

    head, _, payload = data_url.partition(",")
    if not head.startswith("data:image/") or ";base64" not in head:
        raise ReportError("The photo must be a JPEG, PNG or WebP picture.")
    try:
        raw = base64.b64decode(payload, validate=True)
    except (binascii.Error, ValueError):
        raise ReportError("The photo could not be read.")
    if len(raw) > PHOTO_MAX_BYTES:
        raise ReportError("The photo is too large (3 MB at most).", 413)
    try:
        img = Image.open(io.BytesIO(raw))
        if img.format not in ("JPEG", "PNG", "WEBP", "MPO"):
            raise ReportError("The photo must be a JPEG, PNG or WebP picture.")
        if img.width * img.height > 40_000_000:
            raise ReportError("The photo is too large.", 413)
        img = ImageOps.exif_transpose(img)
        img = img.convert("RGB")
        img.thumbnail((PHOTO_MAX_SIDE, PHOTO_MAX_SIDE))
        out = io.BytesIO()
        img.save(out, "JPEG", quality=78, optimize=True)  # no exif= argument: the metadata is not copied
    except ReportError:
        raise
    except (UnidentifiedImageError, OSError, ValueError, Image.DecompressionBombError):
        raise ReportError("The photo could not be read.")
    return out.getvalue()


class ReportStore:
    def __init__(self, folder: Path | None = None):
        self.folder = folder
        self.lock = threading.RLock()
        self.reports: dict[str, dict] = {}
        self.recent: dict[str, deque] = {}
        self.loaded = False

    # ---- files ---------------------------------------------------

    def _folder(self) -> Path:
        return self.folder or config.backend_data()

    def _ensure_loaded(self) -> None:
        if self.loaded:
            return
        self.loaded = True
        path = self._folder() / FILE_NAME
        try:
            data = json.loads(path.read_text())
            self.reports = {r["id"]: r for r in data.get("reports", []) if isinstance(r, dict) and "id" in r}
        except FileNotFoundError:
            pass
        except (OSError, ValueError) as exc:
            log.warning("ignoring %s (%s)", path, exc)

    def _save(self) -> None:
        folder = self._folder()
        try:
            folder.mkdir(parents=True, exist_ok=True)
            tmp = folder / (FILE_NAME + ".tmp")
            tmp.write_text(json.dumps({"reports": list(self.reports.values())}, separators=(",", ":")))
            os.replace(tmp, folder / FILE_NAME)
        except OSError as exc:  # a read-only disk: reports still work in memory
            log.warning("could not save reports: %s", exc)

    def _photo_path(self, report_id: str) -> Path:
        return self._folder() / PHOTO_DIR / f"{report_id}.jpg"

    def _drop(self, report_id: str) -> None:
        self.reports.pop(report_id, None)
        try:
            self._photo_path(report_id).unlink()
        except OSError:
            pass

    def _prune(self, now: datetime) -> None:
        for rid, r in list(self.reports.items()):
            if datetime.fromisoformat(r["expiresAt"]) <= now:
                self._drop(rid)

    # ---- writes --------------------------------------------------

    def add(self, *, kind: str, lat: float, lng: float, place: str | None, story: str, avoid: bool,
            reporter: str | None, photo: str | None, client: str, now: datetime | None = None) -> tuple[dict, str]:
        """Store a report -> (the public report, the token that removes it)."""
        if kind not in REPORT_TYPES:
            raise ReportError(f"Unknown kind of crime: {kind}.")
        now = now or datetime.now(timezone.utc)
        picture = clean_photo(photo) if photo else None
        with self.lock:
            self._ensure_loaded()
            self._prune(now)
            stamps = self.recent.setdefault(client, deque())
            while stamps and stamps[0] < time.monotonic() - RATE_WINDOW_S:
                stamps.popleft()
            if len(stamps) >= RATE_MAX:
                raise ReportError("Too many reports from this device. Try again in a few minutes.", 429)
            stamps.append(time.monotonic())
            rid = secrets.token_hex(6)
            token = secrets.token_urlsafe(18)
            report = {
                "id": rid, "type": kind, "lat": round(lat, 4), "lng": round(lng, 4),
                "place": (place or "").strip()[:120] or None, "story": story.strip()[:2000],
                "avoid": bool(avoid), "reporter": (reporter or "").strip()[:40] or "A CrimeRadar user",
                "createdAt": _iso(now), "expiresAt": _iso(now + KEEP), "hasPhoto": picture is not None,
                "flags": [], "tokenHash": hashlib.sha256(token.encode()).hexdigest(),
            }
            if picture is not None:
                try:
                    self._photo_path(rid).parent.mkdir(parents=True, exist_ok=True)
                    self._photo_path(rid).write_bytes(picture)
                except OSError as exc:
                    log.warning("could not save a report photo: %s", exc)
                    report["hasPhoto"] = False
            self.reports[rid] = report
            for old in sorted(self.reports.values(), key=lambda r: r["createdAt"])[:-MAX_ACTIVE]:
                self._drop(old["id"])
            self._save()
            return public(report), token

    def flag(self, report_id: str, client: str) -> dict | None:
        """Mark a report as not accurate (once per device) -> {flags, hidden}, or None if it is gone."""
        with self.lock:
            self._ensure_loaded()
            r = self.reports.get(report_id)
            if r is None:
                return None
            if client not in r["flags"]:
                r["flags"].append(client)
                self._save()
            return {"flags": len(r["flags"]), "hidden": len(r["flags"]) >= HIDE_AFTER_FLAGS}

    def remove(self, report_id: str, token: str) -> bool:
        with self.lock:
            self._ensure_loaded()
            r = self.reports.get(report_id)
            if r is None or not secrets.compare_digest(r["tokenHash"], hashlib.sha256(token.encode()).hexdigest()):
                return False
            self._drop(report_id)
            self._save()
            return True

    # ---- reads ---------------------------------------------------

    def active(self, now: datetime | None = None) -> list[dict]:
        """Reports still in their day and not hidden by marks, newest first (public fields only)."""
        now = now or datetime.now(timezone.utc)
        with self.lock:
            self._ensure_loaded()
            self._prune(now)
            shown = [public(r) for r in self.reports.values() if len(r["flags"]) < HIDE_AFTER_FLAGS]
        return sorted(shown, key=lambda r: r["createdAt"], reverse=True)

    def photo(self, report_id: str) -> bytes | None:
        with self.lock:
            self._ensure_loaded()
            r = self.reports.get(report_id)
            if r is None or not r.get("hasPhoto") or len(r["flags"]) >= HIDE_AFTER_FLAGS:
                return None
        try:
            return self._photo_path(report_id).read_bytes()
        except OSError:
            return None


def public(r: dict) -> dict:
    """What every user sees: no token, no marks, no device keys."""
    return {
        "id": r["id"], "type": r["type"], "typeLabel": REPORT_TYPES.get(r["type"], "Crime"),
        "lat": r["lat"], "lng": r["lng"], "place": r["place"], "story": r["story"], "avoid": r["avoid"],
        "reporter": r["reporter"], "createdAt": r["createdAt"], "expiresAt": r["expiresAt"],
        "photoUrl": f"/api/reports/{r['id']}/photo" if r.get("hasPhoto") else None,
        "flags": len(r.get("flags", [])),
    }


STORE = ReportStore()

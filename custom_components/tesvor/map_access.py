"""Private storage and authenticated HTTP access for Tesvor map images."""

from __future__ import annotations

import logging
from datetime import timedelta
from pathlib import Path
import shutil

from aiohttp import web

from homeassistant.components.http import HomeAssistantView
from homeassistant.components.http.auth import async_sign_path
from homeassistant.core import HomeAssistant

_LOGGER = logging.getLogger(__name__)

MAPS_URL_PREFIX = "/api/tesvor/maps"
MAP_URL_EXPIRATION = timedelta(hours=12)

# Relative to the Home Assistant configuration directory. Map images are
# private files: they live outside ``www`` and are served by TesvorMapView.
MAPS_DIR = ("tesvor", "maps")
LEGACY_PUBLIC_DIR = ("www", "tesvor", "maps")


def maps_directory(hass: HomeAssistant) -> Path:
    """Return the directory the integration stores map images in."""
    return Path(hass.config.path(*MAPS_DIR))


def map_url(
    hass: HomeAssistant, path: str | Path, base_dir: Path | None = None
) -> str | None:
    """Return a signed URL for a stored map image, or None when it is not one."""
    base = (Path(base_dir) if base_dir is not None else maps_directory(hass)).resolve()
    try:
        relative = Path(path).resolve().relative_to(base)
    except ValueError:
        return None
    if not relative.parts:
        return None
    return async_sign_path(hass, f"{MAPS_URL_PREFIX}/{relative.as_posix()}", MAP_URL_EXPIRATION)


class TesvorMapView(HomeAssistantView):
    """Serve stored map images to authenticated Home Assistant users."""

    url = MAPS_URL_PREFIX + "/{requested_path:.+}"
    name = "api:tesvor:maps"
    requires_auth = True

    def __init__(self, base_dir: Path) -> None:
        """Initialize the view for the given map directory."""
        self._base_dir = Path(base_dir).resolve()

    async def get(self, request: web.Request, requested_path: str) -> web.StreamResponse:
        """Return a stored map image."""
        target = (self._base_dir / requested_path).resolve()
        if not target.is_relative_to(self._base_dir):
            raise web.HTTPForbidden()
        if not target.is_file():
            raise web.HTTPNotFound()
        return web.FileResponse(target)


def _move_legacy_files(legacy_dir: Path, new_dir: Path) -> int:
    """Move map images out of the public directory into the private one."""
    moved = 0
    for source in legacy_dir.rglob("*"):
        if not source.is_file():
            continue
        target = new_dir / source.relative_to(legacy_dir)
        target.parent.mkdir(parents=True, exist_ok=True)
        if target.exists():
            # Both copies exist already; only the public one has to go.
            source.unlink()
            continue
        shutil.move(str(source), str(target))
        moved += 1

    directories = [legacy_dir, *(p for p in legacy_dir.rglob("*") if p.is_dir())]
    for directory in sorted(directories, key=lambda p: len(p.parts), reverse=True):
        try:
            directory.rmdir()
        except OSError:
            pass
    return moved


async def async_migrate_public_maps(hass: HomeAssistant) -> int:
    """Move map images stored under www into the private map directory.

    Returns the number of files moved; directories left empty are removed,
    including the former ``www/tesvor`` folder.
    """
    legacy = Path(hass.config.path(*LEGACY_PUBLIC_DIR))
    if not legacy.is_dir():
        return 0
    new_dir = maps_directory(hass)
    moved = await hass.async_add_executor_job(_move_legacy_files, legacy, new_dir)
    try:
        Path(hass.config.path("www", "tesvor")).rmdir()
    except OSError:
        pass
    _LOGGER.info("Moved %s map files from %s to %s", moved, legacy, new_dir)
    return moved

"""Exercise private map storage, signed URLs and the authenticated map view."""

import tempfile
import unittest
from pathlib import Path

from aiohttp import web
from homeassistant.core import HomeAssistant

from custom_components.tesvor.map_access import (
    MAPS_URL_PREFIX,
    TesvorMapView,
    async_migrate_public_maps,
    map_url,
    maps_directory,
)


class MapStorageTests(unittest.IsolatedAsyncioTestCase):
    """Map images stay out of www and are only reachable through TesvorMapView."""

    async def asyncSetUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.hass = HomeAssistant(self.directory.name)
        self.hass.data["http.auth"] = "test-refresh-token"

    async def asyncTearDown(self):
        await self.hass.async_stop()
        self.directory.cleanup()

    def test_maps_directory_is_outside_www(self):
        directory = maps_directory(self.hass)
        self.assertEqual(directory, Path(self.directory.name) / "tesvor" / "maps")
        self.assertNotIn("www", directory.parts)

    def test_map_url_signs_only_stored_maps(self):
        png = maps_directory(self.hass) / "realtime" / "map.png"
        png.parent.mkdir(parents=True, exist_ok=True)
        png.write_bytes(b"png")

        url = map_url(self.hass, png)
        self.assertTrue(url.startswith(f"{MAPS_URL_PREFIX}/realtime/map.png?authSig="))
        self.assertIsNone(map_url(self.hass, "/config/www/tesvor/maps/realtime/map.png"))
        self.assertIsNone(map_url(self.hass, "/etc/passwd"))

    async def test_migration_moves_public_maps_and_cleans_www(self):
        legacy = Path(self.hass.config.path("www", "tesvor", "maps"))
        for name in ("realtime/a.png", "history/2026-12-07_114502_1.png", "cloud/png/map.png"):
            path = legacy / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b"png")
        duplicate = maps_directory(self.hass) / "cloud" / "png" / "map.png"
        duplicate.parent.mkdir(parents=True, exist_ok=True)
        duplicate.write_bytes(b"newer")

        self.assertEqual(await async_migrate_public_maps(self.hass), 2)
        self.assertFalse(legacy.exists())
        self.assertFalse(Path(self.hass.config.path("www", "tesvor")).exists())
        self.assertEqual((maps_directory(self.hass) / "realtime" / "a.png").read_bytes(), b"png")
        self.assertEqual(duplicate.read_bytes(), b"newer")
        self.assertEqual(await async_migrate_public_maps(self.hass), 0)

    async def test_view_serves_stored_files_and_rejects_escaping_paths(self):
        base = maps_directory(self.hass)
        png = base / "realtime" / "a.png"
        png.parent.mkdir(parents=True, exist_ok=True)
        png.write_bytes(b"png")
        view = TesvorMapView(base)

        response = await view.get(None, "realtime/a.png")
        self.assertEqual(response.status, 200)
        with self.assertRaises(web.HTTPNotFound):
            await view.get(None, "realtime/missing.png")
        with self.assertRaises(web.HTTPForbidden):
            await view.get(None, "../config/secret.txt")
        with self.assertRaises(web.HTTPForbidden):
            await view.get(None, "/etc/passwd")

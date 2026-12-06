"""Automated unit and HTTP integration tests for the Zaginieni application."""

from __future__ import annotations

import json
import os
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.cookiejar import CookieJar
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from db import Database
from poland_data import VOIVODESHIPS, find_nearest_location
from server import ZaginieniServer


class ZaginieniIntegrationTests(unittest.TestCase):
    """End-to-end tests against a real temporary SQLite DB and live HTTP server."""

    def setUp(self) -> None:
        os.environ["ZAGINIENI_QUIET"] = "1"
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.tmp_dir.name) / "test_zaginieni.db"
        self.db = Database(self.db_path)
        self.server = ZaginieniServer(("127.0.0.1", 0), db=self.db)
        self.port = self.server.server_address[1]
        self.base_url = f"http://127.0.0.1:{self.port}"
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

        self.cookie_jar = CookieJar()
        self.opener = urllib.request.build_opener(
            urllib.request.HTTPCookieProcessor(self.cookie_jar)
        )

    def tearDown(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.tmp_dir.cleanup()

    def _request(self, method: str, path: str, body: dict | None = None) -> tuple[int, dict]:
        data = json.dumps(body).encode("utf-8") if body is not None else None
        headers = {"Content-Type": "application/json"} if body is not None else {}
        req = urllib.request.Request(
            f"{self.base_url}{path}",
            data=data,
            headers=headers,
            method=method,
        )
        try:
            with self.opener.open(req, timeout=5) as resp:
                return resp.status, json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as err:
            return err.code, json.loads(err.read().decode("utf-8"))

    def test_poland_voivodeships_and_geolocation(self) -> None:
        self.assertEqual(len(VOIVODESHIPS), 16)
        # Coordinates near Krakow
        nearest = find_nearest_location(50.064, 19.944)
        self.assertEqual(nearest["voivodeship"], "małopolskie")
        self.assertEqual(nearest["city"], "Kraków")

        status, data = self._request("POST", "/api/locate", {"latitude": 52.23, "longitude": 21.01})
        self.assertEqual(status, 200)
        self.assertEqual(data["location"]["voivodeship"], "mazowieckie")
        self.assertEqual(data["location"]["city"], "Warszawa")

    def test_static_and_pwa_assets_served(self) -> None:
        for path in ["/", "/manifest.json", "/sw.js", "/static/styles.css", "/static/app.js", "/static/portraits/person-1.svg"]:
            with self.opener.open(f"{self.base_url}{path}", timeout=5) as resp:
                self.assertEqual(resp.status, 200, f"Expected 200 for {path}")

    def test_full_user_lifecycle_sighting_alert_and_delete(self) -> None:
        # Unauthenticated access to /api/missing must fail
        status, _ = self._request("GET", "/api/missing")
        self.assertEqual(status, 401)

        # Register user with all required fields
        reg_payload = {
            "first_name": "Anna",
            "last_name": "Nowak",
            "username": "anna_nowak",
            "phone": "+48 501 222 333",
            "email": "anna.nowak@example.pl",
            "voivodeship": "mazowieckie",
            "city": "Warszawa",
            "password": "tajneHaslo123",
        }
        status, reg_res = self._request("POST", "/api/register", reg_payload)
        self.assertEqual(status, 201)
        self.assertEqual(reg_res["user"]["username"], "anna_nowak")
        self.assertEqual(reg_res["user"]["voivodeship"], "mazowieckie")

        # Logout and login again with username and password
        status, _ = self._request("POST", "/api/logout", {})
        self.assertEqual(status, 200)
        status, _ = self._request("GET", "/api/me")
        self.assertEqual(status, 401)

        status, login_res = self._request(
            "POST",
            "/api/login",
            {"username": "anna_nowak", "password": "tajneHaslo123"},
        )
        self.assertEqual(status, 200)
        self.assertEqual(login_res["user"]["city"], "Warszawa")

        # Fetch missing persons with photos & descriptions
        status, missing_res = self._request("GET", "/api/missing")
        self.assertEqual(status, 200)
        persons = missing_res["missing_persons"]
        self.assertGreaterEqual(len(persons), 6)
        first = persons[0]
        self.assertTrue(first["photo_url"].startswith("/static/portraits/"))
        self.assertTrue(len(first["description"]) > 20)

        # Update profile voivodeship, city, and GPS coordinates
        status, prof_res = self._request(
            "PUT",
            "/api/profile",
            {
                "voivodeship": "pomorskie",
                "city": "Gdańsk",
                "latitude": 54.352,
                "longitude": 18.646,
                "notifications_enabled": True,
                "background_sync_enabled": True,
            },
        )
        self.assertEqual(status, 200)
        self.assertEqual(prof_res["user"]["voivodeship"], "pomorskie")
        self.assertEqual(prof_res["user"]["city"], "Gdańsk")

        # Report a "Widziałem / Widziałam" sighting
        status, sight_res = self._request(
            "POST",
            "/api/sightings",
            {
                "missing_person_id": first["id"],
                "location_text": "Gdańsk Główny, peron 2",
                "details": "Widziano osobę w czerwonej kurtce.",
                "latitude": 54.355,
                "longitude": 18.644,
            },
        )
        self.assertEqual(status, 201)
        self.assertIn("sighting", sight_res)
        self.assertIn("alert", sight_res)

        # Trigger a test background alert and verify alerts feed
        status, alert_res = self._request("POST", "/api/alerts/test", {})
        self.assertEqual(status, 201)
        alert_id = alert_res["alert"]["id"]

        status, list_alerts = self._request("GET", f"/api/alerts?since_id={alert_id - 1}")
        self.assertEqual(status, 200)
        self.assertTrue(any(a["id"] == alert_id for a in list_alerts["alerts"]))

        # Delete account permanently
        status, del_res = self._request("DELETE", "/api/account")
        self.assertEqual(status, 200)
        self.assertTrue(del_res["deleted"])

        # Subsequent /api/me and login with deleted account must fail
        status, _ = self._request("GET", "/api/me")
        self.assertEqual(status, 401)
        status, _ = self._request(
            "POST",
            "/api/login",
            {"username": "anna_nowak", "password": "tajneHaslo123"},
        )
        self.assertEqual(status, 401)


if __name__ == "__main__":
    unittest.main()

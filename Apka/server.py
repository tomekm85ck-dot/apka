"""Zero-dependency HTTP/REST/SSE server for the Zaginieni application."""

from __future__ import annotations

import json
import mimetypes
import os
import queue
import threading
import time
from http import cookies
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import parse_qs, urlparse

from db import Database, DEFAULT_DB_PATH
from poland_data import find_nearest_location, list_regions_payload

ROOT_DIR = Path(__file__).resolve().parent
STATIC_DIR = ROOT_DIR / "static"
SESSION_COOKIE_NAME = "zaginieni_session"

mimetypes.add_type("application/javascript", ".js")
mimetypes.add_type("application/manifest+json", ".json")
mimetypes.add_type("image/svg+xml", ".svg")


class AlertBroadcaster:
    """In-memory pub/sub hub for Server-Sent Events (SSE) alerts."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._subscribers: List[queue.Queue[Dict[str, Any]]] = []

    def subscribe(self) -> queue.Queue[Dict[str, Any]]:
        q: queue.Queue[Dict[str, Any]] = queue.Queue(maxsize=32)
        with self._lock:
            self._subscribers.append(q)
        return q

    def unsubscribe(self, q: queue.Queue[Dict[str, Any]]) -> None:
        with self._lock:
            if q in self._subscribers:
                self._subscribers.remove(q)

    def publish(self, event_type: str, payload: Dict[str, Any]) -> None:
        event = {"type": event_type, "payload": payload}
        with self._lock:
            dead: List[queue.Queue[Dict[str, Any]]] = []
            for q in self._subscribers:
                try:
                    q.put_nowait(event)
                except queue.Full:
                    dead.append(q)
            for q in dead:
                self._subscribers.remove(q)


class ZaginieniServer(ThreadingHTTPServer):
    """ThreadingHTTPServer carrying shared Database and AlertBroadcaster."""

    allow_reuse_address = True

    def __init__(
        self,
        server_address: Tuple[str, int],
        db: Optional[Database] = None,
        static_dir: Path = STATIC_DIR,
    ) -> None:
        self.db = db or Database(DEFAULT_DB_PATH)
        self.broadcaster = AlertBroadcaster()
        self.static_dir = static_dir
        super().__init__(server_address, ZaginieniHandler)


class ZaginieniHandler(BaseHTTPRequestHandler):
    """HTTP request handler for static PWA assets and JSON/SSE API."""

    protocol_version = "HTTP/1.1"
    server: ZaginieniServer

    def log_message(self, format: str, *args: Any) -> None:
        # Keep console concise; silence during unit tests if env var set
        if os.environ.get("ZAGINIENI_QUIET") == "1":
            return
        super().log_message(format, *args)

    def _read_json_body(self) -> Dict[str, Any]:
        length = int(self.headers.get("Content-Length", "0") or "0")
        if length <= 0:
            return {}
        if length > 1_048_576:
            raise ValueError("Żądanie jest zbyt duże.")
        raw = self.rfile.read(length)
        try:
            data = json.loads(raw.decode("utf-8"))
        except json.JSONDecodeError as exc:
            raise ValueError("Nieprawidłowy format JSON.") from exc
        if not isinstance(data, dict):
            raise ValueError("Oczekiwano obiektu JSON.")
        return data

    def _send_json(
        self,
        status: int,
        payload: Any,
        extra_headers: Optional[Dict[str, str]] = None,
    ) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        if extra_headers:
            for k, v in extra_headers.items():
                self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def _send_file(
        self,
        file_path: Path,
        content_type: Optional[str] = None,
        extra_headers: Optional[Dict[str, str]] = None,
    ) -> None:
        if not file_path.is_file():
            self._send_json(404, {"error": "Nie znaleziono zasobu."})
            return
        data = file_path.read_bytes()
        guessed, _ = mimetypes.guess_type(str(file_path))
        mime = content_type or guessed or "application/octet-stream"
        if mime.startswith("text/") or mime in (
            "application/javascript",
            "application/manifest+json",
            "image/svg+xml",
        ):
            mime = f"{mime}; charset=utf-8"

        self.send_response(200)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(data)))
        if extra_headers:
            for k, v in extra_headers.items():
                self.send_header(k, v)
        self.end_headers()
        self.wfile.write(data)

    def _extract_token(self) -> Optional[str]:
        auth_header = self.headers.get("Authorization", "")
        if auth_header.lower().startswith("bearer "):
            token = auth_header[7:].strip()
            if token:
                return token
        cookie_header = self.headers.get("Cookie", "")
        if cookie_header:
            jar = cookies.SimpleCookie()
            jar.load(cookie_header)
            if SESSION_COOKIE_NAME in jar:
                return jar[SESSION_COOKIE_NAME].value
        return None

    def _require_auth(self) -> Optional[Dict[str, Any]]:
        token = self._extract_token()
        user = self.server.db.get_user_by_session(token or "")
        if not user:
            self._send_json(401, {"error": "Wymagane zalogowanie do aplikacji."})
            return None
        return user

    @staticmethod
    def _cookie_header(token: str, clear: bool = False) -> str:
        if clear:
            return f"{SESSION_COOKIE_NAME}=; Path=/; HttpOnly; SameSite=Lax; Max-Age=0"
        return f"{SESSION_COOKIE_NAME}={token}; Path=/; HttpOnly; SameSite=Lax; Max-Age=1209600"

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        path = parsed.path
        query = parse_qs(parsed.query)

        # Static & PWA endpoints
        if path == "/" or path == "/index.html":
            self._send_file(self.server.static_dir / "index.html", "text/html")
            return
        if path == "/sw.js":
            self._send_file(
                self.server.static_dir / "sw.js",
                "application/javascript",
                {
                    "Cache-Control": "no-cache",
                    "Service-Worker-Allowed": "/",
                },
            )
            return
        if path == "/manifest.json":
            self._send_file(
                self.server.static_dir / "manifest.json",
                "application/manifest+json",
                {"Cache-Control": "no-cache"},
            )
            return
        if path.startswith("/static/"):
            rel = path[len("/static/"):]
            target = (self.server.static_dir / rel).resolve()
            static_root = self.server.static_dir.resolve()
            if static_root not in target.parents and target != static_root:
                self._send_json(403, {"error": "Brak dostępu."})
                return
            self._send_file(target)
            return

        # Public metadata
        if path == "/api/regions":
            self._send_json(200, {"voivodeships": list_regions_payload()})
            return

        if path == "/api/health":
            self._send_json(200, {"status": "ok", "app": "zaginieni"})
            return

        # Authenticated endpoints
        if path == "/api/me":
            user = self._require_auth()
            if user:
                self._send_json(200, {"user": user})
            return

        if path == "/api/missing":
            user = self._require_auth()
            if not user:
                return
            voivodeship = query.get("voivodeship", [None])[0]
            city = query.get("city", [None])[0]
            q = query.get("q", [None])[0]
            lat_raw = query.get("lat", [None])[0]
            lon_raw = query.get("lon", [None])[0]
            user_lat = float(lat_raw) if lat_raw else user.get("latitude")
            user_lon = float(lon_raw) if lon_raw else user.get("longitude")
            items = self.server.db.list_missing_persons(
                voivodeship=voivodeship or None,
                city=city or None,
                query=q or None,
                user_lat=user_lat,
                user_lon=user_lon,
            )
            nearby_only = query.get("nearby", ["0"])[0] == "1"
            if nearby_only and user_lat is not None and user_lon is not None:
                items = [
                    i for i in items
                    if (i["distance_km"] is not None and i["distance_km"] <= 120.0)
                    or i["voivodeship"].lower() == user["voivodeship"].lower()
                ]
                items.sort(key=lambda x: (x["distance_km"] if x["distance_km"] is not None else 9999.0))
            self._send_json(200, {"missing_persons": items})
            return

        if path == "/api/alerts":
            user = self._require_auth()
            if not user:
                return
            voivodeship = query.get("voivodeship", [None])[0]
            since_raw = query.get("since_id", ["0"])[0]
            try:
                since_id = int(since_raw)
            except ValueError:
                since_id = 0
            alerts = self.server.db.list_alerts(
                voivodeship=voivodeship or None,
                since_id=since_id,
            )
            self._send_json(200, {"alerts": alerts})
            return

        if path == "/api/events":
            user = self._require_auth()
            if not user:
                return
            self._handle_sse(user)
            return

        self._send_json(404, {"error": "Nieznany punkt końcowy API."})

    def do_POST(self) -> None:
        parsed = urlparse(self.path)
        path = parsed.path

        try:
            data = self._read_json_body()
        except ValueError as exc:
            self._send_json(400, {"error": str(exc)})
            return

        if path == "/api/register":
            try:
                user = self.server.db.create_user(data)
                token = self.server.db.create_session(user["id"])
            except ValueError as exc:
                self._send_json(400, {"error": str(exc)})
                return
            self._send_json(
                201,
                {"user": user, "token": token},
                {"Set-Cookie": self._cookie_header(token)},
            )
            return

        if path == "/api/login":
            username = str(data.get("username", "")).strip()
            password = str(data.get("password", ""))
            if not username or not password:
                self._send_json(400, {"error": "Podaj nazwę użytkownika oraz hasło."})
                return
            user = self.server.db.authenticate_user(username, password)
            if not user:
                self._send_json(401, {"error": "Nieprawidłowa nazwa użytkownika lub hasło."})
                return
            token = self.server.db.create_session(user["id"])
            self._send_json(
                200,
                {"user": user, "token": token},
                {"Set-Cookie": self._cookie_header(token)},
            )
            return

        if path == "/api/logout":
            token = self._extract_token()
            if token:
                self.server.db.delete_session(token)
            self._send_json(
                200,
                {"ok": True},
                {"Set-Cookie": self._cookie_header("", clear=True)},
            )
            return

        if path == "/api/locate":
            try:
                lat = float(data["latitude"])
                lon = float(data["longitude"])
            except (KeyError, TypeError, ValueError):
                self._send_json(400, {"error": "Podaj poprawne współrzędne latitude i longitude."})
                return
            match = find_nearest_location(lat, lon)
            self._send_json(200, {"location": match, "latitude": lat, "longitude": lon})
            return

        if path == "/api/sightings":
            user = self._require_auth()
            if not user:
                return
            try:
                person_id = int(data["missing_person_id"])
            except (KeyError, TypeError, ValueError):
                self._send_json(400, {"error": "Nieprawidłowy identyfikator osoby zaginionej."})
                return
            location_text = str(data.get("location_text", "")).strip()
            details = str(data.get("details", "")).strip()
            observed_at = data.get("observed_at")
            lat = data.get("latitude")
            lon = data.get("longitude")
            try:
                result = self.server.db.add_sighting(
                    missing_person_id=person_id,
                    user=user,
                    location_text=location_text,
                    details=details,
                    observed_at=str(observed_at) if observed_at else None,
                    latitude=float(lat) if lat is not None else None,
                    longitude=float(lon) if lon is not None else None,
                )
            except ValueError as exc:
                self._send_json(400, {"error": str(exc)})
                return

            self.server.broadcaster.publish("alert", result["alert"])
            self._send_json(201, result)
            return

        if path == "/api/alerts/test":
            user = self._require_auth()
            if not user:
                return
            voivodeship = str(data.get("voivodeship") or user["voivodeship"])
            city = str(data.get("city") or user["city"])
            title = str(data.get("title") or f"PILNY ALERT: {city} ({voivodeship})")
            message = str(
                data.get("message")
                or f"Testowe powiadomienie alarmowe dla regionu {city}, woj. {voivodeship}. Sprawdź listę osób zaginionych."
            )
            alert = self.server.db.create_alert(
                voivodeship=voivodeship,
                city=city,
                title=title,
                message=message,
                severity="critical",
            )
            self.server.broadcaster.publish("alert", alert)
            self._send_json(201, {"alert": alert})
            return

        self._send_json(404, {"error": "Nieznany punkt końcowy API."})

    def do_PUT(self) -> None:
        parsed = urlparse(self.path)
        if parsed.path != "/api/profile":
            self._send_json(404, {"error": "Nieznany punkt końcowy API."})
            return

        user = self._require_auth()
        if not user:
            return
        try:
            data = self._read_json_body()
            updated = self.server.db.update_user_profile(user["id"], data)
        except ValueError as exc:
            self._send_json(400, {"error": str(exc)})
            return
        self._send_json(200, {"user": updated})

    def do_DELETE(self) -> None:
        parsed = urlparse(self.path)
        if parsed.path != "/api/account":
            self._send_json(404, {"error": "Nieznany punkt końcowy API."})
            return

        user = self._require_auth()
        if not user:
            return
        deleted = self.server.db.delete_user(user["id"])
        if not deleted:
            self._send_json(404, {"error": "Nie znaleziono konta."})
            return
        self._send_json(
            200,
            {"deleted": True},
            {"Set-Cookie": self._cookie_header("", clear=True)},
        )

    def _handle_sse(self, user: Dict[str, Any]) -> None:
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Connection", "keep-alive")
        self.end_headers()

        q = self.server.broadcaster.subscribe()
        try:
            hello = json.dumps({"user_id": user["id"], "voivodeship": user["voivodeship"]})
            self.wfile.write(f"event: connected\ndata: {hello}\n\n".encode("utf-8"))
            self.wfile.flush()

            last_heartbeat = time.monotonic()
            while True:
                try:
                    event = q.get(timeout=5.0)
                    payload_str = json.dumps(event["payload"], ensure_ascii=False)
                    frame = f"event: {event['type']}\ndata: {payload_str}\n\n"
                    self.wfile.write(frame.encode("utf-8"))
                    self.wfile.flush()
                except queue.Empty:
                    if time.monotonic() - last_heartbeat >= 15.0:
                        self.wfile.write(b": keepalive\n\n")
                        self.wfile.flush()
                        last_heartbeat = time.monotonic()
        except (BrokenPipeError, ConnectionResetError, OSError):
            pass
        finally:
            self.server.broadcaster.unsubscribe(q)


def run_server(host: str = "127.0.0.1", port: int = 8080) -> None:
    """Start the Zaginieni server and run until interrupted."""
    server = ZaginieniServer((host, port))
    print(f"Aplikacja 'Zaginieni' uruchomiona pod adresem: http://{host}:{port}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nZamykanie serwera...")
    finally:
        server.server_close()


if __name__ == "__main__":
    port = int(os.environ.get("PORT", "8080"))
    host = os.environ.get("HOST", "127.0.0.1")
    run_server(host=host, port=port)

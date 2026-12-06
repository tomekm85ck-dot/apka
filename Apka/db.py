"""SQLite database layer for the Zaginieni missing persons application."""

from __future__ import annotations

import hashlib
import hmac
import os
import secrets
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional

from poland_data import VOIVODESHIPS, get_city_coordinates, haversine_km

DEFAULT_DB_PATH = Path(__file__).resolve().parent / "zaginieni.db"
SESSION_TTL_DAYS = 14


def utc_now_iso() -> str:
    """Return current UTC timestamp in ISO-8601 format."""
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def hash_password(password: str, salt: Optional[str] = None) -> str:
    """Hash a password using PBKDF2-HMAC-SHA256 with a random salt."""
    salt_hex = salt or secrets.token_hex(16)
    derived = hashlib.pbkdf2_hmac(
        "sha256",
        password.encode("utf-8"),
        salt_hex.encode("utf-8"),
        120_000,
    ).hex()
    return f"{salt_hex}${derived}"


def verify_password(password: str, stored_hash: str) -> bool:
    """Verify a plaintext password against a stored salt$hash string."""
    if "$" not in stored_hash:
        return False
    salt_hex, expected_hex = stored_hash.split("$", 1)
    candidate = hash_password(password, salt=salt_hex)
    return hmac.compare_digest(candidate, f"{salt_hex}${expected_hex}")


class Database:
    """Thread-safe helper around SQLite for Zaginieni."""

    def __init__(self, db_path: Path | str = DEFAULT_DB_PATH) -> None:
        self.db_path = Path(db_path)
        self._init_schema()
        self._seed_initial_data()

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.db_path, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON;")
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS users (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    first_name TEXT NOT NULL,
                    last_name TEXT NOT NULL,
                    username TEXT NOT NULL UNIQUE COLLATE NOCASE,
                    phone TEXT NOT NULL,
                    email TEXT NOT NULL UNIQUE COLLATE NOCASE,
                    voivodeship TEXT NOT NULL,
                    city TEXT NOT NULL,
                    latitude REAL,
                    longitude REAL,
                    notifications_enabled INTEGER NOT NULL DEFAULT 1,
                    background_sync_enabled INTEGER NOT NULL DEFAULT 1,
                    password_hash TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS sessions (
                    token TEXT PRIMARY KEY,
                    user_id INTEGER NOT NULL,
                    created_at TEXT NOT NULL,
                    expires_at TEXT NOT NULL,
                    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS missing_persons (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    full_name TEXT NOT NULL,
                    age INTEGER NOT NULL,
                    height_cm INTEGER NOT NULL,
                    build TEXT NOT NULL,
                    eye_color TEXT NOT NULL,
                    hair_color TEXT NOT NULL,
                    distinguishing_marks TEXT NOT NULL,
                    clothing TEXT NOT NULL,
                    last_seen_date TEXT NOT NULL,
                    last_seen_place TEXT NOT NULL,
                    voivodeship TEXT NOT NULL,
                    city TEXT NOT NULL,
                    latitude REAL NOT NULL,
                    longitude REAL NOT NULL,
                    photo_url TEXT NOT NULL,
                    alert_level TEXT NOT NULL,
                    case_number TEXT NOT NULL,
                    description TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'aktywny',
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS sightings (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    missing_person_id INTEGER NOT NULL,
                    user_id INTEGER NOT NULL,
                    reporter_name TEXT NOT NULL,
                    location_text TEXT NOT NULL,
                    latitude REAL,
                    longitude REAL,
                    observed_at TEXT NOT NULL,
                    details TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    FOREIGN KEY (missing_person_id) REFERENCES missing_persons(id) ON DELETE CASCADE,
                    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS alerts (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    missing_person_id INTEGER,
                    voivodeship TEXT NOT NULL,
                    city TEXT NOT NULL,
                    title TEXT NOT NULL,
                    message TEXT NOT NULL,
                    severity TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    FOREIGN KEY (missing_person_id) REFERENCES missing_persons(id) ON DELETE CASCADE
                );
                """
            )

    def _seed_initial_data(self) -> None:
        with self._connect() as conn:
            count = conn.execute("SELECT COUNT(*) FROM missing_persons").fetchone()[0]
            if count > 0:
                return

            now = utc_now_iso()
            seed_cases = [
                {
                    "full_name": "Kacper Nowak",
                    "age": 11,
                    "height_cm": 146,
                    "build": "szczupła",
                    "eye_color": "niebieskie",
                    "hair_color": "jasny blond, krótkie",
                    "distinguishing_marks": "Niewielka blizna nad lewą brwią, nosi okulary w granatowej oprawce.",
                    "clothing": "Czerwona kurtka przeciwdeszczowa, granatowe jeansy, czarne buty sportowe, szary plecak szkolny.",
                    "last_seen_date": "2026-12-03 13:15",
                    "last_seen_place": "Okolice Dworca Centralnego i ul. Emilii Plater",
                    "voivodeship": "mazowieckie",
                    "city": "Warszawa",
                    "latitude": 52.2288,
                    "longitude": 21.0032,
                    "photo_url": "/static/portraits/person-1.svg",
                    "alert_level": "CHILD ALERT",
                    "case_number": "KSP-2026/1203-A",
                    "description": "Chłopiec wracał ze szkoły w Śródmieściu i nie dotarł do domu. Może przemieszczać się komunikacją miejską lub pociągiem podmiejskim. W przypadku zauważenia prosimy o natychmiastowy kontakt z numerem 112.",
                },
                {
                    "full_name": "Zofia Kowalczyk",
                    "age": 74,
                    "height_cm": 162,
                    "build": "drobna",
                    "eye_color": "szare",
                    "hair_color": "siwe, upięte w kok",
                    "distinguishing_marks": "Porusza się powoli, może być zdezorientowana z powodu zaników pamięci. Posiada bransoletkę medyczną na prawym nadgarstku.",
                    "clothing": "Beżowy płaszcz zimowy, bordowy szalik, czarna czapka z dzianiny, ciemne botki.",
                    "last_seen_date": "2026-12-03 10:40",
                    "last_seen_place": "Park Jordana i okolice al. 3 Maja",
                    "voivodeship": "małopolskie",
                    "city": "Kraków",
                    "latitude": 50.0602,
                    "longitude": 19.9154,
                    "photo_url": "/static/portraits/person-2.svg",
                    "alert_level": "PILNY ALERT",
                    "case_number": "KMP-KR-884/26",
                    "description": "Pani Zofia wyszła na poranny spacer i nie powróciła do miejsca zamieszkania. Ze względu na niską temperaturę oraz stan zdrowia liczy się każda minuta.",
                },
                {
                    "full_name": "Michał Zieliński",
                    "age": 29,
                    "height_cm": 184,
                    "build": "wysportowana",
                    "eye_color": "piwne",
                    "hair_color": "ciemny brąz, krótki zarost",
                    "distinguishing_marks": "Tatuaż geometryczny na lewym przedramieniu, znamię na prawej szyi.",
                    "clothing": "Ciemnozielona parka z kapturem, grafitowa bluza, czarne spodnie bojówki, brązowe trapery.",
                    "last_seen_date": "2026-12-02 21:30",
                    "last_seen_place": "Bulwary nad Odrą, okolice Mostu Grunwaldzkiego",
                    "voivodeship": "dolnośląskie",
                    "city": "Wrocław",
                    "latitude": 51.1095,
                    "longitude": 17.0525,
                    "photo_url": "/static/portraits/person-3.svg",
                    "alert_level": "PILNY ALERT",
                    "case_number": "KWP-WR-441/26",
                    "description": "Ostatni raz widziany w rejonie nadodrzańskich bulwarów. Telefon zaginionego jest nieaktywny od godziny 22:00. Rodzina i policja apelują o pomoc do przechodniów oraz kierowców posiadających wideorejestratory.",
                },
                {
                    "full_name": "Amelia Wiśniewska",
                    "age": 16,
                    "height_cm": 168,
                    "build": "szczupła",
                    "eye_color": "zielone",
                    "hair_color": "rude, długie do ramion",
                    "distinguishing_marks": "Piegi na policzkach, kolczyk w lewym skrzydełku nosa.",
                    "clothing": "Czarna kurtka puchowa typu oversize, jasnoszary dres, białe trampki za kostkę.",
                    "last_seen_date": "2026-12-02 17:50",
                    "last_seen_place": "Gdańsk Wrzeszcz, okolice Galerii Bałtyckiej",
                    "voivodeship": "pomorskie",
                    "city": "Gdańsk",
                    "latitude": 54.3822,
                    "longitude": 18.6006,
                    "photo_url": "/static/portraits/person-4.svg",
                    "alert_level": "ALERT REGIONALNY",
                    "case_number": "KMP-GD-512/26",
                    "description": "Nastolatka nie wróciła do domu po zajęciach pozalekcyjnych. Może podróżować koleją SKM w kierunku Gdyni lub Sopotu.",
                },
                {
                    "full_name": "Tomasz Kamiński",
                    "age": 43,
                    "height_cm": 176,
                    "build": "średnia",
                    "eye_color": "brązowe",
                    "hair_color": "szpakowate, krótkie",
                    "distinguishing_marks": "Okulary korekcyjne w czarnej oprawie, delikatne utykanie na prawą nogę.",
                    "clothing": "Granatowa kurtka pikowana, jasnoniebieska koszula, ciemnoszare spodnie materiałowe.",
                    "last_seen_date": "2026-12-01 19:10",
                    "last_seen_place": "Okolice Stacji PKP Katowice i ul. Stawowej",
                    "voivodeship": "śląskie",
                    "city": "Katowice",
                    "latitude": 50.2584,
                    "longitude": 19.0175,
                    "photo_url": "/static/portraits/person-5.svg",
                    "alert_level": "ALERT REGIONALNY",
                    "case_number": "KMP-KT-907/26",
                    "description": "Mężczyzna wyszedł z pracy i miał wsiąść do pociągu w kierunku Gliwic. Od tego czasu nie nawiązał kontaktu z bliskimi.",
                },
                {
                    "full_name": "Hanna Lewandowska",
                    "age": 35,
                    "height_cm": 171,
                    "build": "szczupła",
                    "eye_color": "niebieskie",
                    "hair_color": "ciemny blond, związane w kucyk",
                    "distinguishing_marks": "Mały tatuaż w kształcie jaskółki na lewym nadgarstku.",
                    "clothing": "Karmelowy płaszcz, czarny golf, ciemne spodnie, beżowa torba na ramię.",
                    "last_seen_date": "2026-12-03 08:20",
                    "last_seen_place": "Stary Rynek i okolice ul. Półwiejskiej",
                    "voivodeship": "wielkopolskie",
                    "city": "Poznań",
                    "latitude": 52.4082,
                    "longitude": 16.9335,
                    "photo_url": "/static/portraits/person-6.svg",
                    "alert_level": "PILNY ALERT",
                    "case_number": "KMP-PZ-309/26",
                    "description": "Zaginiona była widziana rano w centrum Poznania. Osoby, które mogą mieć informacje o jej miejscu pobytu, proszone są o kontakt.",
                },
            ]

            for item in seed_cases:
                cur = conn.execute(
                    """
                    INSERT INTO missing_persons (
                        full_name, age, height_cm, build, eye_color, hair_color,
                        distinguishing_marks, clothing, last_seen_date, last_seen_place,
                        voivodeship, city, latitude, longitude, photo_url, alert_level,
                        case_number, description, status, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'aktywny', ?)
                    """,
                    (
                        item["full_name"],
                        item["age"],
                        item["height_cm"],
                        item["build"],
                        item["eye_color"],
                        item["hair_color"],
                        item["distinguishing_marks"],
                        item["clothing"],
                        item["last_seen_date"],
                        item["last_seen_place"],
                        item["voivodeship"],
                        item["city"],
                        item["latitude"],
                        item["longitude"],
                        item["photo_url"],
                        item["alert_level"],
                        item["case_number"],
                        item["description"],
                        now,
                    ),
                )
                person_id = cur.lastrowid
                conn.execute(
                    """
                    INSERT INTO alerts (
                        missing_person_id, voivodeship, city, title, message, severity, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        person_id,
                        item["voivodeship"],
                        item["city"],
                        f"{item['alert_level']}: {item['full_name']} ({item['age']} lat)",
                        f"Ostatnio widziano: {item['city']}, {item['last_seen_place']}. {item['clothing']}",
                        "critical" if "CHILD" in item["alert_level"] or "PILNY" in item["alert_level"] else "warning",
                        now,
                    ),
                )

    def create_user(self, data: Dict[str, Any]) -> Dict[str, Any]:
        """Validate and create a new user account."""
        required_fields = [
            "first_name",
            "last_name",
            "username",
            "phone",
            "email",
            "voivodeship",
            "city",
            "password",
        ]
        for field in required_fields:
            if not str(data.get(field, "")).strip():
                raise ValueError(f"Pole '{field}' jest wymagane.")

        voivodeship = str(data["voivodeship"]).strip().lower()
        if voivodeship not in VOIVODESHIPS:
            raise ValueError("Wybrano nieprawidłowe województwo.")

        city = str(data["city"]).strip()
        password = str(data["password"])
        if len(password) < 6:
            raise ValueError("Hasło musi mieć co najmniej 6 znaków.")

        lat = data.get("latitude")
        lon = data.get("longitude")
        if lat is None or lon is None:
            coords = get_city_coordinates(voivodeship, city)
            if coords is not None:
                lat, lon = coords

        now = utc_now_iso()
        pwd_hash = hash_password(password)
        try:
            with self._connect() as conn:
                cur = conn.execute(
                    """
                    INSERT INTO users (
                        first_name, last_name, username, phone, email,
                        voivodeship, city, latitude, longitude,
                        notifications_enabled, background_sync_enabled,
                        password_hash, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 1, 1, ?, ?)
                    """,
                    (
                        str(data["first_name"]).strip(),
                        str(data["last_name"]).strip(),
                        str(data["username"]).strip(),
                        str(data["phone"]).strip(),
                        str(data["email"]).strip().lower(),
                        voivodeship,
                        city,
                        float(lat) if lat is not None else None,
                        float(lon) if lon is not None else None,
                        pwd_hash,
                        now,
                    ),
                )
                user_id = cur.lastrowid
        except sqlite3.IntegrityError as exc:
            msg = str(exc).lower()
            if "username" in msg:
                raise ValueError("Ta nazwa użytkownika jest już zajęta.") from exc
            if "email" in msg:
                raise ValueError("Konto z tym adresem e-mail już istnieje.") from exc
            raise ValueError("Nie udało się utworzyć konta.") from exc

        user = self.get_user_by_id(user_id)
        assert user is not None
        return user

    def authenticate_user(self, username: str, password: str) -> Optional[Dict[str, Any]]:
        """Verify username and password, returning sanitized user dict if valid."""
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM users WHERE username = ? COLLATE NOCASE",
                (username.strip(),),
            ).fetchone()
        if not row or not verify_password(password, row["password_hash"]):
            return None
        return self._sanitize_user(row)

    def create_session(self, user_id: int) -> str:
        """Create and persist a new auth session token for a user."""
        token = secrets.token_urlsafe(32)
        now = datetime.now(timezone.utc).replace(microsecond=0)
        expires = now + timedelta(days=SESSION_TTL_DAYS)
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO sessions (token, user_id, created_at, expires_at) VALUES (?, ?, ?, ?)",
                (token, user_id, now.isoformat(), expires.isoformat()),
            )
        return token

    def get_user_by_session(self, token: str) -> Optional[Dict[str, Any]]:
        """Look up active user for a session token."""
        if not token:
            return None
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT u.*, s.expires_at
                FROM sessions s
                JOIN users u ON u.id = s.user_id
                WHERE s.token = ?
                """,
                (token,),
            ).fetchone()
            if not row:
                return None
            if row["expires_at"] < utc_now_iso():
                conn.execute("DELETE FROM sessions WHERE token = ?", (token,))
                return None
            return self._sanitize_user(row)

    def delete_session(self, token: str) -> None:
        """Invalidate a session token."""
        if not token:
            return
        with self._connect() as conn:
            conn.execute("DELETE FROM sessions WHERE token = ?", (token,))

    def get_user_by_id(self, user_id: int) -> Optional[Dict[str, Any]]:
        """Fetch sanitized user record by ID."""
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
        return self._sanitize_user(row) if row else None

    def update_user_profile(self, user_id: int, updates: Dict[str, Any]) -> Dict[str, Any]:
        """Update user voivodeship, city, location coordinates, or notification preferences."""
        current = self.get_user_by_id(user_id)
        if not current:
            raise ValueError("Użytkownik nie istnieje.")

        voivodeship = str(updates.get("voivodeship", current["voivodeship"])).strip().lower()
        if voivodeship not in VOIVODESHIPS:
            raise ValueError("Wybrano nieprawidłowe województwo.")

        city = str(updates.get("city", current["city"])).strip()
        if not city:
            raise ValueError("Miasto nie może być puste.")

        lat = updates.get("latitude", current["latitude"])
        lon = updates.get("longitude", current["longitude"])
        if "latitude" not in updates and "longitude" not in updates:
            coords = get_city_coordinates(voivodeship, city)
            if coords is not None:
                lat, lon = coords

        notif = 1 if updates.get("notifications_enabled", current["notifications_enabled"]) else 0
        bg_sync = 1 if updates.get("background_sync_enabled", current["background_sync_enabled"]) else 0

        with self._connect() as conn:
            conn.execute(
                """
                UPDATE users
                SET voivodeship = ?,
                    city = ?,
                    latitude = ?,
                    longitude = ?,
                    notifications_enabled = ?,
                    background_sync_enabled = ?
                WHERE id = ?
                """,
                (
                    voivodeship,
                    city,
                    float(lat) if lat is not None else None,
                    float(lon) if lon is not None else None,
                    notif,
                    bg_sync,
                    user_id,
                ),
            )
        updated = self.get_user_by_id(user_id)
        assert updated is not None
        return updated

    def delete_user(self, user_id: int) -> bool:
        """Permanently delete a user account and cascading sessions/sightings."""
        with self._connect() as conn:
            cur = conn.execute("DELETE FROM users WHERE id = ?", (user_id,))
            return cur.rowcount > 0

    def list_missing_persons(
        self,
        voivodeship: Optional[str] = None,
        city: Optional[str] = None,
        query: Optional[str] = None,
        user_lat: Optional[float] = None,
        user_lon: Optional[float] = None,
    ) -> List[Dict[str, Any]]:
        """List missing persons with sighting counts and optional distance calculations."""
        sql = """
            SELECT m.*,
                   (SELECT COUNT(*) FROM sightings s WHERE s.missing_person_id = m.id) AS sightings_count
            FROM missing_persons m
            WHERE 1=1
        """
        params: List[Any] = []
        if voivodeship:
            sql += " AND LOWER(m.voivodeship) = ?"
            params.append(voivodeship.strip().lower())
        if city:
            sql += " AND LOWER(m.city) LIKE ?"
            params.append(f"%{city.strip().lower()}%")
        if query:
            q = f"%{query.strip().lower()}%"
            sql += " AND (LOWER(m.full_name) LIKE ? OR LOWER(m.description) LIKE ? OR LOWER(m.city) LIKE ? OR LOWER(m.last_seen_place) LIKE ?)"
            params.extend([q, q, q, q])
        sql += " ORDER BY CASE m.alert_level WHEN 'CHILD ALERT' THEN 0 WHEN 'PILNY ALERT' THEN 1 ELSE 2 END, m.id DESC"

        with self._connect() as conn:
            rows = conn.execute(sql, params).fetchall()
            sighting_rows = conn.execute(
                "SELECT * FROM sightings ORDER BY id DESC"
            ).fetchall()

        sightings_by_person: Dict[int, List[Dict[str, Any]]] = {}
        for s in sighting_rows:
            sightings_by_person.setdefault(s["missing_person_id"], []).append(dict(s))

        results: List[Dict[str, Any]] = []
        for row in rows:
            item = dict(row)
            if user_lat is not None and user_lon is not None:
                item["distance_km"] = round(
                    haversine_km(user_lat, user_lon, item["latitude"], item["longitude"]),
                    1,
                )
            else:
                item["distance_km"] = None
            item["recent_sightings"] = sightings_by_person.get(item["id"], [])[:5]
            results.append(item)
        return results

    def get_missing_person(self, person_id: int) -> Optional[Dict[str, Any]]:
        """Get a single missing person record with recent sightings."""
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM missing_persons WHERE id = ?",
                (person_id,),
            ).fetchone()
            if not row:
                return None
            sightings = conn.execute(
                "SELECT * FROM sightings WHERE missing_person_id = ? ORDER BY id DESC",
                (person_id,),
            ).fetchall()
        item = dict(row)
        item["recent_sightings"] = [dict(s) for s in sightings]
        item["sightings_count"] = len(sightings)
        return item

    def add_sighting(
        self,
        missing_person_id: int,
        user: Dict[str, Any],
        location_text: str,
        details: str,
        observed_at: Optional[str] = None,
        latitude: Optional[float] = None,
        longitude: Optional[float] = None,
    ) -> Dict[str, Any]:
        """Record a 'Widziałem / Widziałam' sighting and create a regional alert."""
        person = self.get_missing_person(missing_person_id)
        if not person:
            raise ValueError("Nie znaleziono wskazanej osoby zaginionej.")
        if not location_text.strip():
            raise ValueError("Podaj miejsce, w którym widziano osobę.")

        now = utc_now_iso()
        obs_time = observed_at.strip() if observed_at and observed_at.strip() else now
        reporter = f"{user['first_name']} {user['last_name']} (@{user['username']})"

        with self._connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO sightings (
                    missing_person_id, user_id, reporter_name, location_text,
                    latitude, longitude, observed_at, details, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    missing_person_id,
                    user["id"],
                    reporter,
                    location_text.strip(),
                    float(latitude) if latitude is not None else None,
                    float(longitude) if longitude is not None else None,
                    obs_time,
                    details.strip() or "Zgłoszenie obserwacji przez przycisk Widziałem / Widziałam.",
                    now,
                ),
            )
            sighting_id = cur.lastrowid
            alert_cur = conn.execute(
                """
                INSERT INTO alerts (
                    missing_person_id, voivodeship, city, title, message, severity, created_at
                ) VALUES (?, ?, ?, ?, ?, 'sighting', ?)
                """,
                (
                    missing_person_id,
                    person["voivodeship"],
                    person["city"],
                    f"Nowy sygnał: {person['full_name']}",
                    f"Zgłoszono obserwację w lokalizacji: {location_text.strip()}.",
                    now,
                ),
            )
            sighting_row = conn.execute(
                "SELECT * FROM sightings WHERE id = ?", (sighting_id,)
            ).fetchone()
            alert_row = conn.execute(
                "SELECT * FROM alerts WHERE id = ?", (alert_cur.lastrowid,)
            ).fetchone()

        return {
            "sighting": dict(sighting_row),
            "alert": dict(alert_row),
        }

    def list_alerts(
        self,
        voivodeship: Optional[str] = None,
        since_id: int = 0,
        limit: int = 50,
    ) -> List[Dict[str, Any]]:
        """List alerts, optionally filtered by voivodeship or strictly newer than since_id."""
        sql = """
            SELECT a.*, m.full_name, m.photo_url, m.alert_level
            FROM alerts a
            LEFT JOIN missing_persons m ON m.id = a.missing_person_id
            WHERE a.id > ?
        """
        params: List[Any] = [since_id]
        if voivodeship:
            sql += " AND (LOWER(a.voivodeship) = ? OR a.severity = 'critical')"
            params.append(voivodeship.strip().lower())
        sql += " ORDER BY a.id DESC LIMIT ?"
        params.append(limit)

        with self._connect() as conn:
            rows = conn.execute(sql, params).fetchall()
        return [dict(r) for r in rows]

    def create_alert(
        self,
        voivodeship: str,
        city: str,
        title: str,
        message: str,
        severity: str = "critical",
        missing_person_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Insert a new alert (used for testing background notifications or live dispatch)."""
        now = utc_now_iso()
        with self._connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO alerts (
                    missing_person_id, voivodeship, city, title, message, severity, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    missing_person_id,
                    voivodeship.strip().lower(),
                    city.strip(),
                    title.strip(),
                    message.strip(),
                    severity,
                    now,
                ),
            )
            row = conn.execute(
                """
                SELECT a.*, m.full_name, m.photo_url, m.alert_level
                FROM alerts a
                LEFT JOIN missing_persons m ON m.id = a.missing_person_id
                WHERE a.id = ?
                """,
                (cur.lastrowid,),
            ).fetchone()
        return dict(row)

    @staticmethod
    def _sanitize_user(row: sqlite3.Row) -> Dict[str, Any]:
        return {
            "id": row["id"],
            "first_name": row["first_name"],
            "last_name": row["last_name"],
            "username": row["username"],
            "phone": row["phone"],
            "email": row["email"],
            "voivodeship": row["voivodeship"],
            "city": row["city"],
            "latitude": row["latitude"],
            "longitude": row["longitude"],
            "notifications_enabled": bool(row["notifications_enabled"]),
            "background_sync_enabled": bool(row["background_sync_enabled"]),
            "created_at": row["created_at"],
        }

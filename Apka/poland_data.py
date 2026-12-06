"""Polish voivodeships, major cities with coordinates, and geolocation helpers."""

from __future__ import annotations

import math
from typing import Dict, List, Optional, Tuple

VOIVODESHIPS: Dict[str, List[Tuple[str, float, float]]] = {
    "dolnośląskie": [
        ("Wrocław", 51.1079, 17.0385),
        ("Wałbrzych", 50.7714, 16.2843),
        ("Legnica", 51.2070, 16.1553),
        ("Jelenia Góra", 50.9044, 15.7194),
    ],
    "kujawsko-pomorskie": [
        ("Bydgoszcz", 53.1235, 18.0084),
        ("Toruń", 53.0138, 18.5984),
        ("Włocławek", 52.6483, 19.0677),
        ("Grudziądz", 53.4837, 18.7536),
    ],
    "lubelskie": [
        ("Lublin", 51.2465, 22.5684),
        ("Zamość", 50.7231, 23.2519),
        ("Chełm", 51.1431, 23.4712),
        ("Biała Podlaska", 52.0324, 23.1165),
    ],
    "lubuskie": [
        ("Zielona Góra", 51.9356, 15.5062),
        ("Gorzów Wielkopolski", 52.7325, 15.2369),
        ("Nowa Sól", 51.8058, 15.7172),
    ],
    "łódzkie": [
        ("Łódź", 51.7592, 19.4560),
        ("Piotrków Trybunalski", 51.4052, 19.7030),
        ("Pabianice", 51.6648, 19.3547),
        ("Tomaszów Mazowiecki", 51.5313, 20.0087),
    ],
    "małopolskie": [
        ("Kraków", 50.0647, 19.9450),
        ("Tarnów", 50.0121, 20.9858),
        ("Nowy Sącz", 49.6218, 20.6970),
        ("Oświęcim", 50.0344, 19.2104),
    ],
    "mazowieckie": [
        ("Warszawa", 52.2297, 21.0122),
        ("Radom", 51.4027, 21.1471),
        ("Płock", 52.5463, 19.7065),
        ("Siedlce", 52.1676, 22.2902),
    ],
    "opolskie": [
        ("Opole", 50.6751, 17.9213),
        ("Kędzierzyn-Koźle", 50.3497, 18.2261),
        ("Nysa", 50.4738, 17.3344),
    ],
    "podkarpackie": [
        ("Rzeszów", 50.0412, 21.9991),
        ("Przemyśl", 49.7839, 22.7678),
        ("Stalowa Wola", 50.5826, 22.0536),
        ("Mielec", 50.2871, 21.4239),
    ],
    "podlaskie": [
        ("Białystok", 53.1325, 23.1688),
        ("Suwałki", 54.1115, 22.9308),
        ("Łomża", 53.1781, 22.0590),
    ],
    "pomorskie": [
        ("Gdańsk", 54.3520, 18.6466),
        ("Gdynia", 54.5189, 18.5305),
        ("Słupsk", 54.4641, 17.0285),
        ("Sopot", 54.4416, 18.5601),
    ],
    "śląskie": [
        ("Katowice", 50.2649, 19.0238),
        ("Częstochowa", 50.8118, 19.1203),
        ("Sosnowiec", 50.2863, 19.1041),
        ("Gliwice", 50.2945, 18.6714),
        ("Bielsko-Biała", 49.8224, 19.0444),
    ],
    "świętokrzyskie": [
        ("Kielce", 50.8661, 20.6286),
        ("Ostrowiec Świętokrzyski", 50.9293, 21.3853),
        ("Starachowice", 51.0372, 21.0713),
    ],
    "warmińsko-mazurskie": [
        ("Olsztyn", 53.7784, 20.4801),
        ("Elbląg", 54.1522, 19.4088),
        ("Ełk", 53.8281, 22.3647),
    ],
    "wielkopolskie": [
        ("Poznań", 52.4064, 16.9252),
        ("Kalisz", 51.7611, 18.0910),
        ("Konin", 52.2230, 18.2512),
        ("Piła", 53.1514, 16.7378),
    ],
    "zachodniopomorskie": [
        ("Szczecin", 53.4285, 14.5528),
        ("Koszalin", 54.1943, 16.1715),
        ("Świnoujście", 53.9105, 14.2471),
    ],
}


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Return great-circle distance in kilometers between two coordinates."""
    earth_radius_km = 6371.0
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    d_phi = math.radians(lat2 - lat1)
    d_lambda = math.radians(lon2 - lon1)
    a = (
        math.sin(d_phi / 2.0) ** 2
        + math.cos(phi1) * math.cos(phi2) * math.sin(d_lambda / 2.0) ** 2
    )
    return earth_radius_km * 2.0 * math.atan2(math.sqrt(a), math.sqrt(1.0 - a))


def find_nearest_location(lat: float, lon: float) -> Dict[str, object]:
    """Find nearest Polish voivodeship and city for the given GPS coordinates."""
    best: Optional[Tuple[float, str, str, float, float]] = None
    for voivodeship, cities in VOIVODESHIPS.items():
        for city, city_lat, city_lon in cities:
            dist = haversine_km(lat, lon, city_lat, city_lon)
            if best is None or dist < best[0]:
                best = (dist, voivodeship, city, city_lat, city_lon)
    assert best is not None
    return {
        "voivodeship": best[1],
        "city": best[2],
        "distance_km": round(best[0], 1),
        "city_lat": best[3],
        "city_lon": best[4],
    }


def get_city_coordinates(voivodeship: str, city: str) -> Optional[Tuple[float, float]]:
    """Lookup coordinates for a known voivodeship/city pair (case-insensitive)."""
    v_norm = voivodeship.strip().lower()
    c_norm = city.strip().lower()
    for known_city, lat, lon in VOIVODESHIPS.get(v_norm, []):
        if known_city.lower() == c_norm:
            return (lat, lon)
    # Fallback: search all cities by name
    for cities in VOIVODESHIPS.values():
        for known_city, lat, lon in cities:
            if known_city.lower() == c_norm:
                return (lat, lon)
    return None


def list_regions_payload() -> Dict[str, List[str]]:
    """Return mapping of voivodeship -> list of city names."""
    return {
        voivodeship: [city for city, _, _ in cities]
        for voivodeship, cities in VOIVODESHIPS.items()
    }

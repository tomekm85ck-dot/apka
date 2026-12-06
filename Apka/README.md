# Zaginieni — aplikacja o osobach zaginionych z alertami w tle

Aplikacja webowa / PWA (**Progressive Web App**) z backendem w Pythonie 3.12 (bez zewnętrznych zależności) oraz bazą SQLite.

## Uruchomienie aplikacji

```powershell
python server.py
```

Po uruchomieniu otwórz w przeglądarce adres:

`http://127.0.0.1:8080`

(Możesz zmienić port zmienną środowiskową `PORT`, np. `$env:PORT="8090"; python server.py`).

## Funkcje aplikacji

- **Rejestracja i logowanie**: imię, nazwisko, nazwa użytkownika, numer telefonu, adres e-mail, województwo, miasto oraz hasło (hashowane PBKDF2-HMAC-SHA256).
- **Lista osób zaginionych**: zdjęcie (portret), szczegółowy opis (wiek, wzrost, rysopis, ubiór, okoliczności, numer sprawy), przycisk **Widziałem / Widziałam** oraz przycisk numeru alarmowego **112**.
- **Alerty i powiadomienia w tle**: strumień zdarzeń na żywo (SSE) + Service Worker (`static/sw.js`) z okresowym sprawdzaniem alertów i powiadomieniami przeglądarki / systemu (możliwość instalacji jako aplikacja PWA).
- **Lokalizacja GPS i profil użytkownika**: wykrywanie bieżącej lokalizacji GPS i dopasowanie najbliższego miasta oraz województwa, zmiana województwa i miasta, wylogowanie oraz trwałe usunięcie konta.

## Testy automatyczne

```powershell
python -m unittest discover -s tests -v
```

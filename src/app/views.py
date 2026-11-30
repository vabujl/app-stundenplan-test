"""Raumsuche (HKA-121): freie Räume eines Gebäudes für einen Zeitraum und die Belegung eines Raums an einem Tag.

Daten nur über ``portal.adapters.raumzeit`` (Beschreibung: ``platform_sdk/adapters/raumzeit/README.md``). Nichts wird
gespeichert; jede Anfrage holt die Daten neu.
"""

import re
from datetime import date
from pathlib import Path

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates

from platform_sdk import AdapterError, Portal, User
from platform_sdk.adapters import transport
from platform_sdk.adapters.raumzeit import errors

templates = Jinja2Templates(directory=Path(__file__).parent / "templates")  # autoescape ist an

# Eingaben wie in platform_sdk/adapters/raumzeit/README.md („Formate der Eingaben“)
BUILDING = re.compile(r"[A-Za-z]{1,4}")
ROOM = re.compile(r"[A-Za-z]{1,4}-[A-Za-z0-9.]{1,10}")
TIME = re.compile(r"([01][0-9]|2[0-3]):[0-5][0-9]")

# Alle Texte der Seite auf Deutsch und Englisch (Regel R-UI-7); portal.language(request) nennt die Sprache der Person.
TEXTS = {
    "de": {
        "title": "Raumsuche",
        "lead": "Finden Sie freie Räume in einem Gebäude und sehen Sie, wann ein Raum belegt ist.",
        "building": "Gebäude",
        "building_hint": "Kürzel aus dem Raumnamen, zum Beispiel E für E-103 oder LI für LI-U16.",
        "day": "Tag",
        "from": "Von",
        "to": "Bis",
        "required": "(Pflichtfeld)",
        "search": "Freie Räume suchen",
        "check": "Bitte prüfen Sie Ihre Eingaben",
        "building_invalid": "Bitte geben Sie ein Gebäude mit 1 bis 4 Buchstaben ein, zum Beispiel E.",
        "day_invalid": "Bitte wählen Sie einen Tag.",
        "time_invalid": "Bitte geben Sie eine Uhrzeit wie 10:00 ein.",
        "period_invalid": "Der Beginn muss vor dem Ende liegen. Bitte ändern Sie die Uhrzeiten.",
        "free_title": "Freie Räume in Gebäude {gebaeude} am {datum}, {von} bis {bis} Uhr",
        "free_none": "In diesem Zeitraum ist kein Raum frei. Bitte wählen Sie eine andere Zeit oder ein anderes "
        "Gebäude.",
        "room": "Raum",
        "name": "Bezeichnung",
        "kind": "Art",
        "seats": "Plätze",
        "unknown": "unbekannt",
        "bookings_link": "Belegung des Tages",
        "bookings_title": "Belegung von {raum} am {datum}",
        "bookings_none": "An diesem Tag ist der Raum nicht belegt.",
        "start": "Beginn",
        "end": "Ende",
        "event": "Veranstaltung",
        "back": "Zurück zur Suche",
        "building_not_found": "Im Gebäude {gebaeude} gibt es keine Räume. Bitte prüfen Sie das Kürzel.",
        "room_not_found": "Den Raum {raum} gibt es nicht. Bitte wählen Sie einen Raum aus der Suche.",
        "not_released": "Der Belegungsplan ist in Raumzeit noch nicht freigegeben. Bitte versuchen Sie es später "
        "erneut oder wählen Sie ein anderes Gebäude.",
        "unavailable": "Raumzeit ist gerade nicht erreichbar. Bitte versuchen Sie es später erneut.",
        "app_error": "In dieser Anwendung ist ein Fehler aufgetreten. Wenn das wieder passiert, nennen Sie bitte "
        "die Vorgangsnummer.",
        "request_id": "Vorgangsnummer",
    },
    "en": {
        "title": "Room finder",
        "lead": "Find free rooms in a building and see when a room is booked.",
        "building": "Building",
        "building_hint": "Code from the room name, for example E for E-103 or LI for LI-U16.",
        "day": "Day",
        "from": "From",
        "to": "To",
        "required": "(required)",
        "search": "Find free rooms",
        "check": "Please check your entries",
        "building_invalid": "Please enter a building with 1 to 4 letters, for example E.",
        "day_invalid": "Please choose a day.",
        "time_invalid": "Please enter a time like 10:00.",
        "period_invalid": "The start must be before the end. Please change the times.",
        "free_title": "Free rooms in building {gebaeude} on {datum}, {von} to {bis}",
        "free_none": "No room is free at this time. Please choose another time or another building.",
        "room": "Room",
        "name": "Name",
        "kind": "Type",
        "seats": "Seats",
        "unknown": "unknown",
        "bookings_link": "Bookings of the day",
        "bookings_title": "Bookings of {raum} on {datum}",
        "bookings_none": "The room is not booked on this day.",
        "start": "Start",
        "end": "End",
        "event": "Event",
        "back": "Back to the search",
        "building_not_found": "There are no rooms in building {gebaeude}. Please check the code.",
        "room_not_found": "Room {raum} does not exist. Please choose a room from the search.",
        "not_released": "The timetable has not been released in Raumzeit yet. Please try again later or choose "
        "another building.",
        "unavailable": "Raumzeit cannot be reached right now. Please try again later.",
        "app_error": "An error occurred in this app. If it happens again, please give the reference number.",
        "request_id": "Reference number",
    },
}


def format_day(iso: str, language: str) -> str:
    """``"2026-11-30"`` → ``"30.11.2026"`` (Deutsch) bzw. ``"30/11/2026"`` (Englisch)."""
    day = date.fromisoformat(iso)
    return day.strftime("%d.%m.%Y" if language == "de" else "%d/%m/%Y")


def problem_for(err: AdapterError, tx: dict[str, str], **values: str) -> dict[str, object]:
    """Eigener Text je ``type`` (Fehler-Tabelle in der README von Raumzeit, Regel R-SCHN-3)."""
    if err.type == errors.NOT_FOUND:
        text = tx["room_not_found" if "raum" in values else "building_not_found"].format(**values)
    elif err.type == errors.NOT_RELEASED:
        text = tx["not_released"]
    elif err.type == errors.INVALID:
        text = tx["period_invalid"]
    elif transport.category(err) == "technical":
        text = tx["unavailable"]
    else:  # Aufruf-Fehler wie scope-not-granted: Fehler in der App
        text = tx["app_error"]
    return {"text": text, "request_id": err.request_id}


def problem_status(err: AdapterError) -> int:
    category = transport.category(err)
    if category == "domain":
        return err.status
    return 503 if category == "technical" else 500


def check_search(params: dict[str, str], tx: dict[str, str]) -> tuple[dict[str, str], date | None]:
    """Eingaben der Suche prüfen; Fehler je Feld (Id des Felds → Text)."""
    problems: dict[str, str] = {}
    if not BUILDING.fullmatch(params["gebaeude"]):
        problems["gebaeude"] = tx["building_invalid"]
    try:
        day = date.fromisoformat(params["datum"])
    except ValueError:
        day = None
        problems["datum"] = tx["day_invalid"]
    for field in ("von", "bis"):
        if not TIME.fullmatch(params[field]):
            problems[field] = tx["time_invalid"]
    if "von" not in problems and "bis" not in problems and params["von"] >= params["bis"]:
        problems["bis"] = tx["period_invalid"]
    return problems, day


def build_router(portal: Portal) -> APIRouter:
    router = portal.router()

    async def page(request: Request, user: User, template: str, status: int = 200, **context) -> HTMLResponse:
        language = portal.language(request)
        tx = TEXTS[language]
        body = templates.get_template(template).render(
            tx=tx, url=portal.url, day=lambda iso: format_day(iso, language), **context
        )
        html = await portal.layout(title=tx["title"], body=body, current=portal.url("/"), user=user)
        return HTMLResponse(html, status_code=status)

    @router.get("/", response_class=HTMLResponse)
    async def search(
        request: Request,
        user: User = Depends(portal.user),
        gebaeude: str = "",
        datum: str = "",
        von: str = "",
        bis: str = "",
    ) -> HTMLResponse:
        tx = TEXTS[portal.language(request)]
        params = {
            "gebaeude": gebaeude.strip().upper(),
            "datum": datum or date.today().isoformat(),
            "von": von or "10:00",
            "bis": bis or "12:00",
        }
        if not gebaeude and not datum and not von and not bis:  # erster Aufruf: nur das Formular
            return await page(request, user, "suche.html", params=params, problems={})
        problems, day = check_search(params, tx)
        if problems:
            return await page(request, user, "suche.html", 400, params=params, problems=problems)
        try:
            free = await portal.adapters.raumzeit.free_rooms(params["gebaeude"], day, params["von"], params["bis"])
        except AdapterError as err:
            return await page(
                request,
                user,
                "suche.html",
                problem_status(err),
                params=params,
                problems={},
                problem=problem_for(err, tx, gebaeude=params["gebaeude"]),
            )
        return await page(request, user, "suche.html", params=params, problems={}, result=free)

    @router.get("/raum/{raum}", response_class=HTMLResponse)
    async def bookings(request: Request, raum: str, user: User = Depends(portal.user), datum: str = "") -> HTMLResponse:
        tx = TEXTS[portal.language(request)]
        try:
            day = date.fromisoformat(datum) if datum else date.today()
        except ValueError:
            day = date.today()
        if not ROOM.fullmatch(raum):
            problem = {"text": tx["room_not_found"].format(raum=raum), "request_id": None}
            return await page(request, user, "belegung.html", 404, raum=raum, datum=day.isoformat(), problem=problem)
        try:
            plan = await portal.adapters.raumzeit.bookings(raum, day)
        except AdapterError as err:
            return await page(
                request,
                user,
                "belegung.html",
                problem_status(err),
                raum=raum,
                datum=day.isoformat(),
                problem=problem_for(err, tx, raum=raum),
            )
        return await page(request, user, "belegung.html", raum=raum, datum=day.isoformat(), plan=plan)

    return router

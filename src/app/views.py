"""Stundenplan (HKA-121): Wochenpläne aus Raumzeit, aufgebaut wie die Seite „Stundenpläne“ von Raumzeit.

Auswahl Fakultät → Studiengang → Fachsemester, Wochennavigation (4 Wochen zurück, Vorwoche, diese Woche, nächste
Woche, 4 Wochen vor) und das Wochenraster Montag bis Freitag. Ein Klick auf einen Raum zeigt dessen Wochenplan.
Daten nur über ``portal.adapters.raumzeit`` (``platform_sdk/adapters/raumzeit/README.md``); nichts wird gespeichert.
"""

from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path
from urllib.parse import urlencode

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates

from platform_sdk import AdapterError, Portal, User
from platform_sdk.adapters import transport
from platform_sdk.adapters.raumzeit import errors
from platform_sdk.adapters.raumzeit.models import Day, WeekPlan

templates = Jinja2Templates(directory=Path(__file__).parent / "templates")  # autoescape ist an

# Raster wie Raumzeit: 08 bis 20 Uhr in Schritten von 15 Minuten (Klassen z-a…/z-e… in app.css)
FIRST_HOUR, LAST_HOUR, STEP = 8, 20, 15
SLOTS = (LAST_HOUR - FIRST_HOUR) * 60 // STEP
MAX_LANES = 4  # nebeneinander liegende Termine an einem Tag (Klassen spuren-1…4, spur-1…4)

# Alle Texte der Seite auf Deutsch und Englisch (Regel R-UI-7); portal.language(request) nennt die Sprache der Person.
TEXTS = {
    "de": {
        "title": "Stundenplan",
        "lead": "Stundenpläne aus Raumzeit: Wählen Sie Fakultät, Studiengang und Fachsemester.",
        "faculty": "Fakultät",
        "faculty_all": "Alle Fakultäten",
        "course": "Studiengang",
        "course_choose": "Bitte wählen",
        "semester": "Fachsemester",
        "date": "Datum",
        "show": "Anzeigen",
        "week_nav": "Woche wählen",
        "back4": "4 Wochen zurück",
        "back1": "Vorige Woche",
        "today": "Diese Woche",
        "nav_symbols": {"back4": "«", "back1": "‹", "today": "⌖", "next1": "›", "next4": "»"},
        "next1": "Nächste Woche",
        "next4": "4 Wochen vor",
        "plan_semester": "Stundenplan {name}, Woche vom {montag}",
        "plan_room": "Raum {name}, Woche vom {montag}",
        "hour": "{h} Uhr",
        "no_entries": "Keine Termine",
        "rooms": "Raum",
        "room_link": "Wochenplan von Raum {raum}",
        "back": "Zurück zum Stundenplan",
        "weekdays": ["Mo.", "Di.", "Mi.", "Do.", "Fr."],
        "weekdays_long": ["Montag", "Dienstag", "Mittwoch", "Donnerstag", "Freitag"],
        "not_found_semester": "Das Fachsemester {name} gibt es in Raumzeit nicht. Bitte wählen Sie ein anderes.",
        "not_found_course": "Den Studiengang {name} gibt es in Raumzeit nicht. Bitte wählen Sie einen anderen.",
        "not_found_room": "Den Raum {name} gibt es in Raumzeit nicht. Bitte wählen Sie einen Raum aus einem Plan.",
        "not_released": "Der Stundenplan ist in Raumzeit noch nicht freigegeben. Bitte versuchen Sie es später erneut.",
        "unavailable": "Raumzeit ist gerade nicht erreichbar. Bitte versuchen Sie es später erneut.",
        "app_error": "In dieser Anwendung ist ein Fehler aufgetreten. Wenn das wieder passiert, nennen Sie bitte "
        "die Vorgangsnummer.",
        "request_id": "Vorgangsnummer",
    },
    "en": {
        "title": "Timetable",
        "lead": "Timetables from Raumzeit: choose faculty, course of study and semester group.",
        "faculty": "Faculty",
        "faculty_all": "All faculties",
        "course": "Course of study",
        "course_choose": "Please choose",
        "semester": "Semester group",
        "date": "Date",
        "show": "Show",
        "week_nav": "Choose week",
        "back4": "4 weeks back",
        "back1": "Previous week",
        "today": "This week",
        "nav_symbols": {"back4": "«", "back1": "‹", "today": "⌖", "next1": "›", "next4": "»"},
        "next1": "Next week",
        "next4": "4 weeks ahead",
        "plan_semester": "Timetable {name}, week of {montag}",
        "plan_room": "Room {name}, week of {montag}",
        "hour": "{h}:00",
        "no_entries": "No events",
        "rooms": "Room",
        "room_link": "Weekly plan of room {raum}",
        "back": "Back to the timetable",
        "weekdays": ["Mon", "Tue", "Wed", "Thu", "Fri"],
        "weekdays_long": ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday"],
        "not_found_semester": "Semester group {name} does not exist in Raumzeit. Please choose another one.",
        "not_found_course": "Course of study {name} does not exist in Raumzeit. Please choose another one.",
        "not_found_room": "Room {name} does not exist in Raumzeit. Please choose a room from a timetable.",
        "not_released": "The timetable has not been released in Raumzeit yet. Please try again later.",
        "unavailable": "Raumzeit cannot be reached right now. Please try again later.",
        "app_error": "An error occurred in this app. If it happens again, please give the reference number.",
        "request_id": "Reference number",
    },
}


@dataclass(frozen=True)
class Block:
    """Ein Termin im Raster: Zeile von/bis (Raster-Linien), Spur bei Überschneidung."""

    beginn: str
    ende: str
    veranstaltung: str
    kuerzel: str | None
    raeume: list[str]
    start_line: int
    end_line: int
    lane: int


@dataclass(frozen=True)
class Column:
    datum: date
    blocks: list[Block]
    lanes: int

    @property
    def today(self) -> bool:
        return self.datum == date.today()


def _line(clock: str) -> int:
    """``"10:15"`` → Raster-Linie (1 = 08:00), begrenzt auf das Raster."""
    hours, minutes = map(int, clock.split(":"))
    slot = round(((hours - FIRST_HOUR) * 60 + minutes) / STEP)
    return min(max(slot, 0), SLOTS) + 1


def column(day: Day) -> Column:
    """Termine eines Tages auf Spuren verteilen (wie Raumzeit: sich überschneidende Termine nebeneinander)."""
    lane_ends: list[int] = []
    blocks = []
    for entry in day.termine:
        start, end = _line(entry.beginn), max(_line(entry.ende), _line(entry.beginn) + 1)
        lane = next((i for i, last in enumerate(lane_ends) if last <= start), len(lane_ends))
        if lane == len(lane_ends):
            lane_ends.append(end)
        else:
            lane_ends[lane] = end
        blocks.append(
            Block(
                entry.beginn,
                entry.ende,
                entry.veranstaltung,
                entry.kuerzel,
                list(entry.raeume),
                start,
                end,
                min(lane, MAX_LANES - 1) + 1,
            )
        )
    return Column(date.fromisoformat(day.datum), blocks, min(max(len(lane_ends), 1), MAX_LANES))


def format_day(day: date, language: str) -> str:
    return day.strftime("%d.%m.%Y" if language == "de" else "%d/%m/%Y")


def problem_for(err: AdapterError, tx: dict, key: str, name: str) -> dict[str, object]:
    """Eigener Text je ``type`` (Fehler-Tabelle in der README von Raumzeit, Regel R-SCHN-3)."""
    if err.type == errors.NOT_FOUND:
        text = tx[key].format(name=name)
    elif err.type == errors.NOT_RELEASED:
        text = tx["not_released"]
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


def parse_day(value: str) -> date | None:
    try:
        return date.fromisoformat(value) if value else None
    except ValueError:
        return None


def build_router(portal: Portal) -> APIRouter:
    router = portal.router()

    async def page(request: Request, user: User, template: str, status: int = 200, **context) -> HTMLResponse:
        language = portal.language(request)
        tx = TEXTS[language]
        plan: WeekPlan | None = context.get("plan")
        extra = {}
        if plan is not None:
            extra = {
                "columns": [column(day) for day in plan.tage],
                "montag_text": format_day(date.fromisoformat(plan.montag), language),
            }
        body = templates.get_template(template).render(
            tx=tx, url=portal.url, hours=range(FIRST_HOUR, LAST_HOUR), **extra, **context
        )
        html = await portal.layout(title=tx["title"], body=body, current=portal.url("/"), user=user)
        return HTMLResponse(html, status_code=status)

    def week_links(path: str, params: dict[str, str], monday: date) -> list[tuple[str, str]]:
        """Wochennavigation wie Raumzeit: (Schlüssel des Texts, Adresse)."""

        def link(day: date | None) -> str:
            query = {k: v for k, v in params.items() if v} | ({"datum": day.isoformat()} if day else {})
            return portal.url(path) + ("?" + urlencode(query) if query else "")

        return [
            ("back4", link(monday - timedelta(weeks=4))),
            ("back1", link(monday - timedelta(weeks=1))),
            ("today", link(None)),
            ("next1", link(monday + timedelta(weeks=1))),
            ("next4", link(monday + timedelta(weeks=4))),
        ]

    @router.get("/", response_class=HTMLResponse)
    async def timetable(
        request: Request,
        user: User = Depends(portal.user),
        fakultaet: str = "",
        studiengang: str = "",
        fachsemester: str = "",
        datum: str = "",
    ) -> HTMLResponse:
        """Wie Raumzeit: immer ein Plan. Passt eine Wahl nicht (z. B. nach Wechsel der Fakultät), gilt die erste."""
        tx = TEXTS[portal.language(request)]
        day = parse_day(datum)
        context: dict = {"faculties": [], "courses": [], "semesters": [], "datum": (day or date.today()).isoformat()}
        try:
            overview = await portal.adapters.raumzeit.courses()
            context["faculties"] = overview.fakultaeten
            codes = [f.kuerzel for f in overview.fakultaeten]
            course_faculty = {c.kuerzel: c.fakultaet for c in overview.studiengaenge}
            if fakultaet not in codes:
                fakultaet = course_faculty.get(studiengang) or (codes[0] if codes else "")
            context["courses"] = [c for c in overview.studiengaenge if c.fakultaet == fakultaet]
            if studiengang not in {c.kuerzel for c in context["courses"]}:
                studiengang = context["courses"][0].kuerzel if context["courses"] else ""
            context["choice"] = {"fakultaet": fakultaet, "studiengang": studiengang, "fachsemester": ""}
            if not studiengang:
                return await page(request, user, "plan.html", **context)
            context["semesters"] = (await portal.adapters.raumzeit.course_semesters(studiengang)).fachsemester
            if fachsemester not in context["semesters"]:
                fachsemester = context["semesters"][0] if context["semesters"] else ""
            context["choice"]["fachsemester"] = fachsemester
            if not fachsemester:
                return await page(request, user, "plan.html", **context)
            plan = await portal.adapters.raumzeit.semester_plan(fachsemester, day)
        except AdapterError as err:
            context.setdefault("choice", {"fakultaet": fakultaet, "studiengang": studiengang, "fachsemester": ""})
            name = fachsemester or studiengang
            key = "not_found_semester" if fachsemester else "not_found_course"
            return await page(
                request, user, "plan.html", problem_status(err), problem=problem_for(err, tx, key, name), **context
            )
        params = {"fakultaet": fakultaet, "studiengang": studiengang, "fachsemester": fachsemester}
        nav = week_links("/", params, date.fromisoformat(plan.montag))
        return await page(request, user, "plan.html", plan=plan, nav=nav, heading=tx["plan_semester"], **context)

    @router.get("/raum/{raum}", response_class=HTMLResponse)
    async def room(request: Request, raum: str, user: User = Depends(portal.user), datum: str = "") -> HTMLResponse:
        tx = TEXTS[portal.language(request)]
        try:
            plan = await portal.adapters.raumzeit.room_plan(raum, parse_day(datum))
        except ValueError:  # Raumname im falschen Format: wie unbekannt, ohne Aufruf
            problem = {"text": tx["not_found_room"].format(name=raum), "request_id": None}
            return await page(request, user, "raum.html", 404, raum=raum, problem=problem, datum=datum)
        except AdapterError as err:
            return await page(
                request,
                user,
                "raum.html",
                problem_status(err),
                raum=raum,
                datum=datum,
                problem=problem_for(err, tx, "not_found_room", raum),
            )
        nav = week_links(f"/raum/{raum}", {}, date.fromisoformat(plan.montag))
        return await page(
            request, user, "raum.html", raum=raum, plan=plan, nav=nav, heading=tx["plan_room"], datum=plan.montag
        )

    return router

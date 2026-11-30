"""Stundenplan (HKA-121): Auswahl wie Raumzeit, Wochenplan je Fachsemester und Raum, Fehlertexte je type."""

import json
import re
from pathlib import Path

from platform_sdk.adapters import transport

PLAN = {"fakultaet": "IWI", "studiengang": "INFB", "fachsemester": "INFB.1.A", "datum": "2026-12-02"}


def rows(html: str) -> list[str]:
    """Termine im Raster: Zeit und Veranstaltung."""
    return [
        f"{z} {n}"
        for z, n in re.findall(r'termin__zeit">([^<]+)</span>\s*<strong class="termin__name">([^<]+)</strong>', html)
    ]


def test_manifest_nennt_genau_raumzeit_read():
    manifest = json.loads((Path(__file__).parents[1] / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["adapters"] == ["raumzeit:read"]


def test_sofort_ein_plan_wie_raumzeit(client, as_student):
    """Ohne Wahl: erste Fakultät, erster Studiengang, erstes Fachsemester, diese Woche."""
    html = client.get("/", headers=as_student).text
    assert '<option value="IWI" selected>Informatik und Wirtschaftsinformatik</option>' in html
    assert '<option value="INFB" selected>Informatik (B)</option>' in html
    assert '<option value="INFB.1.A" selected>INFB.1.A</option>' in html
    assert "Maschinenbau (B)" not in html  # nur Studiengänge der gewählten Fakultät
    assert rows(html)  # Plan der Woche vom 30.11.2026 (heute laut Fake: 02.12.2026)


def test_wechsel_der_fakultaet_nimmt_ersten_studiengang(client, as_student):
    params = {"fakultaet": "MMT", "studiengang": "INFB", "fachsemester": "INFB.1.A", "datum": "2026-11-30"}
    html = client.get("/", params=params, headers=as_student).text
    assert '<option value="MABB" selected>Maschinenbau (B)</option>' in html
    assert '<option value="MABB.1" selected>MABB.1</option>' in html


def test_wechsel_des_studiengangs_nimmt_erstes_fachsemester(client, as_student):
    params = {"fakultaet": "IWI", "studiengang": "WIIB", "fachsemester": "INFB.1.A", "datum": "2026-11-30"}
    html = client.get("/", params=params, headers=as_student).text
    assert '<option value="WIIB.1.A" selected>WIIB.1.A</option>' in html
    assert "Betriebswirtschaft (Beispiel)" in html


def test_auswahl_laedt_sofort_neu(client, as_student):
    html = client.get("/", headers=as_student).text
    assert html.count("data-sofort") == 4 and 'src="/static/app.js"' in html


def test_wochenplan_eines_fachsemesters(client, as_student):
    response = client.get("/", params=PLAN, headers=as_student)
    assert response.status_code == 200
    html = response.text
    assert "Stundenplan INFB.1.A, Woche vom 30.11.2026" in html  # Überschrift für Screenreader
    assert rows(html) == [
        "08:00–09:30 Grundlagen der Programmierung",
        "11:30–13:00 Mathematik für Testzwecke",
        "10:00–11:30 Algorithmen (Beispiel)",
    ]
    assert "Mo., 30.11." in html and "Fr., 04.12." in html
    assert 'href="/raum/E-101?datum=2026-11-30"' in html
    # 08:00–09:30 im Raster: Zeile 1 bis 7 (15 Minuten je Zeile)
    assert "termin z-a1 z-e7 spur-1" in html


def test_wochennavigation_wie_raumzeit(client, as_student):
    html = client.get("/", params=PLAN, headers=as_student).text
    for label, datum in (
        ("4 Wochen zurück", "2026-11-02"),
        ("Vorige Woche", "2026-11-23"),
        ("Nächste Woche", "2026-12-07"),
        ("4 Wochen vor", "2026-12-28"),
    ):
        assert re.search(rf'datum={datum}" title="{label}"', html), label
    assert '"/?fakultaet=IWI&amp;studiengang=INFB&amp;fachsemester=INFB.1.A" title="Diese Woche"' in html
    assert '<input id="datum" name="datum" type="date" value="2026-12-02" data-sofort>' in html


def test_heutiger_tag_hervorgehoben(client, as_student, monkeypatch):
    import app.views as views

    class Heute(views.date):
        @classmethod
        def today(cls):
            return cls(2026, 12, 2)

    monkeypatch.setattr(views, "date", Heute)
    html = client.get("/", params=PLAN, headers=as_student).text
    assert html.count("tag--heute") == 1 and 'tag tag--heute" aria-labelledby="tag-3"' in html


def test_wochenplan_eines_raums(client, as_student):
    response = client.get("/raum/E-102", params={"datum": "2026-11-30"}, headers=as_student)
    assert response.status_code == 200
    assert "<h2>Raum E-102, Woche vom 30.11.2026</h2>" in response.text  # sichtbar: sonst fehlt der Raumname
    assert rows(response.text) == [
        "08:00–09:30 Betriebswirtschaft (Beispiel)",
        "13:00–14:00 Sprechstunde",
        "08:00–09:30 Statistik (Beispiel)",
    ]


def test_ueberschneidung_nebeneinander(client, as_student, raumzeit):
    raumzeit.daten["termine"].append(
        {
            "wochentag": 0,
            "beginn": "08:30",
            "ende": "10:00",
            "veranstaltung": "Parallel",
            "kuerzel": "P1",
            "raeume": ["E-103"],
            "fachsemester": ["INFB.1.A"],
        }
    )
    html = client.get("/", params=PLAN, headers=as_student).text
    assert "tag__raster spuren-2" in html and "termin z-a3 z-e9 spur-2" in html


def test_englisch(client, as_student):
    html = client.get("/", params=PLAN, headers={**as_student, "Accept-Language": "en"}).text
    assert "Timetable INFB.1.A, week of 30/11/2026" in html and "Next week" in html


# --- AK4: verständliche Fehlermeldung -----------------------------------------------------------------------


def test_raum_unbekannt(client, as_student):
    response = client.get("/raum/X-999", headers=as_student)
    assert response.status_code == 404
    assert "Den Raum X-999 gibt es in Raumzeit nicht." in response.text


def test_raumname_im_falschen_format_wird_nicht_gesendet(client, as_student, raumzeit):
    response = client.get("/raum/foo", headers=as_student)
    assert response.status_code == 404 and "Den Raum foo gibt es in Raumzeit nicht." in response.text
    assert raumzeit.calls == []


def test_plan_nicht_freigegeben(client, as_student):
    response = client.get("/", params={"studiengang": "MABB", "fachsemester": "MABB.1"}, headers=as_student)
    assert response.status_code == 423
    assert "Der Stundenplan ist in Raumzeit noch nicht freigegeben." in response.text
    assert client.get("/raum/M-U11", headers=as_student).status_code == 423


def test_raumzeit_nicht_erreichbar(client, as_student, raumzeit):
    raumzeit.fail = (503, transport.BACKEND_UNAVAILABLE)
    response = client.get("/", headers=as_student)
    assert response.status_code == 503 and "Raumzeit ist gerade nicht erreichbar." in response.text


# --- AK5: ohne raumzeit:read im Manifest ---------------------------------------------------------------------


def test_ohne_recht_scope_not_granted(client, as_student, raumzeit):
    raumzeit.fail = (403, transport.SCOPE_NOT_GRANTED)
    response = client.get("/", params=PLAN, headers=as_student)
    assert response.status_code == 500 and "In dieser Anwendung ist ein Fehler aufgetreten." in response.text


def test_texte_ohne_englische_standardwoerter():
    from app.views import TEXTS

    for text in TEXTS["de"].values():
        if isinstance(text, str):
            assert not any(word in text for word in ("Submit", "Cancel", "Loading"))

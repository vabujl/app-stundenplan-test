"""Raumsuche (HKA-121): freie Räume, Belegung, Fehlertexte je type, eigene Prüfung der Eingaben."""

import json
from pathlib import Path

import pytest

from app.main import portal
from platform_sdk.adapters import transport
from platform_sdk.adapters.raumzeit.testing import FakeRaumzeit

MONTAG = "2026-11-30"
SUCHE = {"gebaeude": "E", "datum": MONTAG, "von": "10:00", "bis": "12:00"}


@pytest.fixture
def raumzeit():
    fake = FakeRaumzeit().install(portal)  # Testdaten aus platform_sdk/adapters/raumzeit/fixtures/testdaten.json
    yield fake
    fake.uninstall()


def test_manifest_nennt_genau_raumzeit_read():
    manifest = json.loads((Path(__file__).parents[1] / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["adapters"] == ["raumzeit:read"]


def test_erster_aufruf_zeigt_nur_das_formular(client, as_student, raumzeit):
    response = client.get("/", headers=as_student)
    assert response.status_code == 200
    assert "Freie Räume suchen" in response.text and "(Pflichtfeld)" in response.text
    assert raumzeit.calls == []


def test_freie_raeume_mit_link_zur_belegung(client, as_student, raumzeit):
    response = client.get("/", params=SUCHE, headers=as_student)
    assert response.status_code == 200
    html = response.text
    assert "Freie Räume in Gebäude E am 30.11.2026, 10:00 bis 12:00 Uhr" in html
    rows = [line.strip() for line in html.splitlines() if '<th scope="row">' in line]
    assert rows == ['<th scope="row">E-102</th>']  # E-101, E-103 und E-201 sind in diesem Zeitraum belegt
    assert "Hörsaal E-102" in html
    assert 'href="/raum/E-102?datum=2026-11-30"' in html


def test_kein_raum_frei(client, as_student, raumzeit):
    response = client.get("/", params={**SUCHE, "gebaeude": "LI", "datum": "2026-12-03"}, headers=as_student)
    assert "In diesem Zeitraum ist kein Raum frei." in response.text


def test_belegung_des_tages(client, as_student, raumzeit):
    response = client.get("/raum/E-102", params={"datum": "2026-12-01"}, headers=as_student)
    assert response.status_code == 200
    assert "Belegung von E-102 am 01.12.2026" in response.text
    assert "Betriebswirtschaft (Beispiel)" in response.text and "Sprechstunde" in response.text


def test_belegung_leer(client, as_student, raumzeit):
    response = client.get("/raum/E-102", params={"datum": MONTAG}, headers=as_student)
    assert "An diesem Tag ist der Raum nicht belegt." in response.text


def test_englisch(client, as_student, raumzeit):
    headers = {**as_student, "Accept-Language": "en"}
    html = client.get("/", params=SUCHE, headers=headers).text
    assert "Free rooms in building E on 30/11/2026, 10:00 to 12:00" in html
    assert "Bookings of the day" in html


# --- AK4: verständliche Fehlermeldung auf Deutsch und Englisch -----------------------------------------------


def test_unbekannter_raum(client, as_student, raumzeit):
    response = client.get("/raum/X-999", params={"datum": MONTAG}, headers=as_student)
    assert response.status_code == 404
    assert "Den Raum X-999 gibt es nicht." in response.text
    en = client.get("/raum/X-999", params={"datum": MONTAG}, headers={**as_student, "Accept-Language": "en"})
    assert "Room X-999 does not exist." in en.text


def test_raumname_im_falschen_format_wird_nicht_gesendet(client, as_student, raumzeit):
    response = client.get("/raum/foo", headers=as_student)
    assert response.status_code == 404
    assert "Den Raum foo gibt es nicht." in response.text
    assert raumzeit.calls == []


def test_plan_nicht_freigegeben(client, as_student, raumzeit):
    response = client.get("/raum/M-U11", params={"datum": MONTAG}, headers=as_student)
    assert response.status_code == 423
    assert "noch nicht freigegeben" in response.text
    en = client.get("/", params={**SUCHE, "gebaeude": "M"}, headers={**as_student, "Accept-Language": "en"})
    assert en.status_code == 423 and "has not been released" in en.text


def test_unbekanntes_gebaeude(client, as_student, raumzeit):
    response = client.get("/", params={**SUCHE, "gebaeude": "Q"}, headers=as_student)
    assert response.status_code == 404
    assert "Im Gebäude Q gibt es keine Räume." in response.text


def test_raumzeit_nicht_erreichbar_mit_vorgangsnummer(client, as_student, raumzeit):
    raumzeit.fail = (503, transport.BACKEND_UNAVAILABLE)
    response = client.get("/", params=SUCHE, headers=as_student)
    assert response.status_code == 503
    assert "Raumzeit ist gerade nicht erreichbar." in response.text


# --- AK5: ohne raumzeit:read im Manifest ---------------------------------------------------------------------


def test_ohne_recht_scope_not_granted(client, as_student, raumzeit):
    raumzeit.fail = (403, transport.SCOPE_NOT_GRANTED)
    response = client.get("/", params=SUCHE, headers=as_student)
    assert response.status_code == 500
    assert "In dieser Anwendung ist ein Fehler aufgetreten." in response.text


# --- Eingaben selbst prüfen (keine 422 von FastAPI) ----------------------------------------------------------


@pytest.mark.parametrize(
    ("params", "text"),
    [
        ({**SUCHE, "gebaeude": "E1"}, "Bitte geben Sie ein Gebäude mit 1 bis 4 Buchstaben ein"),
        ({**SUCHE, "datum": "30.11.2026"}, "Bitte wählen Sie einen Tag."),
        ({**SUCHE, "von": "25:00"}, "Bitte geben Sie eine Uhrzeit wie 10:00 ein."),
        ({**SUCHE, "von": "12:00", "bis": "10:00"}, "Der Beginn muss vor dem Ende liegen."),
    ],
)
def test_falsche_eingaben(client, as_student, raumzeit, params, text):
    response = client.get("/", params=params, headers=as_student)
    assert response.status_code == 400
    assert text in response.text and "Bitte prüfen Sie Ihre Eingaben" in response.text
    assert 'aria-invalid="true"' in response.text
    assert raumzeit.calls == []


def test_texte_ohne_englische_standardwoerter():
    from app.views import TEXTS

    for text in TEXTS["de"].values():
        assert not any(word in text for word in ("Submit", "Cancel", "Loading"))

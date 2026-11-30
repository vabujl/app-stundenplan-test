"use strict";

// Wie Raumzeit: Eine neue Wahl (Fakultät, Studiengang, Fachsemester, Datum) lädt den Plan sofort neu.
// Ohne Skript bleibt der Knopf „Anzeigen“ sichtbar und erledigt dasselbe.
document.querySelectorAll("[data-ohne-skript]").forEach((el) => { el.hidden = true; });
document.querySelectorAll("[data-sofort]").forEach((el) => {
  el.addEventListener("change", () => {
    if (el.type === "date" && !el.value) return; // halb eingegebenes Datum nicht abschicken
    el.form.requestSubmit();
  });
});

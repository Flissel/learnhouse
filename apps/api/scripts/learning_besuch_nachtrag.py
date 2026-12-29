"""Enter the visits of people who practised before LearnHouse kept track of it. One-time, repeatable.

    python -m scripts.learning_besuch_nachtrag <datei.jsonl> [--schreiben]

Reads the lines of Learning's scripts/besuch_export.py, {"actor_id", "course_id", "begonnen_am"}, and
shows what it would enter; only ``--schreiben`` writes, all of it or nothing. No course is completed and
nobody is told. An existing visit stays as it is. An id not stored here belongs to the account it was
made from. Left out and listed are ids without an account (the learning agent's, for one), courses that
no longer exist, and courses the person may not open today: who was removed from a provider must not turn
up there again.

Needs the settings of the API (it uses its access check), so run it in the learnhouse-api container.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, timezone

from fastapi import HTTPException, Request
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from src.core.events.database import async_sql_url
from src.db.courses.courses import Course
from src.db.learning.teil_b import LearningPerson
from src.db.trail_runs import TrailRun
from src.db.users import User
from src.security.session_context import AUTH_METHOD_API_TOKEN, SessionProvenance, set_session_provenance
from src.services.learning.besuch import besuch_beginnen
from src.services.learning.kurs_kennung import _course_id
from src.services.learning.personen import konto_zu_alter_kennung
from src.services.learning.verwaltung import kurse_der_person


@dataclass(frozen=True)
class Zeile:
    actor_id: str
    course_id: str
    begonnen_am: datetime


@dataclass
class Ergebnis:
    neu: list[tuple[int, Course, datetime]] = field(default_factory=list)
    schon_da: int = 0
    ohne_konto: Counter[str] = field(default_factory=Counter)
    ohne_kurs: Counter[str] = field(default_factory=Counter)
    ohne_zugang: Counter[str] = field(default_factory=Counter)


def _zeile(roh: str) -> Zeile:
    daten = json.loads(roh)
    actor_id, course_id, beginn = (daten[k] for k in ("actor_id", "course_id", "begonnen_am"))
    if not isinstance(actor_id, str) or not isinstance(course_id, str):
        raise TypeError
    moment = datetime.fromisoformat(beginn)
    return Zeile(actor_id, course_id, moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc))


def zeilen_lesen(pfad: str) -> list[Zeile]:
    zeilen = []
    with open(pfad, encoding="utf-8") as datei:
        for nummer, roh in enumerate(datei, start=1):
            if not roh.strip():
                continue
            try:
                zeilen.append(_zeile(roh))
            except (ValueError, KeyError, TypeError):
                raise SystemExit(f"Zeile {nummer} ist nicht lesbar. Nichts geschrieben.") from None
    return zeilen


async def _kurse(db: AsyncSession) -> dict[str, Course]:
    kurse = {}
    for kurs in (await db.execute(select(Course))).scalars().all():
        try:
            kurse[_course_id(kurs)] = kurs
        except HTTPException:  # not a Learning course
            continue
    return kurse


async def _offene_kurse(db: AsyncSession, user_id: int) -> set[str]:
    """The Learning ids of the courses this person may open now, by the check of the hand-over.

    A provider's sign-in rules are about how a session came about. There is none here, so this counts as
    a machine's; its two-factor rule is about the person and holds."""
    set_session_provenance(SessionProvenance(amr=AUTH_METHOD_API_TOKEN))
    anfrage = Request({"type": "http", "method": "GET", "path": "/", "headers": [], "query_string": b""})
    person = (await db.execute(select(User).where(User.id == user_id))).scalars().one()
    return {k.course_id for k in await kurse_der_person(anfrage, db, person) if k.course_id}


def _kurs_text(user_id: int, kurs: Course) -> str:
    return f"Konto {user_id}, Kurs „{kurs.name}“ ({kurs.course_uuid})"


async def nachtragen(db: AsyncSession, zeilen: list[Zeile], schreiben: bool) -> Ergebnis:
    """Sort the lines into new, known and skipped; with ``schreiben`` enter the new ones and commit."""
    kurse = await _kurse(db)
    konten = dict((await db.execute(select(LearningPerson.actor_id, LearningPerson.user_id))).tuples().all())
    besucht = set((await db.execute(select(TrailRun.user_id, TrailRun.course_id))).tuples().all())
    for kennung in {z.actor_id for z in zeilen} - konten.keys():
        konten[kennung] = await konto_zu_alter_kennung(db, kennung)
    offen: dict[int, set[str]] = {}
    ergebnis = Ergebnis()
    for zeile in sorted(zeilen, key=lambda z: z.begonnen_am):  # the earliest begin counts
        user_id, kurs = konten[zeile.actor_id], kurse.get(zeile.course_id)
        if user_id is None:
            ergebnis.ohne_konto[zeile.actor_id] += 1
        elif kurs is None:
            ergebnis.ohne_kurs[zeile.course_id] += 1
        elif (user_id, kurs.id) in besucht:
            ergebnis.schon_da += 1
        else:
            if user_id not in offen:
                offen[user_id] = await _offene_kurse(db, user_id)
            if zeile.course_id not in offen[user_id]:
                ergebnis.ohne_zugang[_kurs_text(user_id, kurs)] += 1
            elif schreiben and not await besuch_beginnen(db, user_id, kurs, zeile.begonnen_am):
                ergebnis.schon_da += 1
            else:
                besucht.add((user_id, kurs.id))
                ergebnis.neu.append((user_id, kurs, zeile.begonnen_am))
    if schreiben:
        await db.commit()
    return ergebnis


def _zeigen(ergebnis: Ergebnis, geschrieben: bool) -> None:
    for user_id, kurs, beginn in ergebnis.neu:
        print(f"neu: {_kurs_text(user_id, kurs)}, begonnen {beginn.isoformat()}")
    ausgelassen = {"Konto": ergebnis.ohne_konto, "Kurs": ergebnis.ohne_kurs, "Zugang": ergebnis.ohne_zugang}
    for was, uebersprungen in ausgelassen.items():
        for kennung, anzahl in sorted(uebersprungen.items()):
            print(f"ohne {was}: {kennung} ({anzahl} Zeilen)")
    print(", ".join((
        f"neu: {len(ergebnis.neu)}", f"schon da: {ergebnis.schon_da}",
        *(f"ohne {was}: {len(wer)} ({wer.total()} Zeilen)" for was, wer in ausgelassen.items()),
    )))
    print("Geschrieben." if geschrieben else "Nichts geschrieben, nur angezeigt. Zum Eintragen: --schreiben")


async def _laufen(url: str, zeilen: list[Zeile], schreiben: bool) -> Ergebnis:
    engine = create_async_engine(async_sql_url(url))
    try:
        async with AsyncSession(engine, expire_on_commit=False) as db:
            return await nachtragen(db, zeilen, schreiben)
    finally:
        await engine.dispose()


def main(argumente: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Frühere Übungen als besuchte Kurse nachtragen")
    parser.add_argument("datei", help="Ausgabe von besuch_export (eine JSON-Zeile je Person und Kurs)")
    parser.add_argument("--schreiben", action="store_true", help="eintragen statt nur anzeigen")
    args = parser.parse_args(argumente)
    url = os.environ.get("LEARNHOUSE_SQL_CONNECTION_STRING", "").strip()
    if not url:
        raise SystemExit("LEARNHOUSE_SQL_CONNECTION_STRING fehlt (im learnhouse-api-Container ausführen)")
    zeilen = zeilen_lesen(args.datei)
    _zeigen(asyncio.run(_laufen(url, zeilen, args.schreiben)), geschrieben=args.schreiben)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

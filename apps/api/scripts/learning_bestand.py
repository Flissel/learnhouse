"""What the rollout of the course visibility meets here. Reads only.

    python -m scripts.learning_bestand

Prints one JSON object: every course with its groups, its visibility (null: no entry), a suggestion and
whether it has something to practise (without it the course list offers no practice), the duplicate
trails and runs (the migration to unique ones stops at them), the people entered at a course who do not
belong to its provider (any more), and those entered more than once at the same course, podcast, folder,
medium or board. Runs before the migrations, too.

Runs of one course in two trails of the same person and provider are no duplicates yet, but become some
once the trails are merged: they carry ``erst_nach_zusammenlegen``. ``durchlaeufe_in_fremder_spur``
counts the runs whose provider is not that of their trail. They stay; where a person has two runs in a
course, the one in the trail at its provider counts.
"""

from __future__ import annotations

import json
import os

from sqlalchemy import Connection, create_engine, inspect, select, text

from scripts.runtime_schema import _sync_url
from src.db.courses.courses import Course
from src.db.learning.kurse import LearningKursSicht
from src.db.organizations import Organization
from src.db.resource_authors import ResourceAuthor
from src.db.trail_runs import TrailRun
from src.db.trails import Trail
from src.db.user_organizations import UserOrganization
from src.db.usergroup_resources import UserGroupResource
from src.db.usergroups import UserGroup
from src.db.users import User
from src.services.learning.sichtbarkeit import SICHT_ALLE, SICHT_BESTIMMTE
from src.services.learning.uebungen import kurse_mit_uebungen, uebungen_abfrage

KUNDE = "Kunde: "  # kunden.DESCRIPTION_PREFIX; importing it would start half the application


def _doppelte(db: Connection) -> dict:
    """Duplicates, counted as the migration does: rows beyond the first of a key without NULL."""
    spuren: dict[tuple[int, int], list[int]] = {}
    anbieter: dict[int, int | None] = {}
    for spur, user_id, org_id in db.execute(select(Trail.id, Trail.user_id, Trail.org_id).order_by(Trail.id)):
        anbieter[spur] = org_id
        if user_id is not None and org_id is not None:
            spuren.setdefault((user_id, org_id), []).append(spur)
    bleibt = {spur: gleiche[0] for gleiche in spuren.values() for spur in gleiche}  # if they were merged

    laeufe: dict[tuple[int, int, int], list[tuple[int, int]]] = {}
    in_fremder_spur = 0
    for lauf, spur, course_id, user_id, org_id in db.execute(
        select(TrailRun.id, TrailRun.trail_id, TrailRun.course_id, TrailRun.user_id, TrailRun.org_id)
        .order_by(TrailRun.id)
    ):
        in_fremder_spur += spur in anbieter and anbieter[spur] != org_id
        if None not in (spur, course_id, user_id):
            laeufe.setdefault((user_id, course_id, bleibt.get(spur, spur)), []).append((lauf, spur))
    laeufe = {schluessel: gleiche for schluessel, gleiche in sorted(laeufe.items()) if len(gleiche) > 1}
    schon_jetzt = {k: len(gleiche) - len({spur for _, spur in gleiche}) for k, gleiche in laeufe.items()}
    return {
        "doppelte_lernspuren": sum(len(gleiche) - 1 for gleiche in spuren.values()),
        "doppelte_durchlaeufe": sum(schon_jetzt.values()),
        "doppelte_durchlaeufe_nach_zusammenlegen": sum(len(gleiche) - 1 for gleiche in laeufe.values()),
        "durchlaeufe_in_fremder_spur": in_fremder_spur,
        "betroffene_lernspuren": [
            {"user_id": user_id, "org_id": org_id, "lernspuren": gleiche}
            for (user_id, org_id), gleiche in sorted(spuren.items()) if len(gleiche) > 1
        ],
        "betroffene_durchlaeufe": [
            {"user_id": user_id, "org_id": anbieter.get(spur), "course_id": course_id,
             "erst_nach_zusammenlegen": not schon_jetzt[user_id, course_id, spur],
             "durchlaeufe": [{"id": lauf, "lernspur": in_spur} for lauf, in_spur in gleiche]}
            for (user_id, course_id, spur), gleiche in laeufe.items()
        ],
    }


def _kurse(db: Connection) -> list[dict]:
    sichten: dict[int, str] = {}
    if inspect(db).has_table(LearningKursSicht.__tablename__):
        sichten = dict(db.execute(select(LearningKursSicht.course_id, LearningKursSicht.sicht)).tuples().all())
    gruppen: dict[str, list[tuple[str, str]]] = {}
    for uuid, name, beschreibung in db.execute(
        select(UserGroupResource.resource_uuid, UserGroup.name, UserGroup.description)
        .join(UserGroup, UserGroup.id == UserGroupResource.usergroup_id).order_by(UserGroup.id)
    ):
        gruppen.setdefault(uuid, []).append((name, beschreibung or ""))
    mit_uebungen = kurse_mit_uebungen(db.execute(uebungen_abfrage()).tuples())
    kurse = []
    for course_id, uuid, titel, anbieter, veroeffentlicht, oeffentlich in db.execute(
        select(Course.id, Course.course_uuid, Course.name, Organization.name, Course.published, Course.public)
        .outerjoin(Organization, Organization.id == Course.org_id).order_by(Course.org_id, Course.id)
    ):
        am_kurs = gruppen.get(uuid, [])
        kurse.append({
            "course_uuid": uuid,
            "titel": titel,
            "anbieter": anbieter,
            "veroeffentlicht": bool(veroeffentlicht),
            "oeffentlich": bool(oeffentlich),
            "gruppen": [name for name, _ in am_kurs],
            "kundengruppe": any(beschreibung.startswith(KUNDE) for _, beschreibung in am_kurs),
            "sichtbarkeit": sichten.get(course_id),
            "vorschlag": SICHT_BESTIMMTE if am_kurs else SICHT_ALLE,  # a customer is a group
            "hat_uebungen": course_id in mit_uebungen,
        })
    return kurse


def _beteiligte_ohne_mitgliedschaft(db: Connection) -> list[dict]:
    zeilen = db.execute(
        select(Course.course_uuid, Course.name, User.id, User.username,
               ResourceAuthor.authorship, ResourceAuthor.authorship_status)
        .select_from(ResourceAuthor)
        .join(Course, Course.course_uuid == ResourceAuthor.resource_uuid)
        .join(User, User.id == ResourceAuthor.user_id)
        .outerjoin(UserOrganization,
                   (UserOrganization.user_id == ResourceAuthor.user_id) & (UserOrganization.org_id == Course.org_id))
        .where(UserOrganization.id.is_(None))
        .order_by(Course.id, User.id)
    )
    return [
        {"course_uuid": uuid, "titel": titel, "user_id": user_id, "benutzername": name,
         "art": art.value, "status": status.value}
        for uuid, titel, user_id, name, art, status in zeilen
    ]


def _doppelte_beteiligungen(db: Connection) -> list[dict]:
    eintraege: dict[tuple[str, int], list[dict]] = {}
    for eintrag_id, uuid, user_id, art, status in db.execute(
        select(ResourceAuthor.id, ResourceAuthor.resource_uuid, ResourceAuthor.user_id,
               ResourceAuthor.authorship, ResourceAuthor.authorship_status).order_by(ResourceAuthor.id)
    ):
        eintraege.setdefault((uuid, user_id), []).append(
            {"id": eintrag_id, "art": art.value, "status": status.value})
    return [
        {"resource_uuid": uuid, "user_id": user_id, "eintraege": gleiche}
        for (uuid, user_id), gleiche in sorted(eintraege.items()) if len(gleiche) > 1
    ]


def bestand_lesen(db: Connection) -> dict:
    if db.dialect.name == "postgresql":
        db.execute(text("SET TRANSACTION READ ONLY"))
    return {
        "kurse": _kurse(db),
        **_doppelte(db),
        "beteiligte_ohne_mitgliedschaft": _beteiligte_ohne_mitgliedschaft(db),
        "doppelte_beteiligungen": _doppelte_beteiligungen(db),
    }


def main() -> int:
    url = os.environ.get("LEARNHOUSE_SQL_CONNECTION_STRING", "").strip()
    if not url:
        raise SystemExit("LEARNHOUSE_SQL_CONNECTION_STRING fehlt (im learnhouse-api-Container ausführen)")
    engine = create_engine(_sync_url(url))
    try:
        with engine.connect() as db:
            bestand = bestand_lesen(db)
    finally:
        engine.dispose()
    print(json.dumps(bestand, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

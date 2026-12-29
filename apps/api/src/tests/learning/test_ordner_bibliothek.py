"""Folders and the library show a course only to whoever may read it, and count what they show."""

from __future__ import annotations

import pytest
from sqlalchemy import select

from src.db.courses.courses import Course
from src.db.folders.folder_content import FolderContent
from src.db.folders.folders import Folder
from src.db.podcasts.podcasts import Podcast
from src.db.resource_authors import ResourceAuthor, ResourceAuthorshipEnum, ResourceAuthorshipStatusEnum
from src.db.users import APITokenUser, User
from src.services.folders.folders import (
    get_folder,
    get_folders,
    get_org_root_items,
    reorder_folder_content,
    search_library,
)
from src.services.learning.sichtbarkeit import SICHT_ALLE, SICHT_BESTIMMTE, sicht_setzen
from src.tests.learning.test_alle_nur_lesen import bestand, kurs, leute  # noqa: F401  (fixtures)
from src.tests.learning.test_sichtbarkeit import KURS, _regel, _request

ENTWURF, FREI, PODCAST = "course_entwurf", "course_frei", "podcast_a"
SIEHT = {
    "teilnehmend_a": {KURS, FREI, PODCAST},  # in the group of the course
    "lehrkraft_gruppe": {KURS, FREI, PODCAST},
    "lehrkraft_fremd": {FREI, PODCAST},  # a member, but not in the group
    "autorin": {KURS, ENTWURF, FREI, PODCAST},
    "admin_a": {KURS, ENTWURF, FREI, PODCAST},
    "teilnehmend_b": {FREI, PODCAST},  # a member of another provider
    "anonym": {FREI, PODCAST},
}


@pytest.fixture
async def ordner(db, org, kurs, bestand):  # noqa: F811
    """Folder „Kursregal“ in „Kursschrank“, both public. The same four entries lie in it and at the root."""
    for nr, name, uuid, public, published in ((103, "Kurs Entwurf", ENTWURF, False, False),
                                              (104, "Kurs Frei", FREI, True, True)):
        db.add(Course(id=nr, name=name, public=public, published=published, open_to_contributors=False,
                      org_id=org.id, course_uuid=uuid, creation_date="", update_date=""))
    db.add(Podcast(id=1, name="Kurs-Podcast", public=True, published=True, org_id=org.id, podcast_uuid=PODCAST,
                   creation_date="", update_date=""))
    db.add(ResourceAuthor(resource_uuid=ENTWURF, user_id=21, authorship=ResourceAuthorshipEnum.CREATOR,
                          authorship_status=ResourceAuthorshipStatusEnum.ACTIVE, creation_date="", update_date=""))
    for nr, name, eltern in ((1, "Kursschrank", None), (2, "Kursregal", 1)):
        db.add(Folder(id=nr, name=name, public=True, org_id=org.id, parent_folder_id=eltern,
                      folder_uuid=f"folder_{nr}", creation_date="", update_date=""))
        await db.commit()
    for ort in (2, None):
        for stelle, uuid in enumerate((KURS, ENTWURF, FREI, PODCAST)):
            db.add(FolderContent(folder_id=ort, resource_uuid=uuid, org_id=org.id, position=stelle,
                                 creation_date="", update_date=""))
    await sicht_setzen(db, kurs.id, SICHT_BESTIMMTE, None)
    await db.commit()
    return bestand


def _uuids(eintraege) -> set[str]:
    return {e["resource_uuid"] if isinstance(e, dict) else e.resource_uuid for e in eintraege}


@pytest.mark.parametrize("wer", SIEHT)
async def test_nur_lesbare_kurse_und_passende_anzahl(db, org, ordner, wer) -> None:
    user, sieht, org_id = ordner[wer], SIEHT[wer], str(org.id)

    regal = await get_folder(_request(), "folder_2", user, db)
    assert (_uuids(regal.items), regal.total_items) == (sieht, len(sieht))
    schrank = await get_folder(_request(), "folder_1", user, db)
    assert (schrank.total_items, [f.total_items for f in schrank.subfolders]) == (1, [len(sieht)])

    [schrank] = await get_folders(_request(), org_id, user, db)
    assert (schrank.total_items, [f.total_items for f in schrank.subfolders]) == (1, [len(sieht)])
    [regal] = await get_folders(_request(), org_id, user, db, parent_folder_uuid="folder_1")
    assert (_uuids(regal.items), regal.total_items) == (sieht, len(sieht))

    assert _uuids(await get_org_root_items(_request(), org_id, user, db)) == sieht
    treffer = await search_library(_request(), org_id, "kurs", user, db)
    assert _uuids(treffer["items"]) == sieht
    assert {f["folder_uuid"]: f["total_items"] for f in treffer["folders"]} == {"folder_1": 1, "folder_2": len(sieht)}


@pytest.mark.parametrize("wer, sieht", [
    ("lehrkraft_fremd", {KURS, FREI, PODCAST}),
    ("teilnehmend_b", {KURS, FREI, PODCAST}),
    ("ohne_mitgliedschaft", {FREI, PODCAST}),
    ("anonym", {FREI, PODCAST}),
])
async def test_kurs_fuer_alle_steht_auch_im_ordner(db, org, kurs, ordner, wer, sieht) -> None:  # noqa: F811
    """„alle“ reaches beyond the provider, but never without an account that belongs to one."""
    await sicht_setzen(db, kurs.id, SICHT_ALLE, None)
    await db.commit()
    regal = await get_folder(_request(), "folder_2", ordner[wer], db)
    assert (_uuids(regal.items), regal.total_items) == (sieht, len(sieht))
    assert _uuids(await get_org_root_items(_request(), str(org.id), ordner[wer], db)) == sieht
    assert _uuids((await search_library(_request(), str(org.id), "kurs", ordner[wer], db))["items"]) == sieht


# What is not public ---------------------------------------------------------


@pytest.fixture
async def privates(db, org, ordner):
    """In the public „Kursschrank“ a private folder and in „Kursregal“ a private podcast; and a private
    folder „Kurskeller“ with a public one in it. Two public podcasts lie in places of both kinds."""
    for nr, name, public, eltern in ((3, "Kursfach", False, 1), (4, "Kurskeller", False, None),
                                     (5, "Kurskiste", True, 4)):
        db.add(Folder(id=nr, name=name, public=public, org_id=org.id, parent_folder_id=eltern,
                      folder_uuid=f"folder_{nr}", creation_date="", update_date=""))
        await db.commit()
    for nr, uuid, public in ((2, "podcast_intern", False), (3, "podcast_unten", True), (4, "podcast_zweimal", True)):
        db.add(Podcast(id=nr, name=f"Kurs {uuid}", public=public, published=True, org_id=org.id, podcast_uuid=uuid,
                       creation_date="", update_date=""))
    for ort, uuid in ((2, "podcast_intern"), (4, "podcast_unten"), (5, "podcast_unten"),
                      (4, "podcast_zweimal"), (2, "podcast_zweimal")):
        db.add(FolderContent(folder_id=ort, resource_uuid=uuid, org_id=org.id, position=9,
                             creation_date="", update_date=""))
        await db.commit()
    (await db.get(User, 13)).is_superadmin = True
    await db.commit()
    return {
        **ordner,
        "root": ordner["ohne_mitgliedschaft"].model_copy(update={"is_superadmin": True}),
        "schluessel": APITokenUser(org_id=org.id, token_name="t", created_by_user_id=22,
                                   rights={"folders": {"action_read": True}, "courses": {"action_read": True}}),
    }


NUR_OEFFENTLICHES = ("teilnehmend_b", "anonym")
AUCH_PRIVATES = ("lehrkraft_fremd", "admin_a", "root", "schluessel")
ALLE_DREI = [(wer, wer in AUCH_PRIVATES) for wer in NUR_OEFFENTLICHES + AUCH_PRIVATES]


@pytest.mark.parametrize("wer, darf", ALLE_DREI)
async def test_ordner_zeigt_privates_nur_im_anbieter(db, privates, wer, darf) -> None:
    async def oeffnen(uuid: str):
        return await get_folder(_request(), uuid, privates[wer], db)

    schrank, regal, kiste = [await oeffnen(uuid) for uuid in ("folder_1", "folder_2", "folder_5")]
    assert {f.folder_uuid for f in schrank.subfolders} == ({"folder_2", "folder_3"} if darf else {"folder_2"})
    assert schrank.total_items == len(schrank.subfolders)
    assert ("podcast_intern" in _uuids(regal.items)) is darf
    assert regal.total_items == len(regal.items)
    assert [c.name for c in regal.breadcrumbs] == ["Kursschrank", "Kursregal"]
    assert [c.name for c in kiste.breadcrumbs] == (["Kurskeller", "Kurskiste"] if darf else ["Kurskiste"])


@pytest.mark.parametrize("wer, darf", ALLE_DREI)
async def test_suche_nennt_private_ordner_nur_im_anbieter(db, org, privates, wer, darf) -> None:
    treffer = await search_library(_request(), str(org.id), "kurs", privates[wer], db)
    pfade = {t.get("resource_uuid") or t["folder_uuid"]: [c["name"] for c in t["path"]]
             for t in treffer["items"] + treffer["folders"]}
    assert ("podcast_intern" in pfade, "folder_3" in pfade, "folder_4" in pfade) == (darf,) * 3
    # Only in or below the private folder: found, but without saying where.
    assert (pfade["podcast_unten"], pfade["folder_5"]) == ((["Kurskeller"],) * 2 if darf else ([], []))
    assert pfade["podcast_zweimal"] == (["Kurskeller"] if darf else ["Kursschrank", "Kursregal"])
    assert pfade["folder_2"] == ["Kursschrank"]


async def test_anmelderegel_laesst_nur_die_kurse_weg(db, org, ordner) -> None:
    """The list itself does not ask for the second factor, so it must not fail on it either."""
    await _regel(db, org.id)
    user = ordner["admin_a"]
    assert not _uuids(await get_org_root_items(_request(), str(org.id), user, db)) & {KURS, ENTWURF}
    [schrank] = await get_folders(_request(), str(org.id), user, db)
    [regal] = await get_folders(_request(), str(org.id), user, db, parent_folder_uuid="folder_1")
    assert schrank.subfolders[0].total_items == regal.total_items == len(regal.items)


async def test_sortieren_behaelt_was_nicht_gezeigt_wurde(db, ordner) -> None:
    """Whoever sorts sends what she sees; the rest keeps its order behind it."""
    await reorder_folder_content(_request(), "folder_2", [PODCAST, ENTWURF], ordner["admin_a"], db)
    folge = await db.execute(
        select(FolderContent.resource_uuid, FolderContent.position)
        .where(FolderContent.folder_id == 2).order_by(FolderContent.position)
    )
    assert folge.tuples().all() == [(PODCAST, 0), (ENTWURF, 1), (KURS, 2), (FREI, 3)]

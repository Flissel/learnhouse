"""What a course hands to whom: deleting it, its authors, groups, lesson versions and files."""

from __future__ import annotations

import zipfile
from datetime import datetime
from pathlib import Path
from unittest.mock import AsyncMock, patch

import pytest
from sqlalchemy import select, update

from src.db.boards import Board, BoardMember, BoardMemberRole
from src.db.courses.courses import Course
from src.db.podcasts.podcasts import Podcast
from src.db.resource_authors import ResourceAuthor, ResourceAuthorshipEnum, ResourceAuthorshipStatusEnum
from src.db.roles import Role, RoleTypeEnum
from src.db.user_organizations import UserOrganization
from src.db.usergroup_resources import UserGroupResource
from src.db.usergroups import UserGroup
from src.services.boards.boards import get_board_members
from src.services.courses.courses import (
    _copy_storage_directory,
    delete_course,
    get_course_user_rights,
    get_user_courses,
)
from src.services.courses.transfer.export_service import _export_directory_to_zip
from src.services.explore.explore import get_course_for_explore
from src.services.podcasts.podcasts import get_podcast, get_podcast_meta, get_podcasts_orgslug
from src.services.users.usergroups import (
    get_resources_by_usergroup,
    get_usergroups_by_resource,
    get_users_linked_to_usergroup,
    read_usergroup_by_id,
    read_usergroups_by_org_id,
)
from src.tests.learning.test_alle_nur_lesen import _status, bestand  # noqa: F401  (fixture)
from src.tests.learning.test_sichtbarkeit import KURS, _request, kurs, leute  # noqa: F401  (fixtures)

NUR_NAME = {"id", "user_uuid", "username", "first_name", "last_name", "avatar_image"}


def _eintrag(uuid: str, user_id: int, art: ResourceAuthorshipEnum) -> ResourceAuthor:
    now = str(datetime.now())
    return ResourceAuthor(resource_uuid=uuid, user_id=user_id, authorship=art,
                          authorship_status=ResourceAuthorshipStatusEnum.ACTIVE, creation_date=now, update_date=now)


# deleting -------------------------------------------------------------------


async def _loeschen(db, user) -> int:
    with patch("src.services.courses.transfer.storage_utils.delete_storage_directory") as dateien, \
         patch("src.services.courses.courses.decrease_feature_usage", new_callable=AsyncMock), \
         patch("src.services.courses.courses.dispatch_webhooks", new_callable=AsyncMock):
        status = await _status(delete_course(_request(), KURS, user, db))
        assert dateien.called is (status == 200)
    weg = (await db.execute(select(Course).where(Course.course_uuid == KURS))).scalars().first() is None
    assert weg is (status == 200)
    return status


@pytest.mark.parametrize("wer, art, status", [
    ("teilnehmend_a", ResourceAuthorshipEnum.CONTRIBUTOR, 403),
    ("teilnehmend_a", ResourceAuthorshipEnum.REPORTER, 403),
    ("teilnehmend_a", ResourceAuthorshipEnum.MAINTAINER, 200),
    ("teilnehmend_a", None, 403),
    ("autorin", None, 200),
    ("admin_a", None, 200),
    ("admin_a", ResourceAuthorshipEnum.CONTRIBUTOR, 200),
])
async def test_kurs_loeschen(db, bestand, wer, art, status) -> None:  # noqa: F811
    if art is not None:
        db.add(_eintrag(KURS, bestand[wer].id, art))
        await db.commit()
    rechte = await get_course_user_rights(_request(), KURS, bestand[wer], db)
    assert rechte["permissions"]["delete"] is (status == 200)
    assert rechte["permissions"]["update"] is (status == 200 or art == ResourceAuthorshipEnum.CONTRIBUTOR)
    assert await _loeschen(db, bestand[wer]) == status


async def _eigene_rolle(db, org, user_id: int, **rechte: str) -> None:
    """Give the person a role of the organization with just these rights, e.g. ``courses="update"``."""
    alle = ("create", "read", "update", "delete")
    db.add(Role(id=70, name="Eigene", org_id=org.id, role_type=RoleTypeEnum.TYPE_ORGANIZATION, role_uuid="role_eigene",
                rights={art: {f"action_{tat}": tat in ("read", recht) for tat in alle} for art, recht in rechte.items()},
                creation_date="", update_date=""))
    await db.execute(update(UserOrganization).where(UserOrganization.user_id == user_id).values(role_id=70))
    await db.commit()


async def test_rechte_nennen_was_die_rolle_loeschen_darf(db, org, kurs, bestand) -> None:  # noqa: F811
    await _eigene_rolle(db, org, 24, courses="delete")
    rechte = await get_course_user_rights(_request(), KURS, bestand["lehrkraft_fremd"], db)
    assert rechte["permissions"]["delete"] is True
    assert await _loeschen(db, bestand["lehrkraft_fremd"]) == 200


# account data ---------------------------------------------------------------


async def test_schaufenster_und_profil_nennen_nur_namen(db, kurs, bestand) -> None:  # noqa: F811
    kurs.public = True
    await db.commit()
    gezeigt = [await get_course_for_explore(_request(), kurs.id, db)]
    for wer in ("teilnehmend_a", "autorin"):
        gezeigt += await get_user_courses(_request(), bestand[wer], 21, db)
    assert len(gezeigt) == 3
    for eintrag in gezeigt:
        assert [set(a.user.model_dump()) for a in eintrag.authors] == [NUR_NAME]


async def test_podcast_nennt_nur_namen(db, org, bestand) -> None:  # noqa: F811
    db.add(Podcast(name="P", public=True, published=True, org_id=org.id, podcast_uuid="podcast_p"))
    db.add(_eintrag("podcast_p", 21, ResourceAuthorshipEnum.CREATOR))
    await db.commit()
    with patch("src.services.podcasts.podcasts._is_podcasts_feature_enabled", new=AsyncMock(return_value=True)):
        for wer in ("teilnehmend_a", "admin_a"):
            podcasts = [
                await get_podcast(_request(), "podcast_p", bestand[wer], db),
                (await get_podcast_meta(_request(), "podcast_p", bestand[wer], db)),
                *await get_podcasts_orgslug(_request(), bestand[wer], org.slug, db),
            ]
            assert len(podcasts) == 3
            for podcast in podcasts:
                autoren = podcast["podcast"].authors if isinstance(podcast, dict) else podcast.authors
                assert [set(a.user.model_dump()) for a in autoren] == [NUR_NAME]


async def test_board_nennt_adressen_nur_wer_es_verwaltet(db, org, bestand) -> None:  # noqa: F811
    db.add(Board(id=1, name="B", org_id=org.id, board_uuid="board_b", created_by=21))
    db.add(_eintrag("board_b", 21, ResourceAuthorshipEnum.CREATOR))
    await db.commit()
    db.add(BoardMember(board_id=1, user_id=11, role=BoardMemberRole.VIEWER, creation_date=""))
    await db.commit()
    for wer, adresse in (("teilnehmend_a", None), ("autorin", "teilnehmend-a@example.com"),
                         ("admin_a", "teilnehmend-a@example.com")):
        [mitglied] = await get_board_members(_request(), "board_b", bestand[wer], db)
        assert (mitglied.username, mitglied.email) == ("teilnehmend-a", adresse), wer


# groups ---------------------------------------------------------------------


@pytest.fixture
async def gruppen(db, org, bestand):  # noqa: F811
    """A second group nobody of the test persons is in, linked to the same course."""
    now = str(datetime.now())
    db.add(UserGroup(id=2, name="Gruppe Fremd", description="", org_id=org.id, usergroup_uuid="usergroup_2",
                     creation_date=now, update_date=now))
    await db.commit()
    for uuid in (KURS, "course_verborgen"):
        db.add(UserGroupResource(usergroup_id=2, resource_uuid=uuid, org_id=org.id, creation_date=now, update_date=now))
    db.add(Course(id=102, name="Verborgen", public=False, published=False, open_to_contributors=False, org_id=org.id,
                  course_uuid="course_verborgen", creation_date=now, update_date=now))
    db.add(UserGroupResource(usergroup_id=1, resource_uuid="course_verborgen", org_id=org.id,
                             creation_date=now, update_date=now))
    await db.commit()
    return bestand


@pytest.mark.parametrize("wer, gezeigt", [
    ("teilnehmend_a", {1}), ("lehrkraft_gruppe", {1, 2}), ("lehrkraft_fremd", {1, 2}),
    ("autorin", {1, 2}), ("admin_a", {1, 2}),
])
async def test_wer_welche_gruppen_sieht(db, org, gruppen, wer, gezeigt) -> None:
    """All of them only for those who hand out access; everyone else the groups they are in."""
    person = gruppen[wer]
    assert {g.id for g in await read_usergroups_by_org_id(_request(), db, person, org.id)} == gezeigt
    assert {g.id for g in await get_usergroups_by_resource(_request(), db, person, KURS)} == gezeigt
    for nummer in (1, 2):
        erwartet = 200 if nummer in gezeigt else 403
        assert await _status(read_usergroup_by_id(_request(), db, person, nummer)) == erwartet
        assert await _status(get_resources_by_usergroup(_request(), db, person, nummer)) == erwartet


@pytest.mark.parametrize("wer, status", [
    ("teilnehmend_a", 403), ("lehrkraft_gruppe", 403), ("autorin", 403), ("admin_a", 200),
])
async def test_mitglieder_einer_gruppe_nur_fuer_verwaltende(db, gruppen, wer, status) -> None:
    assert await _status(get_users_linked_to_usergroup(_request(), db, gruppen[wer], 1)) == status


async def test_inhalte_einer_gruppe_nur_soweit_lesbar(db, gruppen) -> None:
    assert await get_resources_by_usergroup(_request(), db, gruppen["teilnehmend_a"], 1) == [KURS]
    assert set(await get_resources_by_usergroup(_request(), db, gruppen["admin_a"], 1)) == {KURS, "course_verborgen"}


# files ----------------------------------------------------------------------


@pytest.fixture
def lektionsordner(tmp_path) -> Path:
    ordner = tmp_path / "content" / "activity_a"  # storage reads only below content/
    for pfad in ("video/v.mp4", "assignments/a/tasks/t/ref/vorlage.pdf", "assignments/a/tasks/t/subs/abgabe.pdf",
                 "assignments/a/tasks/t/subs/tief/abgabe2.pdf", "dynamic/subs/bild.png"):
        (ordner / pfad).parent.mkdir(parents=True, exist_ok=True)
        (ordner / pfad).write_bytes(b"x")
    return ordner


BLEIBT = {"video/v.mp4", "assignments/a/tasks/t/ref/vorlage.pdf", "dynamic/subs/bild.png"}


def test_export_ohne_abgaben(lektionsordner, tmp_path, monkeypatch) -> None:
    monkeypatch.chdir(tmp_path)
    with zipfile.ZipFile(tmp_path / "k.zip", "w") as paket:
        _export_directory_to_zip(paket, lektionsordner.relative_to(tmp_path).as_posix(), "files")
        assert set(paket.namelist()) == {f"files/{p}" for p in BLEIBT}


def test_kopie_ohne_abgaben(lektionsordner, tmp_path) -> None:
    ziel = tmp_path / "kopie"
    _copy_storage_directory(lektionsordner.as_posix(), ziel.as_posix())
    assert {p.relative_to(ziel).as_posix() for p in ziel.rglob("*") if p.is_file()} == BLEIBT


def test_kopie_im_speicherdienst_ohne_abgaben() -> None:
    with patch("src.services.courses.transfer.storage_utils.is_s3_enabled", return_value=True), \
         patch("src.services.courses.transfer.storage_utils.get_s3_bucket_name", return_value="b"), \
         patch("src.services.courses.transfer.storage_utils.get_storage_client") as client:
        client.return_value.get_paginator.return_value.paginate.return_value = [{"Contents": [
            {"Key": "alt/video/v.mp4"}, {"Key": "alt/assignments/a/tasks/t/subs/abgabe.pdf"}]}]
        _copy_storage_directory("alt", "neu")
        assert [a.kwargs["Key"] for a in client.return_value.copy_object.call_args_list] == ["neu/video/v.mp4"]


@pytest.mark.parametrize("recht,alle", [("update", True), ("read", False)])
async def test_wer_jeden_kurs_aendern_darf_waehlt_aus_allen_gruppen(db, org, kurs, bestand, recht, alle) -> None:  # noqa: F811
    await _eigene_rolle(db, org, 24, courses=recht, usergroups="read")
    gruppen = await read_usergroups_by_org_id(_request(), db, bestand["lehrkraft_fremd"], org.id)
    assert bool(gruppen) is alle


async def test_wer_an_einem_podcast_arbeitet_waehlt_aus_allen_gruppen(db, org, kurs, bestand) -> None:  # noqa: F811
    db.add(Podcast(id=9, name="P", public=False, published=False, org_id=org.id, podcast_uuid="podcast_eigen"))
    db.add(_eintrag("podcast_eigen", 24, ResourceAuthorshipEnum.CONTRIBUTOR))
    await _eigene_rolle(db, org, 24, usergroups="read")
    assert await read_usergroups_by_org_id(_request(), db, bestand["lehrkraft_fremd"], org.id)

"""Lists and search show nothing the page of the entry itself would refuse."""

from __future__ import annotations

from datetime import datetime

import pytest
from sqlalchemy import event, update
from unittest.mock import AsyncMock, patch

from src.db.boards import Board, BoardMember, BoardMemberRole
from src.db.communities.communities import Community
from src.db.communities.discussions import Discussion
from src.db.folders.folder_content import FolderContent
from src.db.folders.folders import Folder
from src.db.media.media import Media
from src.db.playgrounds import Playground, PlaygroundAccessType
from src.db.podcasts.podcasts import Podcast
from src.db.resource_authors import ResourceAuthor, ResourceAuthorshipEnum, ResourceAuthorshipStatusEnum
from src.db.roles import Role, RoleTypeEnum
from src.db.user_organizations import UserOrganization
from src.db.usergroup_resources import UserGroupResource
from src.db.users import APITokenUser
from src.services.boards.boards import get_board, get_boards_by_org
from src.services.folders.folders import get_folder, get_folders, get_org_root_items, search_library
from src.services.media.media import get_media, get_media_list
from src.services.search.search import search_across_org
from src.tests.learning.test_alle_nur_lesen import _status, bestand  # noqa: F401  (fixture)
from src.tests.learning.test_sichtbarkeit import _request, kurs, leute  # noqa: F401  (fixtures)

OFFEN, GRUPPE = "offen", "gruppe"
IN_GRUPPE = ("teilnehmend_a", "lehrkraft_gruppe", "admin_a")
NICHT_IN_GRUPPE = ("autorin", "lehrkraft_fremd")


@pytest.fixture
async def regal(db, org, bestand):  # noqa: F811
    """Of each kind one entry for all members and one for group 1 (``teilnehmend_a``, ``lehrkraft_gruppe``).

    Folders: ``gruppe`` holds the sub-folder ``darin`` with the media file ``darin``, neither with groups of its own."""
    now = str(datetime.now())

    def verknuepft(uuid: str) -> UserGroupResource:
        return UserGroupResource(usergroup_id=1, resource_uuid=uuid, org_id=org.id, creation_date=now, update_date=now)

    for nummer, name in enumerate((OFFEN, GRUPPE), start=1):
        titel = f"Regal {name}"
        db.add_all([
            Folder(id=nummer, name=titel, public=False, org_id=org.id, folder_uuid=f"folder_{name}"),
            Media(id=nummer, name=titel, public=False, org_id=org.id, media_uuid=f"media_{name}", media_type="UPLOAD"),
            Board(id=nummer, name=titel, org_id=org.id, board_uuid=f"board_{name}", created_by=None, ydoc_state=b"x"),
            Podcast(id=nummer, name=titel, public=False, published=True, org_id=org.id, podcast_uuid=f"podcast_{name}"),
            Community(id=nummer, name=titel, public=False, org_id=org.id, community_uuid=f"community_{name}"),
            Playground(id=nummer, name=titel, published=True, org_id=org.id, playground_uuid=f"playground_{name}",
                       access_type=PlaygroundAccessType.AUTHENTICATED if name == OFFEN
                       else PlaygroundAccessType.RESTRICTED),
        ])
    await db.commit()
    db.add(Folder(id=3, name="Regal darin", public=False, org_id=org.id, folder_uuid="folder_darin", parent_folder_id=2))
    db.add(Media(id=3, name="Regal darin", public=False, org_id=org.id, media_uuid="media_darin", media_type="UPLOAD"))
    for art in ("folder", "media", "board", "podcast", "community", "playground"):
        db.add(verknuepft(f"{art}_{GRUPPE}"))
    await db.commit()
    db.add(FolderContent(folder_id=3, resource_uuid="media_darin", org_id=org.id))
    for nummer, name in enumerate((OFFEN, GRUPPE), start=1):
        db.add(Discussion(title=f"Regal {name}", community_id=nummer, org_id=org.id, author_id=21,
                          discussion_uuid=f"discussion_{name}"))
        for art in ("media", "board", "podcast", "community", "playground"):
            db.add(FolderContent(folder_id=1, resource_uuid=f"{art}_{name}", org_id=org.id))
            db.add(FolderContent(folder_id=None, resource_uuid=f"{art}_{name}", org_id=org.id))
    await db.commit()
    return bestand


def _erwartet(wer: str) -> set[str]:
    return {OFFEN, GRUPPE} if wer in IN_GRUPPE else {OFFEN}


def _namen(uuids) -> set[str]:
    return {uuid.split("_", 1)[1] for uuid in uuids}


@pytest.mark.parametrize("wer", IN_GRUPPE + NICHT_IN_GRUPPE)
async def test_suche(db, org, regal, wer) -> None:
    gefunden = await search_across_org(_request(), regal[wer], org.slug, "Regal", db)
    for feld, uuid in (("podcasts", "podcast_uuid"), ("communities", "community_uuid"),
                       ("discussions", "discussion_uuid")):
        assert _namen(getattr(e, uuid) for e in getattr(gefunden, feld)) == _erwartet(wer), feld
        assert getattr(gefunden, f"total_{feld}") == len(_erwartet(wer)), feld
    ordner = _erwartet(wer) | ({"darin"} if wer in IN_GRUPPE else set())
    assert _namen(f.folder_uuid for f in gefunden.folders) == ordner
    assert gefunden.total_folders == len(ordner)


@pytest.mark.parametrize("wer", IN_GRUPPE + NICHT_IN_GRUPPE)
async def test_bibliothek(db, org, regal, wer) -> None:
    person = regal[wer]
    oberste = await get_folders(_request(), str(org.id), person, db)
    assert _namen(f.folder_uuid for f in oberste) == _erwartet(wer)

    offen = await get_folder(_request(), "folder_offen", person, db)
    wurzel = await get_org_root_items(_request(), str(org.id), person, db)
    treffer = await search_library(_request(), str(org.id), "regal", person, db)
    for eintraege, darin in (([i.resource_uuid for i in offen.items], set()),
                             ([i.resource_uuid for i in wurzel], set()),
                             ([i["resource_uuid"] for i in treffer["items"]],
                              {"darin"} if wer in IN_GRUPPE else set())):
        for art in ("media", "board", "podcast", "community", "playground"):
            dazu = darin if art == "media" else set()
            assert _namen(u for u in eintraege if u.startswith(art)) == _erwartet(wer) | dazu, art
    assert offen.total_items == len(offen.items)
    assert _namen(f["folder_uuid"] for f in treffer["folders"]) == _erwartet(wer) | (
        {"darin"} if wer in IN_GRUPPE else set())


async def test_board_in_der_bibliothek_ohne_inhalt(db, org, regal) -> None:
    offen = await get_folder(_request(), "folder_offen", regal["admin_a"], db)
    boards = [i.resource for i in offen.items if i.resource_type == "boards"]
    assert len(boards) == 2 and all("ydoc_state" not in b for b in boards)


@pytest.mark.parametrize("wer", IN_GRUPPE + NICHT_IN_GRUPPE)
async def test_gruppe_eines_ordners_gilt_fuer_alles_darin(db, org, regal, wer) -> None:
    person, status = regal[wer], 200 if wer in IN_GRUPPE else 403
    assert await _status(get_folder(_request(), "folder_gruppe", person, db)) == status
    assert await _status(get_folder(_request(), "folder_darin", person, db)) == status
    assert await _status(get_media(_request(), "media_darin", person, db)) == status
    gelistet = _namen(m.media_uuid for m in await get_media_list(_request(), str(org.id), person, db))
    assert gelistet == _erwartet(wer) | ({"darin"} if status == 200 else set())
    unter = await get_folders(_request(), str(org.id), person, db, parent_folder_uuid="folder_gruppe")
    assert _namen(f.folder_uuid for f in unter) == ({"darin"} if status == 200 else set())


async def test_eigene_gruppe_oder_urheberschaft_geht_vor(db, org, regal) -> None:
    """The nearest rule counts, and the way there does not name the folder above."""
    db.add(ResourceAuthor(resource_uuid="folder_darin", user_id=21, authorship=ResourceAuthorshipEnum.CREATOR,
                          authorship_status=ResourceAuthorshipStatusEnum.ACTIVE, creation_date="", update_date=""))
    await db.commit()
    darin = await get_folder(_request(), "folder_darin", regal["autorin"], db)
    assert _namen(i.resource_uuid for i in darin.items) == {"darin"}
    assert [b.folder_uuid for b in darin.breadcrumbs] == ["folder_darin"]
    assert await _status(get_media(_request(), "media_darin", regal["autorin"], db)) == 200


@pytest.mark.parametrize("wer", IN_GRUPPE + NICHT_IN_GRUPPE)
async def test_boards(db, org, regal, wer) -> None:
    assert _namen(b.board_uuid for b in await get_boards_by_org(_request(), org.id, regal[wer], db)) == _erwartet(wer)


async def test_eingeladene_finden_nur_boards_die_sich_ihnen_oeffnen(db, org, regal) -> None:
    db.add(BoardMember(board_id=2, user_id=21, role=BoardMemberRole.VIEWER, creation_date=""))
    await db.commit()
    boards = await get_boards_by_org(_request(), org.id, regal["autorin"], db)
    offen = {name for name in (OFFEN, GRUPPE)
             if await _status(get_board(_request(), f"board_{name}", regal["autorin"], db)) == 200}
    assert _namen(b.board_uuid for b in boards) == offen == {OFFEN}


async def test_schluessel_des_anbieters_sieht_alles(db, org, regal) -> None:
    schluessel = APITokenUser(org_id=org.id, created_by_user_id=24, rights={"search": {"action_read": True}})
    with patch("src.services.search.search.search_courses", new=AsyncMock(return_value=[])):
        gefunden = await search_across_org(_request(), schluessel, org.slug, "Regal", db)
    assert _namen(p.podcast_uuid for p in gefunden.podcasts) == {OFFEN, GRUPPE}


async def test_fremde_sehen_weiter_nur_oeffentliches(db, org, regal) -> None:
    for wer in ("anonym", "teilnehmend_b", "ohne_mitgliedschaft"):
        gefunden = await search_across_org(_request(), regal[wer], org.slug, "Regal", db)
        assert not (gefunden.podcasts or gefunden.folders or gefunden.communities or gefunden.discussions), wer
        assert await get_media_list(_request(), str(org.id), regal[wer], db) == []
        assert await get_folders(_request(), str(org.id), regal[wer], db) == []


async def test_oeffentliche_datei_im_privaten_ordner_bleibt_fremden_verborgen(db, org, regal) -> None:
    db.add(Media(id=4, name="Regal frei", public=True, org_id=org.id, media_uuid="media_frei", media_type="UPLOAD"))
    db.add(Media(id=5, name="Regal lose", public=True, org_id=org.id, media_uuid="media_lose", media_type="UPLOAD"))
    db.add(FolderContent(folder_id=1, resource_uuid="media_frei", org_id=org.id))
    await db.commit()
    for wer in ("anonym", "teilnehmend_b", "ohne_mitgliedschaft"):
        gelistet = await get_media_list(_request(), str(org.id), regal[wer], db)
        assert _namen(m.media_uuid for m in gelistet) == {"lose"}, wer
    gelistet = await get_media_list(_request(), str(org.id), regal["lehrkraft_fremd"], db)
    assert _namen(m.media_uuid for m in gelistet) == {"offen", "frei", "lose"}


async def test_wer_die_bibliothek_pflegt_findet_alles_darin(db, org, regal) -> None:
    """A role that may change every folder and file is not kept from them by the groups of a folder above."""
    darf = {"action_create": False, "action_read": True, "action_update": True, "action_delete": False}
    db.add(Role(id=70, name="Pflege", org_id=org.id, role_type=RoleTypeEnum.TYPE_ORGANIZATION, role_uuid="role_pflege",
                rights={"folders": darf, "media": darf}, creation_date="", update_date=""))
    await db.execute(update(UserOrganization).where(UserOrganization.user_id == 24).values(role_id=70))
    await db.commit()
    person = regal["lehrkraft_fremd"]
    assert _namen(f.folder_uuid for f in await get_folders(_request(), str(org.id), person, db)) == {OFFEN, GRUPPE}
    dateien = await get_media_list(_request(), str(org.id), person, db)
    assert _namen(m.media_uuid for m in dateien) == {OFFEN, GRUPPE, "darin"}
    assert await _status(get_folder(_request(), "folder_darin", person, db)) == 200
    assert await _status(get_media(_request(), "media_darin", person, db)) == 200
    # What is linked to a group itself is theirs to find and change, but opens to the group only.
    assert await _status(get_folder(_request(), "folder_gruppe", person, db)) == 403
    assert await _status(get_media(_request(), "media_gruppe", person, db)) == 403
    schluessel = APITokenUser(org_id=org.id + 1, created_by_user_id=24, rights={})
    dateien = await get_media_list(_request(), str(org.id), schluessel, db)
    assert not {GRUPPE, "darin"} & _namen(m.media_uuid for m in dateien)
    assert _namen(b.board_uuid for b in await get_boards_by_org(_request(), org.id, person, db)) == {OFFEN}


async def test_ordnerliste_fragt_die_gruppen_nur_einmal(db, org, regal) -> None:
    """What the groups close is asked once per request, however many folders are listed."""
    fragen: list[str] = []

    def merken(_verbindung, _zeiger, befehl, *_rest) -> None:
        fragen.append(befehl)

    async def zaehlen() -> int:
        fragen.clear()
        await get_folders(_request(), str(org.id), regal["lehrkraft_fremd"], db)
        return sum("usergroup" in befehl and "FROM folder" in befehl.replace('"', "") for befehl in fragen
                   if "parent_folder_id" not in befehl)

    motor = db.bind.sync_engine
    event.listen(motor, "before_cursor_execute", merken)
    try:
        wenige = await zaehlen()
        db.add_all([Folder(name=f"Regal {i}", public=False, org_id=org.id, folder_uuid=f"folder_leer{i}")
                    for i in range(8)])
        await db.commit()
        assert await zaehlen() == wenige > 0
    finally:
        event.remove(motor, "before_cursor_execute", merken)

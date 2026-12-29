"""Leaving a provider, on every way: what ends, who may end it, and which links let a person back in."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from fastapi import HTTPException
from sqlalchemy import func, select

from src.db.boards import Board, BoardMember
from src.db.courses.courses import Course
from src.db.folders.folders import Folder
from src.db.learning.teil_b import LearningEntfernung
from src.db.media.media import Media
from src.db.podcasts.podcasts import Podcast
from src.db.user_organizations import UserOrganization
from src.db.usergroup_resources import UserGroupResource
from src.db.usergroup_user import UserGroupUser
from src.db.users import APITokenUser, PublicUser
from src.security.rbac.config import RESOURCE_CONFIGS
from src.services.admin.admin import remove_user_from_org_admin
from src.services.courses.locks import is_locked_for_user
from src.services.learning.kursleitung import TRAEGER
from src.services.learning.verwaltung import (
    LETZTER_ADMIN,
    LinkUngueltig,
    Verweigert,
    gruppe_anlegen,
    link_einloesen,
    person_entfernen,
)
from src.services.orgs.users import (
    remove_all_users_from_org,
    remove_batch_users_from_org,
    remove_user_from_org,
)
from src.tests.learning.test_kursleitung import (  # noqa: F401  (fixtures)
    ACTIVE,
    CONTRIBUTOR,
    CREATOR,
    ENTFERNWEGE,
    KURS_B,
    MAINTAINER,
    _beteiligt,
    _doppelmitglied,
    _eintraege,
    _konto,
    _ohne_nebenwirkungen,
    _protokoll,
    leute,
)
from src.tests.learning.test_sichtbarkeit import (  # noqa: F401  (fixtures)
    KURS,
    _ohne_sitzungsherkunft,
    _pruefen,
    _request,
    kurs,
)

LEKTION = "activity_00000000-0000-4000-8000-000000000004"


async def _gruppe(db, admin: PublicUser, org_id: int, uuid: str, jetzt: datetime | None = None) -> tuple[int, str]:
    """A new group at the course: id of its usergroup, and the token of its link."""
    gruppe, token = await gruppe_anlegen(db, admin, org_id, uuid, "Montag", jetzt=jetzt)
    return gruppe.usergroup_id, token


@pytest.fixture
async def in_gruppen(db, leute) -> tuple[PublicUser, str]:  # noqa: F811
    """A person in a group of A and in one of B, and the link of the group in A."""
    wer = leute["mitglied"]
    _, link_a = await _gruppe(db, leute["admin"], 1, KURS)
    _, link_b = await _gruppe(db, leute["admin_b"], 2, KURS_B)
    for link in (link_a, link_b):
        await link_einloesen(db, link, wer)
    assert await _liest(db, wer, KURS) and await _liest(db, wer, KURS_B)
    return wer, link_a


async def _liest(db, wer: PublicUser, uuid: str) -> bool:
    return (await _pruefen(db, wer, uuid)).allowed


@pytest.mark.parametrize("weg", ENTFERNWEGE)
async def test_gruppenplatz_geht_mit(db, leute, in_gruppen, monkeypatch, weg) -> None:  # noqa: F811
    wer, _ = in_gruppen
    echt = db.commit
    staende = []

    async def commit() -> None:
        plaetze = select(UserGroupUser.org_id).where(UserGroupUser.user_id == wer.id)
        mitglied = select(UserOrganization.org_id).where(UserOrganization.user_id == wer.id)
        staende.append([(await db.execute(frage)).scalars().all() for frage in (plaetze, mitglied)])
        await echt()

    monkeypatch.setattr(db, "commit", commit)
    await ENTFERNWEGE[weg](db, leute, wer)

    assert staende and all(stand == [[2], [2]] for stand in staende)  # one transaction, and B is untouched
    assert not await _liest(db, wer, KURS)
    assert await _liest(db, wer, KURS_B)


@pytest.mark.parametrize("weg", ENTFERNWEGE)
async def test_alter_link_nur_nach_eigenem_weggang(db, leute, in_gruppen, weg) -> None:  # noqa: F811
    wer, link = in_gruppen
    await ENTFERNWEGE[weg](db, leute, wer)
    vermerke = (await db.execute(select(LearningEntfernung.user_id, LearningEntfernung.org_id))).all()

    if weg == "selbst":
        assert vermerke == []
        await link_einloesen(db, link, wer)
        assert await _liest(db, wer, KURS)
    else:
        assert (wer.id, 1) in [tuple(v) for v in vermerke]
        with pytest.raises(LinkUngueltig) as fehler:
            await link_einloesen(db, link, wer)
        assert fehler.value.grund == "zurueckgezogen"
        assert not await _liest(db, wer, KURS)


@pytest.mark.parametrize("weg", ENTFERNWEGE)
async def test_neue_einladung_holt_zurueck(db, leute, in_gruppen, weg) -> None:  # noqa: F811
    wer, _ = in_gruppen
    await ENTFERNWEGE[weg](db, leute, wer)
    _, neuer_link = await _gruppe(db, leute["admin"], 1, KURS, datetime.now(timezone.utc) + timedelta(minutes=1))
    await link_einloesen(db, neuer_link, wer)
    assert await _liest(db, wer, KURS)


@pytest.mark.parametrize("weg", ENTFERNWEGE)
async def test_gesperrte_lektion_schliesst_sich_wieder(db, leute, kurs: Course, weg) -> None:  # noqa: F811
    """The group of a lock is a usergroup too: without the place the lesson is locked again."""
    wer = leute["mitglied"]
    usergroup_id, link = await _gruppe(db, leute["admin"], 1, KURS)
    db.add(UserGroupResource(usergroup_id=usergroup_id, resource_uuid=LEKTION, org_id=1))
    await db.commit()
    await link_einloesen(db, link, wer)
    assert not await is_locked_for_user("restricted", LEKTION, 1, wer, db)

    await ENTFERNWEGE[weg](db, leute, wer)

    assert await is_locked_for_user("restricted", LEKTION, 1, wer, db)


async def test_stapel_vermerkt_nur_wer_mitglied_war(db, leute) -> None:  # noqa: F811
    """Twice in the batch counts once; an id that is no member gets no note."""
    ids = [leute["mitglied"].id, leute["mitglied"].id, leute["fremd"].id]
    antwort = await remove_batch_users_from_org(_request(), 1, ids, db, leute["admin"])
    assert antwort == {"detail": "1 user(s) removed from org"}
    assert (await db.execute(select(LearningEntfernung.user_id))).scalars().all() == [leute["mitglied"].id]
    assert (await db.execute(select(func.count()).select_from(UserOrganization).where(
        UserOrganization.user_id == leute["fremd"].id))).scalar_one() == 1


# --- What ends besides, and who may end it ----------------------------------------------------


@pytest.mark.parametrize("weg", ENTFERNWEGE)
async def test_beteiligung_an_allem_endet(db, leute, weg) -> None:  # noqa: F811
    """Podcasts, folders, media and boards carry authors like courses do."""
    wer = await _doppelmitglied(db, CREATOR)
    uuids: dict[int, list[str]] = {1: [], 2: []}
    for org_id in uuids:
        for modell, feld in ((Podcast, "podcast_uuid"), (Folder, "folder_uuid"), (Media, "media_uuid"),
                             (Board, "board_uuid")):
            uuid = f"{feld.removesuffix('uuid')}00000000-0000-4000-8000-00000000001{org_id}"
            db.add(modell(name="Muster", public=False, org_id=org_id, **{feld: uuid}))
            await _beteiligt(db, wer.id, CREATOR, uuid=uuid)
            uuids[org_id].append(uuid)

    await ENTFERNWEGE[weg](db, leute, wer)

    assert [await _eintraege(db, wer.id, uuid) for uuid in uuids[1]] == [[]] * 4
    assert [await _eintraege(db, wer.id, uuid) for uuid in uuids[2]] == [[(CREATOR, ACTIVE)]] * 4


@pytest.mark.parametrize("weg", ENTFERNWEGE)
async def test_mitgliedschaft_an_boards_endet(db, leute, weg) -> None:  # noqa: F811
    wer = await _konto(db, 45, "an-boards", (1, 4), (2, 4))
    for board_id, org_id in ((1, 1), (2, 1), (3, 2)):
        db.add(Board(id=board_id, name="Muster", org_id=org_id, board_uuid=f"board_{board_id}"))
        db.add(BoardMember(board_id=board_id, user_id=wer.id, role="editor"))
    db.add(BoardMember(board_id=1, user_id=leute["admin"].id, role="owner"))
    await db.commit()

    await ENTFERNWEGE[weg](db, leute, wer)

    uebrig = await db.execute(select(BoardMember.board_id, BoardMember.user_id).order_by(BoardMember.board_id))
    assert [tuple(z) for z in uebrig.all()] == [(1, leute["admin"].id), (3, wer.id)]


@pytest.mark.parametrize("wer", ["kursleiter", "maintainer", "admin"])
async def test_leitende_entfernen_sich_selbst(db, leute, wer) -> None:  # noqa: F811
    """As by leaving: older links stay good. The last Admin and Root stay, whoever asks."""
    ich = leute[wer]
    await _beteiligt(db, ich.id, MAINTAINER)
    _, link = await _gruppe(db, leute["admin"], 1, KURS)
    if wer == "admin":
        with pytest.raises(Verweigert) as fehler:
            await person_entfernen(db, ich, 1, ich.id)
        assert fehler.value.text == LETZTER_ADMIN
        await _konto(db, 46, "admin-zwei", (1, 1))

    await person_entfernen(db, ich, 1, ich.id)

    assert await _eintraege(db, ich.id) == []
    assert await _protokoll(db) != []
    await link_einloesen(db, link, ich)
    assert await _liest(db, ich, KURS)


async def test_leitung_ohne_rolle_entfernt_hier_niemanden(db, leute) -> None:  # noqa: F811
    for ziel in ("leitung", "mitglied"):
        with pytest.raises(Verweigert):
            await person_entfernen(db, leute["leitung"], 1, leute[ziel].id)


def test_alle_traeger_von_beteiligungen_sind_erfasst() -> None:
    assert {spalte.key for spalte in TRAEGER} == {
        art.uuid_field for art in RESOURCE_CONFIGS.values() if art.supports_authorship
    }


@pytest.mark.parametrize("weg", ENTFERNWEGE)
async def test_ende_der_leitung_steht_im_protokoll(db, leute, kurs: Course, weg) -> None:  # noqa: F811
    """Once per course, with the acting person; contributing and other providers are not logged."""
    wer = await _doppelmitglied(db)
    await _beteiligt(db, wer.id, MAINTAINER)
    await ENTFERNWEGE[weg](db, leute, wer)
    akteur = wer if weg == "selbst" else leute["admin"]
    erwartet = [(kurs.id, "leitung", wer.id, "MAINTAINER", None, akteur.id)]
    if weg == "alle":
        erwartet.insert(0, (kurs.id, "leitung", leute["leitung"].id, "MAINTAINER", None, akteur.id))
    assert sorted(await _protokoll(db)) == sorted(erwartet)


@pytest.mark.parametrize("akteur", ["kursleiter", "maintainer"])
async def test_kursleiter_entfernt_keine_leitung(db, leute, akteur) -> None:  # noqa: F811
    wer = leute[akteur]
    with pytest.raises(Verweigert) as fehler:
        await person_entfernen(db, wer, 1, leute["leitung"].id)
    assert fehler.value.text == "Diese Person leitet Kurse. Entfernen kann sie nur ein Admin."
    assert await _eintraege(db, leute["leitung"].id) == [(MAINTAINER, ACTIVE)]

    # Leading a course of another provider does not count here.
    anderswo = await _konto(db, 44, "leitet-b", (1, 4), (2, 4))
    await _beteiligt(db, anderswo.id, MAINTAINER, uuid=KURS_B)
    for ziel in (leute["mitwirkend"], anderswo):
        await person_entfernen(db, wer, 1, ziel.id)
    assert await _eintraege(db, leute["mitwirkend"].id) == []

    await person_entfernen(db, leute["admin"], 1, leute["leitung"].id)
    assert await _eintraege(db, leute["leitung"].id) == []


def _andere_wege(db, wer: PublicUser, ziel: PublicUser) -> list:
    """LearnHouse's own ways to remove someone, by ``wer``."""
    return [
        lambda: remove_user_from_org(_request(), 1, ziel.id, db, wer),
        lambda: remove_batch_users_from_org(_request(), 1, [ziel.id], db, wer),
        lambda: remove_all_users_from_org(_request(), 1, db, wer),
        lambda: remove_user_from_org_admin(APITokenUser(org_id=1, created_by_user_id=wer.id), ziel.id, db),
    ]


@pytest.mark.parametrize("akteur", ["kursleiter", "maintainer"])
async def test_auf_keinem_weg_ohne_admin(db, leute, akteur) -> None:  # noqa: F811
    for weg in _andere_wege(db, leute[akteur], leute["leitung"]):
        with pytest.raises(HTTPException) as fehler:
            await weg()
        assert fehler.value.status_code == 403
    assert await _eintraege(db, leute["leitung"].id) == [(MAINTAINER, ACTIVE)]
    assert await _eintraege(db, leute["mitwirkend"].id) == [(CONTRIBUTOR, ACTIVE)]


async def test_role_2_entfernt_weiter_wen_kein_kurs_braucht(db, leute) -> None:  # noqa: F811
    for nummer in (0, 1, 3):
        ziel = await _konto(db, 50 + nummer, f"mitglied-{nummer}", (1, 4))
        assert "removed" in str(await _andere_wege(db, leute["maintainer"], ziel)[nummer]())

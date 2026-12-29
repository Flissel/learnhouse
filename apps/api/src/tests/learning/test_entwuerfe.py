"""An unpublished lesson is read only by those who may change the course, and files of lessons that
are not public stay out of shared caches."""

from __future__ import annotations

from io import BytesIO
from unittest.mock import AsyncMock, patch

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from src.core.events.database import get_db_session
from src.db.courses.activities import Activity, ActivityLockType
from src.db.courses.chapters import Chapter, ChapterUpdate, LockType
from src.db.podcasts.episodes import PodcastEpisode
from src.db.podcasts.podcasts import Podcast
from src.db.users import APITokenUser
from src.routers import content_files, local_content, stream
from src.security.auth import get_current_user
from src.services.courses.activities.activities import get_activity, get_activityby_id, get_editor_bootstrap
from src.services.courses.activities.assignments import (
    create_assignment_submission,
    read_user_assignment_task_submissions_me_batch,
)
from src.services.courses.chapters import get_chapter, get_course_chapters, update_chapter
from src.tests.learning.test_alle_nur_lesen import (  # noqa: F401  (fixtures)
    DARF_AENDERN,
    INHALT,
    LEKTION,
    _fassungen,
    _status,
    bestand,
    kurs,
    leute,
)
from src.tests.learning.test_sichtbarkeit import KURS, _request
from src.tests.learning.test_sperre_aufgaben_chat import (  # noqa: F401  (fixtures)
    _abgabestand,
    _antworten,
    _aufgaben_wege,
    _hochladen,
    aufgabe,
    ohne_nebenwege,
)
from src.tests.security.test_kursdateien_sichtbarkeit import unbezahlt  # noqa: F401  (fixture)

NUR_LESEN = ("teilnehmend_a", "teilnehmend_b", "lehrkraft_gruppe")


@pytest.fixture
async def entwurf(db, bestand):  # noqa: F811
    (await db.get(Activity, 1)).published = False
    await db.commit()
    return bestand


async def _einzeln(db, user) -> dict[str, int]:
    """Status of each way to one lesson; whoever gets it gets its content."""
    async def inhalt(aufruf, lesen=lambda a: a) -> None:
        assert lesen(await aufruf).content == INHALT

    return {
        "uuid": await _status(inhalt(get_activity(_request(), LEKTION, user, db))),
        "nummer": await _status(inhalt(get_activityby_id(_request(), 1, user, db))),
        "editor": await _status(inhalt(get_editor_bootstrap(_request(), LEKTION, user, db), lambda e: e.activity)),
    }


async def test_entwurf_einzeln_nur_mit_aenderungsrecht(db, entwurf) -> None:
    for wer in (*NUR_LESEN, *DARF_AENDERN):
        wege = await _einzeln(db, entwurf[wer])
        assert set(wege.values()) == {200 if wer in DARF_AENDERN else 404}, (wer, wege)


async def test_veroeffentlichte_lektion_bleibt_lesbar(db, bestand) -> None:  # noqa: F811
    for wer in (*NUR_LESEN, *DARF_AENDERN):
        assert set((await _einzeln(db, bestand[wer])).values()) == {200}, wer


async def test_entwurf_ohne_anmeldung_im_oeffentlichen_kurs(db, kurs, entwurf) -> None:  # noqa: F811
    kurs.public = True
    await db.commit()
    assert set((await _einzeln(db, entwurf["anonym"])).values()) == {404}
    assert (await get_chapter(_request(), 1, entwurf["anonym"], db)).activities == []


async def test_entwurf_fehlt_in_den_listen(db, kurs, entwurf) -> None:  # noqa: F811
    for wer in (*NUR_LESEN, *DARF_AENDERN):
        erwartet = [INHALT] if wer in DARF_AENDERN else []
        kapitel = await get_chapter(_request(), 1, entwurf[wer], db)
        assert [a.content for a in kapitel.activities] == erwartet, wer
        [aus_kurs] = await get_course_chapters(
            _request(), kurs.id, db, entwurf[wer], with_unpublished_activities=False)
        assert aus_kurs.activities == [], wer
    geaendert = await update_chapter(_request(), ChapterUpdate(name="Neu"), 1, entwurf["autorin"], db)
    assert len(geaendert.activities) == 1


async def test_fassungen_eines_entwurfs(db, entwurf) -> None:
    for wer in ("teilnehmend_a", "lehrkraft_gruppe"):
        assert await _status(_fassungen(db, entwurf[wer])) == 403, wer
    for wer in ("autorin", "admin_a"):
        assert await _fassungen(db, entwurf[wer]) == {True}, wer


@pytest.mark.parametrize("rechte, status", [
    ({"action_read": True, "action_update": True}, 200), ({"action_read": True}, 404),
])
async def test_schluessel_liest_entwuerfe_mit_bearbeitungsrecht(db, org, entwurf, rechte, status) -> None:
    schluessel = APITokenUser(org_id=org.id, token_name="t", created_by_user_id=22, rights={"courses": rechte})
    assert set((await _einzeln(db, schluessel)).values()) == {status}
    assert len((await get_chapter(_request(), 1, schluessel, db)).activities) == (status == 200)


async def test_aufgabe_eines_entwurfs(db, aufgabe, entwurf, ohne_nebenwege) -> None:  # noqa: F811
    for wer in (*NUR_LESEN, *DARF_AENDERN):
        wege = await _aufgaben_wege(db, entwurf[wer])
        assert set(wege.values()) == {200 if wer in DARF_AENDERN else 403}, (wer, wege)
    user = entwurf["lehrkraft_gruppe"]
    for abgeben in (_antworten(db, user), _hochladen(db, user),
                    create_assignment_submission(_request(), "assignment_a", user, db)):
        assert await _status(abgeben) == 403
    assert await _abgabestand(db, 23) == (0, 0, 0)
    assert await read_user_assignment_task_submissions_me_batch(_request(), "assignment_a", user, db) == {}


# Caches ---------------------------------------------------------------------

LEKTIONSDATEI = f"orgs/org_test/courses/{KURS}/activities/{LEKTION}"
KURSBILD = f"orgs/org_test/courses/{KURS}/thumbnails/bild.png"
ABGABE = f"{LEKTIONSDATEI}/assignments/assignment_a/tasks/task_a/subs/11111111-1111-4111-8111-111111111111_submission.pdf"


async def _cache(db, user, router, methode: str, pfad: str) -> str:
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides = {get_db_session: lambda: db, get_current_user: lambda: user}
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        antwort = await client.request(methode, pfad)
    assert antwort.status_code == 200, (methode, pfad, antwort.text)
    return antwort.headers["cache-control"].split(",")[0]


async def _datei_cache(db, user, tmp_path, pfad: str) -> set[str]:
    """What both ``/content`` routers answer; the storage client and the folder are replaced."""
    ziel = tmp_path / pfad
    ziel.parent.mkdir(parents=True, exist_ok=True)
    ziel.write_bytes(b"x")
    with patch.object(local_content, "CONTENT_DIR", tmp_path), \
         patch.object(content_files, "_validate_content_path", side_effect=lambda p: p), \
         patch.object(content_files, "get_storage_client") as speicher:
        speicher.return_value.head_object.return_value = {"ContentLength": 1}
        speicher.return_value.get_object.side_effect = lambda **_: {"Body": BytesIO(b"x")}
        return {await _cache(db, user, r.router, m, f"/content/{pfad}")
                for r in (local_content, content_files) for m in ("GET", "HEAD")}


async def _ein_byte(*args):
    yield b"x"


async def _strom_cache(db, user) -> dict[str, str]:
    ort = f"org_test/{KURS}/{LEKTION}"
    wege = [("GET", f"/video/{ort}/v.mp4"), ("HEAD", f"/video/{ort}/v.mp4"), ("GET", f"/hls/{ort}/v360p/s.ts"),
            ("GET", f"/block-hls/{ort}/block_x/v360p/s.ts"), ("GET", f"/block/audio/{ort}/block_x/t.mp3"),
            ("HEAD", f"/block/audio/{ort}/block_x/t.mp3"), ("GET", f"/block/{ort}/block_x/v.mp4"),
            ("HEAD", f"/block/{ort}/block_x/v.mp4")]
    with patch.object(stream, "get_file_info", return_value=(1, "video/mp4", True)), \
         patch.object(stream, "read_file_content", return_value=b"x"), \
         patch.object(stream, "stream_video_file", _ein_byte), \
         patch.object(stream, "is_s3_enabled", return_value=False):
        return {f"{m} {p.split('/org_test')[0]}": await _cache(db, user, stream.router, m, p) for m, p in wege}


@pytest.mark.parametrize("oeffentlich, regel", [(False, "private"), (True, "public")])
async def test_zwischenspeicher_nach_kurs(db, kurs, bestand, tmp_path, oeffentlich, regel) -> None:  # noqa: F811
    kurs.public = oeffentlich
    await db.commit()
    user = bestand["teilnehmend_a"]
    assert await _datei_cache(db, user, tmp_path, f"{LEKTIONSDATEI}/video/v.mp4") == {regel}
    strom = await _strom_cache(db, user)
    assert len(strom) == 8 and set(strom.values()) == {regel}, strom
    assert await _datei_cache(db, user, tmp_path, KURSBILD) == {"public"}


async def test_abgaben_nie_in_gemeinsamen_speichern(db, kurs, bestand, tmp_path) -> None:  # noqa: F811
    kurs.public = True
    await db.commit()
    with patch.object(local_content, "enforce_submission_file_access", new_callable=AsyncMock), \
         patch.object(content_files, "enforce_submission_file_access", new_callable=AsyncMock):
        assert await _datei_cache(db, bestand["admin_a"], tmp_path, ABGABE) == {"private"}


def _kapitel_gesperrt(kurs, kapitel, lektion) -> None:  # noqa: F811
    kapitel.lock_type = LockType.RESTRICTED


def _lektion_gesperrt(kurs, kapitel, lektion) -> None:  # noqa: F811
    lektion.lock_type = ActivityLockType.RESTRICTED


def _nur_mit_anmeldung(kurs, kapitel, lektion) -> None:  # noqa: F811
    lektion.lock_type = ActivityLockType.AUTHENTICATED


def _lektion_entwurf(kurs, kapitel, lektion) -> None:  # noqa: F811
    lektion.published = False


def _kurs_entwurf(kurs, kapitel, lektion) -> None:  # noqa: F811
    kurs.published = False


async def _lektion_cache(db, user, tmp_path) -> set[str]:
    return await _datei_cache(db, user, tmp_path, f"{LEKTIONSDATEI}/video/v.mp4") | set(
        (await _strom_cache(db, user)).values())


@pytest.mark.parametrize("wer, aendern", [
    ("admin_a", _kapitel_gesperrt), ("admin_a", _lektion_gesperrt), ("autorin", _lektion_gesperrt),
    ("teilnehmend_a", _nur_mit_anmeldung), ("autorin", _lektion_entwurf), ("admin_a", _kurs_entwurf),
])
async def test_geschuetzte_lektion_im_oeffentlichen_kurs(db, kurs, bestand, tmp_path, wer, aendern) -> None:  # noqa: F811
    """Those who may see it get it, but no shared cache keeps it for the others."""
    kurs.public = True
    aendern(kurs, await db.get(Chapter, 1), await db.get(Activity, 1))
    await db.commit()
    assert await _lektion_cache(db, bestand[wer], tmp_path) == {"private"}


async def test_bezahlte_lektion_im_oeffentlichen_kurs(db, kurs, bestand, tmp_path, unbezahlt) -> None:  # noqa: F811
    kurs.public = True
    await db.commit()
    assert await _lektion_cache(db, bestand["autorin"], tmp_path) == {"private"}


async def test_offene_lektion_ohne_anmeldung(db, kurs, bestand, tmp_path) -> None:  # noqa: F811
    kurs.public = True
    await db.commit()
    assert await _lektion_cache(db, bestand["anonym"], tmp_path) == {"public"}


@pytest.mark.parametrize("oeffentlich, regel", [(False, "private"), (True, "public")])
async def test_podcast(db, org, bestand, tmp_path, oeffentlich, regel) -> None:  # noqa: F811
    db.add(Podcast(id=1, name="P", description="", public=oeffentlich, published=True, org_id=org.id,
                   podcast_uuid="podcast_a", creation_date="", update_date=""))
    db.add(PodcastEpisode(id=1, title="F", podcast_id=1, org_id=org.id, episode_uuid="episode_a", published=True))
    await db.commit()
    schluessel = APITokenUser(org_id=org.id, token_name="t", created_by_user_id=22, rights={})
    for user in (bestand["teilnehmend_a"], schluessel):
        assert await _datei_cache(
            db, user, tmp_path, "orgs/org_test/podcasts/podcast_a/episodes/episode_a/audio/t.mp3") == {regel}
    with patch.object(stream, "get_file_info", return_value=(1, "audio/mpeg", True)), \
         patch.object(stream, "stream_video_file", _ein_byte), \
         patch.object(stream, "is_s3_enabled", return_value=False):
        assert {await _cache(db, bestand["teilnehmend_a"], stream.router, m,
                             "/audio/org_test/podcast_a/episode_a/t.mp3") for m in ("GET", "HEAD")} == {regel}


async def test_medien_und_anbieterdateien(db, bestand, tmp_path) -> None:  # noqa: F811
    user = bestand["teilnehmend_a"]
    with patch("src.security.rbac.check_resource_access", new_callable=AsyncMock) as pruefung:
        assert await _datei_cache(db, user, tmp_path, "orgs/org_test/media/media_a/bild.png") == {"private"}
    assert pruefung.await_count == 4
    for pfad in ("orgs/org_test/logos/logo.png", "users/user_a/avatars/bild.png", KURSBILD):
        assert await _datei_cache(db, user, tmp_path, pfad) == {"public"}, pfad

"""The lesson lock on the ways that go past the lesson itself: assignments and the course chat."""

from __future__ import annotations

from datetime import datetime
from io import BytesIO
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest
from fastapi import UploadFile
from sqlalchemy import delete, event
from sqlmodel import select

from src.db.course_embeddings import CourseEmbedding
from src.db.courses.activities import Activity, ActivityLockType
from src.db.courses.assignments import (
    Assignment,
    AssignmentTask,
    AssignmentTaskSubmission,
    AssignmentTaskSubmissionUpdate,
    AssignmentTaskTypeEnum,
    AssignmentUserSubmission,
    AssignmentUserSubmissionCreate,
    AssignmentUserSubmissionStatus,
    GradingTypeEnum,
)
from src.db.courses.chapter_activities import ChapterActivity
from src.db.courses.chapters import Chapter, LockType
from src.db.courses.courses import Course
from src.db.trail_steps import TrailStep
from src.db.usergroup_resources import UserGroupResource
from src.db.usergroup_user import UserGroupUser
from src.db.usergroups import UserGroup
from src.db.users import APITokenUser
from src.routers.ai import rag
from src.services.ai.rag import query_service
from src.services.courses.activities import assignments
from src.services.courses.activities.assignments import (
    create_assignment_submission,
    get_assignments_from_course,
    get_grade_assignment_submission,
    handle_assignment_task_submission,
    put_assignment_task_submission_file,
    read_assignment,
    read_assignment_from_activity_uuid,
    read_assignment_task,
    read_assignment_tasks,
    read_user_assignment_submissions_me,
    read_user_assignment_task_submissions_me,
    read_user_assignment_task_submissions_me_batch,
    retry_assignment_submission,
    update_assignment_submission,
)
from src.services.learning.sichtbarkeit import SICHT_BESTIMMTE, sicht_setzen
from src.tests.learning.test_alle_nur_lesen import (  # noqa: F401  (fixtures)
    LEKTION,
    _status,
    bestand,
    kurs,
    leute,
)
from src.tests.learning.test_sichtbarkeit import KURS, _request

DARF_LESEN = ("lehrkraft_gruppe", "autorin", "admin_a")  # lehrkraft_gruppe is in the group of the lock


@pytest.fixture
async def aufgabe(db, org, kurs, bestand):  # noqa: F811
    """An assignment with one task in the lesson; person 11 (teilnehmend_a) has handed it in."""
    now = str(datetime.now())
    db.add(Assignment(id=1, title="Aufgabe", description="", due_date="", published=True,
                      grading_type=GradingTypeEnum.NUMERIC, org_id=org.id, course_id=kurs.id, chapter_id=1,
                      activity_id=1, assignment_uuid="assignment_a", creation_date=now, update_date=now))
    await db.commit()
    db.add(AssignmentTask(id=1, title="Frage", description="", hint="", contents={}, max_grade_value=1,
                          assignment_type=AssignmentTaskTypeEnum.QUIZ, assignment_id=1, org_id=org.id,
                          course_id=kurs.id, chapter_id=1, activity_id=1, assignment_task_uuid="task_a",
                          creation_date=now, update_date=now))
    await db.commit()
    db.add(AssignmentTaskSubmission(
        assignment_task_submission_uuid="tasksubmission_11", task_submission={"antwort": 1}, grade=1,
        task_submission_grade_feedback="", assignment_type=AssignmentTaskTypeEnum.QUIZ, user_id=11, activity_id=1,
        course_id=kurs.id, chapter_id=1, assignment_task_id=1, creation_date=now, update_date=now))
    db.add(AssignmentUserSubmission(user_id=11, assignment_id=1, grade=1, creation_date=now, update_date=now,
                                    assignmentusersubmission_uuid="assignmentusersubmission_11"))
    await db.commit()
    return bestand


async def _sperren(db, org_id: int, zeile) -> None:
    """Lock the chapter or the lesson for a second group; the course itself is linked to none."""
    now = str(datetime.now())
    ist_kapitel = isinstance(zeile, Chapter)
    zeile.lock_type = LockType.RESTRICTED if ist_kapitel else ActivityLockType.RESTRICTED
    db.add(UserGroup(id=2, name="Sperrgruppe", description="", org_id=org_id, usergroup_uuid="usergroup_sperre",
                     creation_date=now, update_date=now))
    await db.execute(delete(UserGroupResource).where(UserGroupResource.resource_uuid == KURS))
    await db.commit()
    db.add(UserGroupResource(usergroup_id=2, org_id=org_id,
                             resource_uuid=zeile.chapter_uuid if ist_kapitel else zeile.activity_uuid,
                             creation_date=now, update_date=now))
    db.add(UserGroupUser(usergroup_id=2, user_id=23, org_id=org_id, creation_date=now, update_date=now))
    await db.commit()


# Assignments ----------------------------------------------------------------


async def _aufgaben_wege(db, user) -> dict[str, int]:
    liste = await get_assignments_from_course(_request(), KURS, user, db)
    return {
        "aufgabe": await _status(read_assignment(_request(), "assignment_a", user, db)),
        "zur_lektion": await _status(read_assignment_from_activity_uuid(_request(), LEKTION, user, db)),
        "fragen": await _status(read_assignment_tasks(_request(), "assignment_a", user, db)),
        "frage": await _status(read_assignment_task(_request(), "task_a", user, db)),
        "liste": 200 if [a.assignment_uuid for a in liste] == ["assignment_a"] else 403,
    }


@pytest.mark.parametrize("gesperrt", [Chapter, Activity])
async def test_gesperrte_aufgabe_auf_jedem_leseweg(db, org, aufgabe, gesperrt) -> None:
    await _sperren(db, org.id, await db.get(gesperrt, 1))
    for wer, status in [(w, 403) for w in ("teilnehmend_a", "teilnehmend_b")] + [(w, 200) for w in DARF_LESEN]:
        wege = await _aufgaben_wege(db, aufgabe[wer])
        assert set(wege.values()) == {status}, (wer, wege)


async def test_offene_aufgabe_bleibt_lesbar(db, aufgabe) -> None:
    for wer in ("teilnehmend_a", "teilnehmend_b", *DARF_LESEN):
        assert set((await _aufgaben_wege(db, aufgabe[wer])).values()) == {200}, wer


async def test_liste_laesst_nur_die_gesperrte_weg(db, org, kurs, aufgabe) -> None:  # noqa: F811
    now = str(datetime.now())
    db.add(Activity(id=2, name="Offen", activity_type="TYPE_ASSIGNMENT", activity_sub_type="SUBTYPE_ASSIGNMENT_ANY",
                    content={}, published=True, org_id=org.id, course_id=kurs.id, activity_uuid="activity_offen",
                    creation_date=now, update_date=now))
    await db.commit()
    db.add(Assignment(id=2, title="Offen", description="", due_date="", published=True,
                      grading_type=GradingTypeEnum.NUMERIC, org_id=org.id, course_id=kurs.id, chapter_id=1,
                      activity_id=2, assignment_uuid="assignment_offen", creation_date=now, update_date=now))
    await db.commit()
    await _sperren(db, org.id, await db.get(Activity, 1))

    liste = await get_assignments_from_course(_request(), KURS, aufgabe["teilnehmend_a"], db)
    assert [a.assignment_uuid for a in liste] == ["assignment_offen"]


async def test_eigene_abgabe_bleibt_lesbar(db, org, aufgabe) -> None:
    await _sperren(db, org.id, await db.get(Activity, 1))
    user = aufgabe["teilnehmend_a"]

    einzeln = await read_user_assignment_task_submissions_me(_request(), "task_a", user, db)
    alle = await read_user_assignment_task_submissions_me_batch(_request(), "assignment_a", user, db)
    assert einzeln.task_submission == alle["task_a"].task_submission == {"antwort": 1}
    [abgabe] = await read_user_assignment_submissions_me(_request(), "assignment_a", user, db)
    assert abgabe.grade == 1
    assert (await get_grade_assignment_submission(_request(), 11, "assignment_a", user, db))["grade"] == 1


async def test_schluessel_fuer_aufgaben_liest_weiter(db, org, aufgabe) -> None:
    """Such a key acts as an instructor, whatever became of the person who made it."""
    await _sperren(db, org.id, await db.get(Activity, 1))
    schluessel = APITokenUser(org_id=org.id, token_name="t", created_by_user_id=11,
                              rights={"assignments": {"action_read": True}})
    assert set((await _aufgaben_wege(db, schluessel)).values()) == {200}


@pytest.fixture
def ohne_nebenwege():
    """No analytics, webhooks, audit rows (they open a session of their own) or files on disk."""
    with patch.object(assignments, "track", new_callable=AsyncMock), \
         patch.object(assignments, "dispatch_webhooks", new_callable=AsyncMock), \
         patch.object(assignments, "record_audit_event", new_callable=AsyncMock), \
         patch.object(assignments, "upload_submission_file", new=AsyncMock(return_value="datei")) as ablage:
        yield ablage


async def _bewertet(db) -> None:
    """What was handed in is graded and may be tried again."""
    (await db.get(Assignment, 1)).allow_retries = True
    for abgabe in (await db.execute(select(AssignmentUserSubmission))).scalars().all():
        abgabe.submission_status = AssignmentUserSubmissionStatus.GRADED
    await db.commit()


async def _antworten(db, user):
    return await handle_assignment_task_submission(
        _request(), "task_a", AssignmentTaskSubmissionUpdate(task_submission={"antwort": 2}), user, db)


async def _hochladen(db, user):
    return await put_assignment_task_submission_file(
        _request(), db, "task_a", user, UploadFile(BytesIO(b"x"), filename="a.pdf"))


async def _abgabestand(db, user_id: int) -> tuple[int, int, int]:
    return tuple([
        len((await db.execute(select(modell).where(modell.user_id == user_id))).scalars().all())
        for modell in (AssignmentTaskSubmission, AssignmentUserSubmission, TrailStep)
    ])


@pytest.mark.parametrize("gesperrt", [Chapter, Activity])
async def test_gesperrte_aufgabe_nimmt_nichts_an(db, org, aufgabe, ohne_nebenwege, gesperrt) -> None:
    await _sperren(db, org.id, await db.get(gesperrt, 1))
    for wer, user_id in (("teilnehmend_b", 12), ("lehrkraft_fremd", 24)):
        user = aufgabe[wer]
        assert user.id == user_id
        assert await _status(_antworten(db, user)) == 403, wer
        assert await _status(_hochladen(db, user)) == 403, wer
        assert await _status(create_assignment_submission(_request(), "assignment_a", user, db)) == 403, wer
        assert await _abgabestand(db, user_id) == (0, 0, 0), wer
        assert await _status(get_grade_assignment_submission(_request(), user_id, "assignment_a", user, db)) == 404
    ohne_nebenwege.assert_not_called()


async def test_gesperrte_aufgabe_nicht_wiederholbar(db, org, aufgabe, ohne_nebenwege) -> None:
    """The old submission and its grade stay as they were, and readable."""
    await _bewertet(db)
    await _sperren(db, org.id, await db.get(Activity, 1))
    user = aufgabe["teilnehmend_a"]

    assert await _status(retry_assignment_submission(_request(), "assignment_a", user, db)) == 403
    assert await _abgabestand(db, 11) == (1, 1, 0)
    assert (await get_grade_assignment_submission(_request(), 11, "assignment_a", user, db))["grade"] == 1


@pytest.mark.parametrize("gesperrt", [None, Chapter, Activity])
async def test_eigene_abgabe_nur_bei_offener_lektion_aenderbar(db, org, aufgabe, gesperrt) -> None:
    if gesperrt is not None:
        await _sperren(db, org.id, await db.get(gesperrt, 1))

    async def aendern(user) -> int:
        return await _status(update_assignment_submission(
            _request(), 11, "assignment_a", AssignmentUserSubmissionCreate(assignment_id=1), user, db))

    abgabe = (await db.execute(select(AssignmentUserSubmission))).scalars().one()
    vorher = abgabe.update_date
    assert await aendern(aufgabe["teilnehmend_a"]) == (200 if gesperrt is None else 403)
    await db.refresh(abgabe)
    assert (abgabe.update_date == vorher) is (gesperrt is not None)
    assert await aendern(aufgabe["teilnehmend_b"]) == 403  # somebody else's, as before
    assert await aendern(aufgabe["admin_a"]) == 200


async def test_offene_aufgabe_nimmt_abgaben_an(db, aufgabe, ohne_nebenwege) -> None:
    user = aufgabe["lehrkraft_fremd"]
    assert (await _antworten(db, user)).task_submission == {"antwort": 2}
    assert await _hochladen(db, user) == {"file_uuid": "datei"}
    await create_assignment_submission(_request(), "assignment_a", user, db)
    assert await _abgabestand(db, 24) == (1, 1, 1)

    await _bewertet(db)
    assert await _status(retry_assignment_submission(_request(), "assignment_a", user, db)) == 200
    assert await _abgabestand(db, 24) == (0, 1, 1)


async def test_gruppe_der_sperre_gibt_weiter_ab(db, org, aufgabe, ohne_nebenwege) -> None:
    await _sperren(db, org.id, await db.get(Activity, 1))
    for wer, user_id in (("lehrkraft_gruppe", 23), ("autorin", 21)):
        await _antworten(db, aufgabe[wer])
        await _hochladen(db, aufgabe[wer])
        await create_assignment_submission(_request(), "assignment_a", aufgabe[wer], db)
        assert await _abgabestand(db, user_id) == (1, 1, 1), wer


async def test_sammelabruf_nennt_keine_gesperrten_fragen(db, org, kurs, aufgabe) -> None:  # noqa: F811
    """Person 11 answered the first task only; the second one is not to be named."""
    now = str(datetime.now())
    db.add(AssignmentTask(id=2, title="Zweite", description="", hint="", contents={}, max_grade_value=1,
                          assignment_type=AssignmentTaskTypeEnum.QUIZ, assignment_id=1, org_id=org.id,
                          course_id=kurs.id, chapter_id=1, activity_id=1, assignment_task_uuid="task_b",
                          creation_date=now, update_date=now))
    await db.commit()

    async def genannt(wer) -> set[str]:
        return set(await read_user_assignment_task_submissions_me_batch(
            _request(), "assignment_a", aufgabe[wer], db))

    assert await genannt("teilnehmend_a") == await genannt("teilnehmend_b") == {"task_a", "task_b"}
    await _sperren(db, org.id, await db.get(Activity, 1))
    assert await genannt("teilnehmend_a") == {"task_a"}
    assert await genannt("teilnehmend_b") == set()
    for wer in DARF_LESEN:
        assert await genannt(wer) == {"task_a", "task_b"}, wer


async def test_schluessel_gibt_weiter_fuer_andere_ab(db, org, aufgabe, ohne_nebenwege) -> None:
    await _sperren(db, org.id, await db.get(Activity, 1))
    schluessel = APITokenUser(org_id=org.id, token_name="t", created_by_user_id=21,
                              rights={"assignments": {"action_create": True}})
    await create_assignment_submission(_request(), "assignment_a", schluessel, db, on_behalf_of_user_id=24)
    assert await _abgabestand(db, 24) == (0, 1, 1)


# Course chat ----------------------------------------------------------------


@pytest.fixture
async def suchbestand(db, engine, org, kurs, bestand):  # noqa: F811
    """Indexed: an open lesson, a locked one and a draft, and a lesson of a second course „bestimmte“.

    SQLite has no vector distance; the operator is swapped so that the rest of the search really runs."""
    now = str(datetime.now())
    db.add(Course(id=103, name="Kurs C", public=False, published=True, open_to_contributors=False,
                  org_id=org.id, course_uuid="course_c", creation_date=now, update_date=now))
    await db.commit()
    for nr, name, kurs_id, published in ((2, "gesperrt", kurs.id, True), (3, "entwurf", kurs.id, False),
                                         (4, "fremd", 103, True)):
        db.add(Activity(id=nr, name=name, activity_type="TYPE_DYNAMIC", activity_sub_type="SUBTYPE_DYNAMIC_PAGE",
                        content={}, published=published, org_id=org.id, course_id=kurs_id,
                        activity_uuid=f"activity_{name}", creation_date=now, update_date=now))
    db.add(UserGroupResource(usergroup_id=1, resource_uuid="course_c", org_id=org.id,
                             creation_date=now, update_date=now))
    await sicht_setzen(db, 103, SICHT_BESTIMMTE, None)
    await db.commit()
    db.add(ChapterActivity(order=2, chapter_id=1, activity_id=2, course_id=kurs.id, org_id=org.id,
                           creation_date=now, update_date=now))
    for nr, name, kurs_id in ((1, "offen", kurs.id), (2, "gesperrt", kurs.id), (3, "entwurf", kurs.id),
                              (4, "fremd", 103)):
        db.add(CourseEmbedding(org_id=org.id, course_id=kurs_id, activity_id=nr, activity_uuid=f"activity_{nr}",
                               source_type="dynamic_page", chunk_text=name, embedding=[0.0] * 768))
    await db.commit()
    await _sperren(db, org.id, await db.get(Activity, 2))

    def ohne_vektor(conn, cursor, statement, parameters, context, executemany):
        return statement.replace("<=>", "||"), parameters

    event.listen(engine.sync_engine, "before_cursor_execute", ohne_vektor, retval=True)
    return bestand


async def _chat(db, user, **ziel) -> set[str]:
    """What the search hands to the model; the model, the embedding and Redis are replaced."""
    with patch.object(rag, "reserve_ai_credit", new_callable=AsyncMock) as guthaben, \
         patch("src.services.security.rate_limiting.enforce_ai_rate_limit"), \
         patch.object(rag, "get_chat_session_history", return_value={"aichat_uuid": "c", "message_history": []}), \
         patch.object(query_service, "embed_single_text", new=AsyncMock(return_value=[0.0] * 768)), \
         patch.object(query_service, "model_for_tier", return_value="m"), \
         patch.object(query_service, "ask_ai_stream") as modell:
        try:
            await rag.api_rag_chat(_request(), rag.RAGChatRequest(message="?", **ziel), user, db)
        except Exception:
            guthaben.assert_not_called()  # refused before anything is spent
            modell.assert_not_called()
            raise
    text = modell.call_args.kwargs["text_reference"]
    return {teil.split("\n", 1)[1] for teil in text.split("\n\n---\n\n") if teil}


@pytest.mark.parametrize("wer, gefunden", [
    ("teilnehmend_a", {"offen"}),
    ("lehrkraft_gruppe", {"offen", "gesperrt"}),
    ("autorin", {"offen", "gesperrt", "entwurf"}),
    ("admin_a", {"offen", "gesperrt", "entwurf"}),
])
async def test_chat_sucht_nur_in_lesbaren_lektionen(db, suchbestand, wer, gefunden) -> None:
    assert await _chat(db, suchbestand[wer], course_uuid=KURS) == gefunden


async def test_chat_im_ganzen_anbieter_laesst_fremde_kurse_weg(db, org, suchbestand) -> None:
    db.add(UserGroupUser(usergroup_id=1, user_id=24, org_id=org.id, creation_date="", update_date=""))
    await db.commit()
    for wer, gefunden in (("lehrkraft_gruppe", {"offen", "gesperrt", "fremd"}),
                          ("autorin", {"offen", "gesperrt", "entwurf"}),
                          ("lehrkraft_fremd", {"offen", "fremd"}),
                          ("admin_a", {"offen", "gesperrt", "entwurf", "fremd"})):
        assert await _chat(db, suchbestand[wer], org_slug="test-org") == gefunden, wer


async def test_chat_verlangt_zugang_zum_kurs(db, suchbestand) -> None:
    for wer, ziel, status in (("autorin", "course_c", 403), ("teilnehmend_b", KURS, 403),
                              ("teilnehmend_a", "course_c", 200)):
        assert await _status(_chat(db, suchbestand[wer], course_uuid=ziel)) == status, (wer, ziel)


async def test_chat_ohne_lesbare_lektion_fragt_keinen_einbettungsdienst(db, suchbestand) -> None:
    with patch.object(query_service, "embed_single_text", new_callable=AsyncMock) as einbetten:
        ergebnis = await query_service.query_course_rag(
            "?", 1, db, course_id=101, activity_ids=[], withheld_activity_ids=[])
    assert ergebnis == {"context": "", "sources": []}
    einbetten.assert_not_called()


@pytest.fixture
def abrufer(monkeypatch):
    """Local Learning mode with its retriever replaced; a passage names its source document, never a lesson."""
    monkeypatch.setenv("LEARNHOUSE_LOCAL_LEARNING_MODE", "true")
    stelle = SimpleNamespace(source_id="q", source_revision=1, course_id="c", locator={}, metadata={},
                             content_hash="h", score=1.0, content="quelle")
    abrufer = SimpleNamespace(retrieve=AsyncMock(return_value=(stelle,)))
    monkeypatch.setattr("src.services.ai.rag.qdrant_retriever.get_qdrant_retriever", lambda: abrufer)
    return abrufer


async def _lokal(db, abrufer, user) -> bool:
    """Whether the retriever was asked; what it found reaches the model exactly then."""
    abrufer.retrieve.reset_mock()
    gefunden = await _chat(db, user, course_uuid=KURS)
    assert gefunden == ({"quelle"} if abrufer.retrieve.called else set())
    return abrufer.retrieve.called


async def test_lokaler_chat_schweigt_bei_vorenthaltener_lektion(db, suchbestand, abrufer) -> None:
    """lehrkraft_gruppe is in the group of the lock and misses only the draft."""
    for wer, gefragt in (("teilnehmend_a", False), ("lehrkraft_gruppe", True), ("autorin", True), ("admin_a", True)):
        assert await _lokal(db, abrufer, suchbestand[wer]) is gefragt, wer


async def test_lokaler_chat_ohne_kurs_sieht_keinen_kurs_durch(db, suchbestand, abrufer) -> None:
    """The local search answers per course only, so nothing is found and there is nothing to check."""
    with patch.object(rag, "readable_and_withheld_activity_ids", new_callable=AsyncMock) as pruefung:
        for wer in ("teilnehmend_a", "admin_a"):
            assert await _chat(db, suchbestand[wer], org_slug="test-org") == set(), wer
    pruefung.assert_not_called()
    abrufer.retrieve.assert_not_called()


async def test_lokaler_chat_laeuft_trotz_entwurf(db, suchbestand, abrufer) -> None:
    (await db.get(Activity, 2)).lock_type = ActivityLockType.PUBLIC
    await db.commit()
    assert await _lokal(db, abrufer, suchbestand["teilnehmend_a"])


async def test_lokaler_chat_ohne_lesbare_lektion(db, suchbestand, abrufer) -> None:
    for nr in (1, 2):
        lektion = await db.get(Activity, nr)
        lektion.published, lektion.lock_type = False, ActivityLockType.PUBLIC
    await db.commit()
    assert not await _lokal(db, abrufer, suchbestand["teilnehmend_a"])
    assert await _lokal(db, abrufer, suchbestand["autorin"])


@pytest.mark.parametrize("fehlt", ["activity_ids", "withheld_activity_ids"])
async def test_suche_verlangt_die_angaben_zum_leser(db, fehlt) -> None:
    angaben = {"activity_ids": [1], "withheld_activity_ids": []}
    del angaben[fehlt]
    with pytest.raises(TypeError, match=fehlt):
        await query_service.query_course_rag("?", 1, db, course_id=101, **angaben)
    with pytest.raises(TypeError, match=fehlt):
        await query_service.query_course_rag_stream("?", 1, db, [], course_id=101, **angaben)

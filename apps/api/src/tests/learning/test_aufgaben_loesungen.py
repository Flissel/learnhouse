"""Whoever may change a task reads it whole: what the editor loads, it writes back."""

from __future__ import annotations

from unittest.mock import AsyncMock, patch

import pytest
from sqlalchemy import select

from src.db.courses.assignments import (
    Assignment,
    AssignmentTask,
    AssignmentTaskSubmission,
    AssignmentTaskTypeEnum as Art,
    AssignmentTaskUpdate,
    AssignmentUserSubmission,
    AssignmentUserSubmissionStatus,
)
from src.db.courses.courses import Course
from src.db.users import AnonymousUser, APITokenUser
from src.services.courses.activities.assignments import (
    read_assignment,
    read_assignment_submissions,
    read_assignment_task,
    put_assignment_task_reference_file,
    read_assignment_tasks,
    update_assignment_task,
)
from src.services.courses.courses import get_course_meta
from src.tests.learning.test_alle_nur_lesen import bestand, kurs, leute  # noqa: F401  (fixtures)
from src.tests.learning.test_sichtbarkeit import KURS, _request
from src.tests.learning.test_sperre_aufgaben_chat import aufgabe  # noqa: F401  (fixture)

ANTWORT = {"answer": "4"}
# type -> what the task holds, what the learner answered; right each time, so a lost key costs the points
AUFGABEN = {
    Art.QUIZ: (
        {"questions": [{"questionUUID": "f1", "questionText": "2 + 2?", "options": [
            {"optionUUID": "o1", "text": "4", "assigned_right_answer": True},
            {"optionUUID": "o2", "text": "5", "assigned_right_answer": False}]}]},
        {"submissions": [{"questionUUID": "f1", "optionUUID": "o1", "answer": True}]},
    ),
    Art.FORM: (
        {"questions": [{"questionUUID": "f1", "questionText": "2 + 2 =", "blanks": [
            {"blankUUID": "b1", "placeholder": "?", "correctAnswer": "4"}]}]},
        {"submissions": [{"questionUUID": "f1", "blankUUID": "b1", "answer": "4"}]},
    ),
    Art.SHORT_ANSWER: ({"prompt": "2 + 2?", "correct_answers": ["4"], "explanation": "Zählen"}, ANTWORT),
    Art.NUMBER_ANSWER: ({"prompt": "2 + 2?", "correct_value": 4, "tolerance": 0, "explanation": "Zählen"}, ANTWORT),
    Art.CODE: (
        {"language_id": 71, "solution_code": "print(4)", "test_cases": [
            {"id": "t1", "hidden": True, "stdin": "2 2", "expectedStdout": "4"}]},
        {"source_code": "print(4)", "language_id": 71},
    ),
}


GEHEIM = ("assigned_right_answer", "correctAnswer", "correct_answers", "correct_value", "explanation",
          "solution_code", "expectedStdout")


def _schluessel(org_id: int, **rechte: bool) -> APITokenUser:
    return APITokenUser(id=1, org_id=org_id, created_by_user_id=22, token_name="Test",
                        rights={"assignments": {"action_read": True, **rechte}})


async def _bewertet(db, art: Art) -> dict:
    """Make the task one of this type, answered rightly and graded with full points."""
    inhalt, antwort = AUFGABEN[art]
    frage = await db.get(AssignmentTask, 1)
    frage.assignment_type, frage.contents, frage.max_grade_value = art, inhalt, 100
    abgabe = (await db.execute(select(AssignmentTaskSubmission))).scalars().one()
    abgabe.assignment_type, abgabe.task_submission, abgabe.grade = art, antwort, 100
    ganze = (await db.execute(select(AssignmentUserSubmission))).scalars().one()
    ganze.grade, ganze.submission_status = 100, AssignmentUserSubmissionStatus.GRADED
    await db.commit()
    return inhalt


@pytest.fixture(autouse=True)
def _ausfuehrung():
    """The code runs elsewhere; here it prints 4."""
    with (patch("src.routers.code_execution._get_judge0_config", return_value={}),
          patch("src.routers.code_execution._submit_single",
                AsyncMock(return_value={"status": {"id": 3}, "stdout": "4\n"}))):
        yield


async def _gelesen(db, wer) -> list:
    return [await read_assignment_task(_request(), "task_a", wer, db),
            *await read_assignment_tasks(_request(), "assignment_a", wer, db)]


async def test_kurs_und_aufgabe_nennen_ihren_anbieter(db, org, aufgabe) -> None:  # noqa: F811
    """By that the editor knows whose it is: the address may be the same for all providers."""
    kurs = await get_course_meta(_request(), KURS, True, aufgabe["autorin"], db)
    ganze = await read_assignment(_request(), "assignment_a", aufgabe["autorin"], db)
    assert (kurs.org_slug, ganze.org_slug) == (org.slug, org.slug)


@pytest.mark.parametrize("art", AUFGABEN)
async def test_leitung_speichert_ohne_die_loesung_zu_verlieren(db, aufgabe, art) -> None:  # noqa: F811
    inhalt = await _bewertet(db, art)
    for wer in ("autorin", "admin_a"):  # autorin leads the course with role 4
        for gelesen in await _gelesen(db, aufgabe[wer]):
            assert (gelesen.contents, gelesen.answer_key_withheld) == (inhalt, False), wer
            # Unchanged, and with a change that grades everything anew.
            for neu in (gelesen.contents, {**gelesen.contents, "bearbeitet": wer}):
                await update_assignment_task(_request(), "task_a", AssignmentTaskUpdate(contents=neu), aufgabe[wer], db)
                gespeichert = (await db.get(AssignmentTask, 1, populate_existing=True)).contents
                assert {k: v for k, v in gespeichert.items() if k != "bearbeitet"} == inhalt
                ganze = (await db.execute(
                    select(AssignmentUserSubmission).execution_options(populate_existing=True))).scalars().one()
                assert ganze.grade == 100, wer
            await update_assignment_task(_request(), "task_a", AssignmentTaskUpdate(contents=inhalt), aufgabe[wer], db)


@pytest.mark.parametrize("art", AUFGABEN)
async def test_ohne_aenderungsrecht_keine_loesungen(db, org, aufgabe, art) -> None:  # noqa: F811
    inhalt = await _bewertet(db, art)
    leser = [aufgabe[w] for w in ("teilnehmend_a", "teilnehmend_b", "lehrkraft_gruppe", "lehrkraft_fremd")]
    for wer in (*leser, _schluessel(org.id)):
        for gelesen in await _gelesen(db, wer):
            text = str(gelesen.contents)
            assert gelesen.answer_key_withheld and gelesen.contents != inhalt
            assert not [geheim for geheim in GEHEIM if geheim in text], wer
    for gelesen in await _gelesen(db, _schluessel(org.id, action_update=True)):
        assert (gelesen.contents, gelesen.answer_key_withheld) == (inhalt, False)


@pytest.mark.parametrize("art", AUFGABEN)
async def test_ohne_anmeldung_keine_loesungen(db, aufgabe, art) -> None:  # noqa: F811
    await _bewertet(db, art)
    kurs = (await db.execute(select(Course).where(Course.course_uuid == KURS))).scalars().one()
    kurs.public = True
    await db.commit()
    for gelesen in await _gelesen(db, AnonymousUser()):
        assert gelesen.answer_key_withheld and not [geheim for geheim in GEHEIM if geheim in str(gelesen.contents)]


@pytest.mark.parametrize("art", AUFGABEN)
async def test_datei_ablegen_verraet_keine_loesungen(db, org, aufgabe, art) -> None:  # noqa: F811
    """A key that may only create puts files there; the answer names the task."""
    inhalt = await _bewertet(db, art)
    nur_anlegen = _schluessel(org.id, action_create=True)
    antwort = await put_assignment_task_reference_file(_request(), db, "task_a", nur_anlegen, None)
    assert antwort.answer_key_withheld and not [geheim for geheim in GEHEIM if geheim in str(antwort.contents)]
    assert (await db.get(AssignmentTask, 1, populate_existing=True)).contents == inhalt
    antwort = await put_assignment_task_reference_file(_request(), db, "task_a", aufgabe["autorin"], None)
    assert (antwort.contents, antwort.answer_key_withheld) == (inhalt, False)


async def test_auch_aufgedeckt_gilt_als_gekuerzt(db, aufgabe) -> None:  # noqa: F811
    """After grading a learner may see what was right, but not the reference solution."""
    await _bewertet(db, Art.CODE)
    (await db.get(Assignment, 1)).show_correct_answers = True
    await db.commit()
    for gelesen in await _gelesen(db, aufgabe["teilnehmend_a"]):
        assert gelesen.answer_key_withheld and "solution_code" not in gelesen.contents


async def test_abgaben_anderer_bleiben_der_leitung_verschlossen(db, aufgabe) -> None:  # noqa: F811
    assert await read_assignment_submissions(_request(), "assignment_a", aufgabe["autorin"], db) == []
    assert len(await read_assignment_submissions(_request(), "assignment_a", aufgabe["admin_a"], db)) == 1

"""Which courses have something to practise: a Learning id, a state of their own in Learning and at least
one published exercise.

Lessons and the page asking for a rating are none. The review status plays no part: what is online can
be practised, also while a later draft is being checked. A copied or imported course keeps
``learning_kind`` on its pages, but the engine does not know it: only a draft of the course factory or a
release of the Werkstatt makes a course its own. An empty state does not, any course gets one.

Query and evaluation are separate because the API reads through an async session and
``scripts/learning_bestand.py`` through a plain connection.
"""

from __future__ import annotations

from collections.abc import Iterable

from sqlalchemy import ColumnElement, Select, or_, select

from src.db.courses.activities import Activity
from src.db.courses.courses import Course
from src.db.courses.learning_state import LearningCourseState
from src.services.learning.kurs_kennung import kennung_oder_nichts

# ``learning_kind`` of the exercises: "task" from the Werkstatt, the others from the course factory.
UEBUNGSARTEN = ("task", "quiz", "open", "case", "code", "penecho_canvas")


def aus_werkstatt() -> ColumnElement[bool]:
    """Condition on ``LearningCourseState``: the Werkstatt has released the course at least once."""
    # Written by werkstatt_stand.py; a missing key or null is NULL here.
    return LearningCourseState.source_metadata["werkstatt_freigaben"].as_string() != "{}"


def uebungen_abfrage(*bedingungen: ColumnElement[bool]) -> Select[tuple[int, str]]:
    """For ``kurse_mit_uebungen``; ``bedingungen`` narrow down the courses."""
    return (
        select(Course.id, Course.course_uuid)
        .join(Activity, Activity.course_id == Course.id)
        .join(LearningCourseState, LearningCourseState.course_id == Course.id)
        .where(
            Activity.published.is_(True),
            Activity.extra_metadata["learning_kind"].as_string().in_(UEBUNGSARTEN),
            # Written by factory_draft.py; a missing key or null is NULL here.
            or_(LearningCourseState.source_metadata["factory_draft"].as_string().is_not(None), aus_werkstatt()),
            *bedingungen,
        )
        .distinct()
    )


def kurse_mit_uebungen(zeilen: Iterable[tuple[int, str]]) -> set[int]:
    """The ids of the courses with something to practise, from the rows of ``uebungen_abfrage``."""
    return {course_id for course_id, uuid in zeilen if kennung_oder_nichts(uuid) is not None}

from __future__ import annotations

import hashlib
import json
from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID, uuid5

from fastapi import HTTPException, status
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import select

from src.db.courses.activities import (
    Activity,
    ActivitySubTypeEnum,
    ActivityTypeEnum,
)
from src.db.courses.chapter_activities import ChapterActivity
from src.db.courses.chapters import Chapter
from src.db.courses.course_chapters import CourseChapter
from src.db.courses.courses import Course
from src.db.courses.learning_state import LearningCourseState
from src.services.courses.activities.versioning import stage_activity_version
from src.services.learning.einbettung import _is_sequence_block
from src.services.learning.factory_draft import _TASK_NOTE
from src.services.learning.rich_text import lesson_doc, task_doc

_WERKSTATT_NAMESPACE = UUID("ae21a8f6-34d8-558c-8450-330269534eff")
_FREIGABEN = "werkstatt_freigaben"


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class WerkstattEintrag(_Strict):
    key: str = Field(min_length=1, max_length=200)
    art: Literal["lesson", "task", "bewertung"]
    titel: str = Field(min_length=1, max_length=500)
    markdown: str | None = Field(default=None, max_length=100_000)
    claims: list[str] = Field(default_factory=list, max_length=2_000)
    prompt: str | None = Field(default=None, max_length=20_000)


class WerkstattKapitel(_Strict):
    titel: str = Field(min_length=1, max_length=300)
    eintraege: list[WerkstattEintrag] = Field(max_length=5_000)


class WerkstattStandWrite(_Strict):
    expected_revision: int = Field(ge=0)
    freigabe_id: str = Field(min_length=1, max_length=200)
    kapitel: list[WerkstattKapitel] = Field(max_length=500)
    # Keys of activities to take offline although they carry no werkstatt_key (factory
    # content Learning knows it replaced); every other non-Werkstatt activity stays as it is.
    entfernen: list[Annotated[str, Field(min_length=1, max_length=200)]] = Field(
        default_factory=list, max_length=5_000
    )
    # Formula typesetting in the lesson and task pages; Learning sends it for math courses only.
    # Without it the pages are converted exactly as before (Terminal lessons carry `$env:...`).
    math: bool = False
    # The course title; without it the course keeps its name.
    titel: str | None = Field(default=None, min_length=1, max_length=500)

    @field_validator("titel")
    @classmethod
    def _titel_not_blank(cls, value: str | None) -> str | None:
        # Never shortened here: the hash of a release stored earlier covers it as it was sent.
        if value is not None and not value.strip():
            raise ValueError("titel must not be blank")
        return value


class WerkstattStandRead(_Strict):
    revision: int
    aktualisiert: int
    neu: int
    unveroeffentlicht: int


_BEWERTUNG_HINWEIS = "Bitte bewerten Sie zum Schluss den Kurs."


def _content_for(entry: WerkstattEintrag, math: bool = False) -> dict:
    if entry.art == "lesson":
        body = entry.markdown or ""
        return {
            **lesson_doc(body, entry.claims, math),
            "markdown": body,
            "claims": [{"text": claim} for claim in entry.claims],
        }
    if entry.art == "bewertung":
        return lesson_doc(_BEWERTUNG_HINWEIS, [])
    prompt = entry.prompt or entry.titel
    return {**task_doc(prompt, _TASK_NOTE, math), "prompt": prompt}


def _with_kept_embeds(old: dict | None, new: dict) -> dict:
    """Learning's sequence players live in the lesson page; a new text must not drop them."""
    kept = [
        block
        for block in (old or {}).get("content", [])
        if isinstance(block, dict) and _is_sequence_block(block)
    ]
    if kept:
        new = {**new, "content": [*new.get("content", []), *kept]}
    return new


def _key_of(activity: Activity) -> str | None:
    meta = activity.extra_metadata or {}
    return meta.get("werkstatt_key") or meta.get("draft_activity_id")


def _body_hash(payload: WerkstattStandWrite) -> str:
    """Canonical hash of the request; an empty `entfernen`, a false `math` and a missing `titel`
    are left out, so a body without the field and one with its default are the same release."""
    body = payload.model_dump(mode="json")
    if not body["entfernen"]:
        del body["entfernen"]
    if not body["math"]:
        del body["math"]
    if body["titel"] is None:
        del body["titel"]
    return hashlib.sha256(
        json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode()
    ).hexdigest()


async def apply_werkstatt_stand(
    *,
    db_session: AsyncSession,
    course: Course,
    state: LearningCourseState,
    payload: WerkstattStandWrite,
    user_id: int | None = None,
) -> WerkstattStandRead:
    done = (state.source_metadata or {}).get(_FREIGABEN, {})
    body_hash = _body_hash(payload)
    if payload.freigabe_id in done:
        stored = done[payload.freigabe_id]
        if "hash" not in stored:  # legacy shape: the bare result, no body hash to compare
            return WerkstattStandRead.model_validate(stored)
        if stored["hash"] != body_hash:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT, detail="freigabe_id_reused"
            )
        return WerkstattStandRead.model_validate(stored["result"])
    try:
        return await _apply(
            db_session=db_session,
            course=course,
            state=state,
            payload=payload,
            user_id=user_id,
            done=done,
            body_hash=body_hash,
        )
    except BaseException:
        # One transaction: a failure anywhere leaves nothing of the release behind.
        await db_session.rollback()
        raise


async def _apply(
    *,
    db_session: AsyncSession,
    course: Course,
    state: LearningCourseState,
    payload: WerkstattStandWrite,
    user_id: int | None,
    done: dict,
    body_hash: str,
) -> WerkstattStandRead:

    advanced = await db_session.execute(
        update(LearningCourseState)
        .where(
            LearningCourseState.id == state.id,
            LearningCourseState.revision == payload.expected_revision,
        )
        .values(revision=payload.expected_revision + 1)
    )
    if advanced.rowcount != 1:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="revision_conflict"
        )
    await db_session.refresh(state)

    now = str(datetime.now())
    course_id = int(course.id or 0)
    # A release makes the course visible: course and every activity it writes are published.
    # Removed (`entfernen`) activities are handled below and stay unpublished.
    if not course.published:
        course.published = True
        course.update_date = now
        db_session.add(course)
    if payload.titel is not None and payload.titel != course.name:
        course.name = payload.titel
        course.update_date = now
        db_session.add(course)
    published = True
    activities = (
        await db_session.execute(select(Activity).where(Activity.course_id == course.id))
    ).scalars().all()
    by_key: dict[str, Activity] = {}
    for activity in activities:
        key = _key_of(activity)
        if key is not None:
            by_key.setdefault(key, activity)
    chapters = {
        chapter.name: chapter
        for chapter in (
            await db_session.execute(select(Chapter).where(Chapter.course_id == course.id))
        ).scalars().all()
    }
    course_links = (
        await db_session.execute(
            select(CourseChapter).where(CourseChapter.course_id == course.id)
        )
    ).scalars().all()
    next_chapter_order = max((link.order for link in course_links), default=0) + 1
    # A changed title must not orphan the old chapter: Werkstatt-created chapters whose name is
    # no longer in the payload are renamed (in course order) instead of leaving an empty one.
    payload_titles = {k.titel for k in payload.kapitel}
    # The rating chapter is matched by its exact name only: it never takes over an old chapter.
    rating_titles = {
        k.titel for k in payload.kapitel if any(e.art == "bewertung" for e in k.eintraege)
    }
    link_order = {link.chapter_id: (link.order, link.id or 0) for link in course_links}
    reusable = sorted(
        (
            c
            for c in chapters.values()
            if (c.extra_metadata or {}).get("werkstatt_generated") is True
            and c.name not in payload_titles
            and c.name not in rating_titles
        ),
        key=lambda c: link_order.get(int(c.id or 0), (10**9, 0)),
    )

    updated = created = 0
    seen: set[str] = set()
    for kapitel in payload.kapitel:
        chapter = chapters.get(kapitel.titel)
        if chapter is None and reusable and kapitel.titel not in rating_titles:
            chapter = reusable.pop(0)
            chapters.pop(chapter.name, None)
            chapter.name = kapitel.titel
            chapter.update_date = now
            db_session.add(chapter)
            chapters[kapitel.titel] = chapter
        if chapter is None:
            chapter = Chapter(
                name=kapitel.titel,
                description="",
                thumbnail_image="",
                org_id=course.org_id,
                course_id=course_id,
                chapter_uuid=f"chapter_{uuid5(_WERKSTATT_NAMESPACE, f'werkstatt:{course.course_uuid}:chapter:{kapitel.titel}')}",
                creation_date=now,
                update_date=now,
                extra_metadata={"werkstatt_generated": True},
            )
            db_session.add(chapter)
            await db_session.flush()
            db_session.add(
                CourseChapter(
                    order=next_chapter_order,
                    course_id=course_id,
                    chapter_id=int(chapter.id or 0),
                    org_id=course.org_id,
                    creation_date=now,
                    update_date=now,
                )
            )
            next_chapter_order += 1
            chapters[kapitel.titel] = chapter
        chapter_id = int(chapter.id or 0)
        links = {
            link.activity_id: link
            for link in (
                await db_session.execute(
                    select(ChapterActivity).where(ChapterActivity.course_id == course.id)
                )
            ).scalars().all()
        }

        ordered: list[ChapterActivity] = []
        for entry in kapitel.eintraege:
            seen.add(entry.key)
            content = _content_for(entry, payload.math)
            activity = by_key.get(entry.key)
            if activity is not None:
                new_content = _with_kept_embeds(activity.content, content)
                if new_content != activity.content or activity.name != entry.titel:
                    if new_content != activity.content:
                        await stage_activity_version(activity, user_id, db_session)
                        activity.current_version = (activity.current_version or 1) + 1
                        updated += 1
                    activity.content = new_content
                    activity.name = entry.titel
                    activity.update_date = now
                activity.published = True
                activity.extra_metadata = {
                    **(activity.extra_metadata or {}),
                    "werkstatt_key": entry.key,
                }
                db_session.add(activity)
            else:
                activity = Activity(
                    name=entry.titel,
                    activity_type=ActivityTypeEnum.TYPE_DYNAMIC,
                    activity_sub_type=ActivitySubTypeEnum.SUBTYPE_DYNAMIC_PAGE,
                    content=content,
                    details={"learning_kind": entry.art},
                    published=published,
                    org_id=course.org_id,
                    course_id=course_id,
                    activity_uuid=f"activity_{uuid5(_WERKSTATT_NAMESPACE, f'werkstatt:{course.course_uuid}:{entry.key}')}",
                    creation_date=now,
                    update_date=now,
                    extra_metadata={
                        "werkstatt_generated": True,
                        "learning_kind": entry.art,
                        "werkstatt_key": entry.key,
                    },
                )
                db_session.add(activity)
                await db_session.flush()
                by_key[entry.key] = activity
                created += 1
            await db_session.flush()
            link = links.get(int(activity.id or 0))
            if link is None:
                link = ChapterActivity(
                    order=0,
                    chapter_id=chapter_id,
                    activity_id=int(activity.id or 0),
                    course_id=course_id,
                    org_id=course.org_id,
                    creation_date=now,
                    update_date=now,
                )
                db_session.add(link)
            else:
                link.chapter_id = chapter_id
                link.update_date = now
            ordered.append(link)
        for position, link in enumerate(ordered, start=1):
            link.order = position

    await _order_chapters(db_session, course, [chapters[k.titel] for k in payload.kapitel], now)

    # Offline only what Learning owns: activities it wrote (werkstatt_key) and the keys it
    # names in `entfernen`. Factory content never taken over stays untouched.
    entfernen = set(payload.entfernen)
    unpublished = 0
    for key, activity in by_key.items():
        owned = bool((activity.extra_metadata or {}).get("werkstatt_key")) or key in entfernen
        if owned and key not in seen and activity.published:
            activity.published = False
            activity.update_date = now
            db_session.add(activity)
            unpublished += 1
    await db_session.flush()

    result = WerkstattStandRead(
        revision=state.revision,
        aktualisiert=updated,
        neu=created,
        unveroeffentlicht=unpublished,
    )
    state.source_metadata = {
        **(state.source_metadata or {}),
        _FREIGABEN: {
            **done,
            payload.freigabe_id: {"hash": body_hash, "result": result.model_dump(mode="json")},
        },
    }
    return result


async def _order_chapters(
    db_session: AsyncSession, course: Course, in_payload: list[Chapter], now: str
) -> None:
    """Course chapter order follows the payload; other chapters follow in their old order."""
    await db_session.flush()
    links = (
        await db_session.execute(
            select(CourseChapter).where(CourseChapter.course_id == course.id)
        )
    ).scalars().all()
    by_chapter = {link.chapter_id: link for link in links}
    ordered_ids = [
        chapter_id
        for chapter_id in dict.fromkeys(int(c.id or 0) for c in in_payload)
        if chapter_id in by_chapter
    ]
    first = [by_chapter[chapter_id] for chapter_id in ordered_ids]
    rest = sorted(
        (link for link in links if link.chapter_id not in set(ordered_ids)),
        key=lambda link: (link.order, link.id or 0),
    )
    for position, link in enumerate([*first, *rest], start=1):
        if link.order != position:
            link.order = position
            link.update_date = now
            db_session.add(link)

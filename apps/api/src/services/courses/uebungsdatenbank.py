"""The SQLite databases of code playground blocks: where they lie, and their paths in copied lessons."""

import re
from typing import Callable

# Where /upload-sqlite stores a database. Today it always writes .sqlite3; older
# uploads kept the extension of the uploaded file.
UEBUNGSDATENBANK_PFAD = re.compile(
    r"orgs/[A-Za-z0-9_-]+/courses/(?P<course>course_[A-Za-z0-9_-]+)"
    r"/activities/(?P<activity>[A-Za-z0-9_-]+)"
    r"/(?P<datei>dynamic/blocks/codePlayground/[A-Za-z0-9_-]+"
    r"/[A-Za-z0-9-]+_sqlite_db\.(?:sqlite3|sqlite|db))"
)


def datenbanken_umziehen(
    content,
    *,
    lektion: str,
    lektionen: dict[str, str],
    kurs_pfad: str,
    vorhanden: Callable[[str], bool],
    fremde_behalten: bool,
):
    """The content of a copied lesson, its playground blocks pointing to the copied databases.

    ``lektion`` is the UUID of the copy, ``lektionen`` maps the UUIDs of all lessons of the
    original to those of the copy, ``kurs_pfad`` is ``orgs/{org}/courses/{copy}``. A database
    that did not come along keeps its path if ``fremde_behalten``, else the block has none.
    """
    def neuer_pfad(alt: str) -> str | None:
        treffer = UEBUNGSDATENBANK_PFAD.fullmatch(alt)
        if not treffer:
            return None
        # A course copied before the paths were rewritten holds the file in the lesson itself
        # while the path still names the lesson it was copied from.
        for uuid in (lektionen.get(treffer["activity"]), lektion):
            if uuid and vorhanden(pfad := f"{kurs_pfad}/activities/{uuid}/{treffer['datei']}"):
                return pfad
        return None

    def umschreiben(teil):
        if isinstance(teil, list):
            return [umschreiben(t) for t in teil]
        if not isinstance(teil, dict):
            return teil
        neu = {k: umschreiben(v) for k, v in teil.items()}
        alt = teil.get("sqliteDbPath")
        if alt and isinstance(alt, str):
            pfad = neuer_pfad(alt)
            if pfad:
                neu["sqliteDbPath"] = pfad
            elif not fremde_behalten:
                neu["sqliteDbPath"] = neu["sqliteDbName"] = ""
        return neu

    return umschreiben(content)

"""Report table access."""

from contextlib import closing
from app.database.connection import connect


def list_case_reports(case_pk: int):
    with closing(connect()) as db:
        return list(db.execute(
            "SELECT * FROM reports WHERE case_id = ? ORDER BY id DESC", (case_pk,)
        ))

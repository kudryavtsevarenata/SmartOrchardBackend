import os
from uuid import UUID

import psycopg
from psycopg.rows import dict_row
from starlette.concurrency import run_in_threadpool

from app.generated.apis.notes_api_base import BaseNotesApi
from app.generated.models.error import Error
from app.generated.models.error_error import ErrorError
from app.generated.models.note_input import NoteInput
from app.generated.models.tree_note import TreeNote
from fastapi.responses import JSONResponse


def _error_response(status_code: int, code: str, message: str) -> JSONResponse:
    return JSONResponse(
        status_code=status_code,
        content=Error(error=ErrorError(code=code, message=message)).model_dump(),
    )


def _row_to_note(row: dict) -> TreeNote:
    return TreeNote(
        id=row["id"],
        tree_id=row["tree_id"],
        text=row["text"],
        created_at=row["created_at"],
    )


def _check_tree_in_garden(conn, garden_id: UUID, tree_id: UUID) -> bool:
    row = conn.execute(
        "SELECT 1 FROM trees WHERE id = %s AND garden_id = %s",
        (tree_id, garden_id),
    ).fetchone()
    return row is not None


def _list_notes(garden_id: UUID, tree_id: UUID) -> list[TreeNote] | JSONResponse:
    with psycopg.connect(os.environ["DATABASE_URL"], row_factory=dict_row) as conn:
        if not _check_tree_in_garden(conn, garden_id, tree_id):
            return _error_response(404, "NOT_FOUND", "Дерево не найдено в этом саду.")

        rows = conn.execute(
            """
            SELECT id, tree_id, text, created_at
            FROM tree_notes
            WHERE tree_id = %s
            ORDER BY created_at DESC
            """,
            (tree_id,),
        ).fetchall()
        return [_row_to_note(r) for r in rows]


def _create_note(
    garden_id: UUID, tree_id: UUID, note_input: NoteInput
) -> TreeNote | JSONResponse:
    text = note_input.text.strip()
    if not text:
        return _error_response(422, "VALIDATION_ERROR", "text не может быть пустым.")

    with psycopg.connect(os.environ["DATABASE_URL"], row_factory=dict_row) as conn:
        if not _check_tree_in_garden(conn, garden_id, tree_id):
            return _error_response(404, "NOT_FOUND", "Дерево не найдено в этом саду.")

        row = conn.execute(
            """
            INSERT INTO tree_notes (tree_id, text)
            VALUES (%s, %s)
            RETURNING id, tree_id, text, created_at
            """,
            (tree_id, text),
        ).fetchone()

        return _row_to_note(row)


class NotesApi(BaseNotesApi):
    async def list_notes(self, garden_id: UUID, tree_id: UUID) -> list[TreeNote]:
        return await run_in_threadpool(_list_notes, garden_id, tree_id)

    async def create_note(
        self, garden_id: UUID, tree_id: UUID, note_input: NoteInput
    ) -> TreeNote:
        return await run_in_threadpool(_create_note, garden_id, tree_id, note_input)
import os
from typing import Optional
from uuid import UUID

from fastapi.responses import JSONResponse
import psycopg
from psycopg.rows import class_row, dict_row
from starlette.concurrency import run_in_threadpool

from app.generated.apis.trees_api_base import BaseTreesApi
from app.generated.models.error import Error
from app.generated.models.error_error import ErrorError
from app.generated.models.tree import Tree
from app.generated.models.tree_lookup import TreeLookup
from app.generated.models.tree_status import TreeStatus

_QR_PREFIX = "smartorchard://tree/"


def _error_response(status_code: int, code: str, message: str) -> JSONResponse:
    return JSONResponse(
        status_code=status_code,
        content=Error(error=ErrorError(code=code, message=message)).model_dump(),
    )


def _list_trees(
    garden_id: UUID,
    row: Optional[int],
    status: Optional[TreeStatus],
) -> list[Tree] | JSONResponse:
    with psycopg.connect(os.environ["DATABASE_URL"]) as conn:
        garden_exists = conn.execute(
            "SELECT 1 FROM gardens WHERE id = %s",
            (garden_id,),
        ).fetchone()
        if garden_exists is None:
            return _error_response(404, "NOT_FOUND", "Сад не найден.")

        conditions = ["garden_id = %s"]
        params: list = [garden_id]
        if row is not None:
            conditions.append("row = %s")
            params.append(row)
        if status is not None:
            conditions.append("status = %s")
            params.append(status.value)

        query = f"""
            SELECT id, row, place, status
            FROM trees
            WHERE {" AND ".join(conditions)}
            ORDER BY row, place
        """
        with conn.cursor(row_factory=class_row(Tree)) as cur:
            return cur.execute(query, params).fetchall()


def _get_tree(garden_id: UUID, tree_id: UUID) -> Tree | JSONResponse:
    with psycopg.connect(os.environ["DATABASE_URL"], row_factory=class_row(Tree)) as conn:
        tree = conn.execute(
            """
            SELECT id, row, place, status
            FROM trees
            WHERE garden_id = %s AND id = %s
            """,
            (garden_id, tree_id),
        ).fetchone()
    if tree is None:
        return _error_response(404, "NOT_FOUND", "Дерево не найдено.")
    return tree


def _lookup_tree(garden_id: UUID, row: int, place: int) -> Tree | JSONResponse:
    with psycopg.connect(os.environ["DATABASE_URL"], row_factory=class_row(Tree)) as conn:
        tree = conn.execute(
            """
            SELECT id, row, place, status
            FROM trees
            WHERE garden_id = %s AND row = %s AND place = %s
            """,
            (garden_id, row, place),
        ).fetchone()
    if tree is None:
        return _error_response(404, "NOT_FOUND", "По указанным ряду и месту дерева нет.")
    return tree


def _lookup_qr(code: str) -> TreeLookup | JSONResponse:
    if not code.startswith(_QR_PREFIX):
        return _error_response(400, "INVALID_QR", "Некорректная метка SmartOrchard.")

    raw_id = code[len(_QR_PREFIX) :]
    try:
        tree_id = UUID(raw_id)
    except ValueError:
        return _error_response(400, "INVALID_QR", "Некорректная метка SmartOrchard.")

    if str(tree_id) != raw_id.lower():
        return _error_response(400, "INVALID_QR", "Некорректная метка SmartOrchard.")

    with psycopg.connect(os.environ["DATABASE_URL"], row_factory=dict_row) as conn:
        row = conn.execute(
            """
            SELECT garden_id, id, row, place, status
            FROM trees
            WHERE id = %s
            """,
            (tree_id,),
        ).fetchone()

    if row is None:
        return _error_response(404, "NOT_FOUND", "Дерево не найдено.")

    return TreeLookup(
        garden_id=row["garden_id"],
        tree=Tree(
            id=row["id"],
            row=row["row"],
            place=row["place"],
            status=row["status"],
        ),
    )


class TreesApi(BaseTreesApi):
    async def list_trees(
        self,
        garden_id: UUID,
        row: Optional[int],
        status: Optional[TreeStatus],
    ) -> list[Tree]:
        return await run_in_threadpool(_list_trees, garden_id, row, status)

    async def get_tree(
        self,
        garden_id: UUID,
        tree_id: UUID,
    ) -> Tree:
        return await run_in_threadpool(_get_tree, garden_id, tree_id)

    async def lookup_tree(
        self,
        row: int,
        place: int,
        garden_id: UUID,
    ) -> Tree:
        return await run_in_threadpool(_lookup_tree, garden_id, row, place)

    async def lookup_qr(
        self,
        code: str,
    ) -> TreeLookup:
        return await run_in_threadpool(_lookup_qr, code)
from datetime import datetime
import os
from uuid import UUID

from fastapi.responses import JSONResponse
import psycopg
from psycopg.rows import dict_row
from starlette.concurrency import run_in_threadpool

from app.generated.apis.zones_api_base import BaseZonesApi
from app.generated.models.error import Error
from app.generated.models.error_error import ErrorError
from app.generated.models.zone import Zone
from app.generated.models.zone_input import ZoneInput


def _error_response(status_code: int, code: str, message: str) -> JSONResponse:
    return JSONResponse(
        status_code=status_code,
        content=Error(error=ErrorError(code=code, message=message)).model_dump(),
    )


def _list_zones(garden_id: UUID) -> list[Zone] | JSONResponse:
    with psycopg.connect(os.environ["DATABASE_URL"], row_factory=dict_row) as conn:
        garden = conn.execute("SELECT 1 FROM gardens WHERE id = %s", (garden_id,)).fetchone()
        if garden is None:
            return _error_response(404, "NOT_FOUND", "Сад не найден.")

        zone_rows = conn.execute(
            """
            SELECT id, garden_id, name, color
            FROM zones
            WHERE garden_id = %s
            ORDER BY name, id
            """,
            (garden_id,),
        ).fetchall()

        if not zone_rows:
            return []

        zone_ids = [z["id"] for z in zone_rows]
        tree_rows = conn.execute(
            """
            SELECT zone_id, tree_id
            FROM zone_trees
            WHERE zone_id = ANY(%s)
            ORDER BY tree_id
            """,
            (zone_ids,),
        ).fetchall()

        trees_by_zone: dict[UUID, list[UUID]] = {zid: [] for zid in zone_ids}
        for tr in tree_rows:
            trees_by_zone[tr["zone_id"]].append(tr["tree_id"])

        return [
            Zone(
                id=z["id"],
                garden_id=z["garden_id"],
                name=z["name"],
                color=z["color"],
                tree_ids=trees_by_zone[z["id"]],
            )
            for z in zone_rows
        ]


def _get_zone(garden_id: UUID, zone_id: UUID) -> Zone | JSONResponse:
    with psycopg.connect(os.environ["DATABASE_URL"], row_factory=dict_row) as conn:
        garden = conn.execute("SELECT 1 FROM gardens WHERE id = %s", (garden_id,)).fetchone()
        if garden is None:
            return _error_response(404, "NOT_FOUND", "Сад не найден.")

        zone_row = conn.execute(
            """
            SELECT id, garden_id, name, color
            FROM zones
            WHERE id = %s AND garden_id = %s
            """,
            (zone_id, garden_id),
        ).fetchone()

        if zone_row is None:
            return _error_response(404, "NOT_FOUND", "Зона не найдена.")

        tree_rows = conn.execute(
            """
            SELECT tree_id
            FROM zone_trees
            WHERE zone_id = %s
            ORDER BY tree_id
            """,
            (zone_id,),
        ).fetchall()

        tree_ids = [tr["tree_id"] for tr in tree_rows]
        return Zone(
            id=zone_row["id"],
            garden_id=zone_row["garden_id"],
            name=zone_row["name"],
            color=zone_row["color"],
            tree_ids=tree_ids,
        )


def _create_zone(garden_id: UUID, zone_input: ZoneInput) -> Zone | JSONResponse:
    name = zone_input.name.strip()
    if not name:
        return _error_response(422, "VALIDATION_ERROR", "Укажите название зоны.")

    if zone_input.color not in (0, 1, 2):
        return _error_response(422, "VALIDATION_ERROR", "Цвет зоны должен быть 0, 1 или 2.")

    raw_tree_ids = zone_input.tree_ids
    if not raw_tree_ids:
        return _error_response(422, "VALIDATION_ERROR", "Зона должна содержать хотя бы одно дерево.")

    tree_ids = list(dict.fromkeys(raw_tree_ids))

    with psycopg.connect(os.environ["DATABASE_URL"], row_factory=dict_row) as conn:
        garden = conn.execute("SELECT 1 FROM gardens WHERE id = %s", (garden_id,)).fetchone()
        if garden is None:
            return _error_response(404, "NOT_FOUND", "Сад не найден.")

        duplicate_name = conn.execute(
            "SELECT 1 FROM zones WHERE garden_id = %s AND name = %s",
            (garden_id, name),
        ).fetchone()
        if duplicate_name is not None:
            return _error_response(409, "DUPLICATE", "Имя зоны уже занято.")

        existing_trees = conn.execute(
            "SELECT id FROM trees WHERE garden_id = %s AND id = ANY(%s)",
            (garden_id, tree_ids),
        ).fetchall()
        if len(existing_trees) != len(tree_ids):
            return _error_response(
                404, "NOT_FOUND", "Одно или несколько деревьев не найдены в указанном саду."
            )

        conflict = conn.execute(
            "SELECT tree_id FROM zone_trees WHERE tree_id = ANY(%s)",
            (tree_ids,),
        ).fetchone()
        if conflict is not None:
            return _error_response(
                409, "CONFLICT", "Одно или несколько деревьев уже входят в другую зону."
            )

        zone_row = conn.execute(
            """
            INSERT INTO zones (garden_id, name, color)
            VALUES (%s, %s, %s)
            RETURNING id, garden_id, name, color
            """,
            (garden_id, name, zone_input.color),
        ).fetchone()

        zone_id = zone_row["id"]
        with conn.cursor() as cur:
            cur.executemany(
                "INSERT INTO zone_trees (zone_id, tree_id) VALUES (%s, %s)",
                [(zone_id, tid) for tid in tree_ids],
            )

        return Zone(
            id=zone_row["id"],
            garden_id=zone_row["garden_id"],
            name=zone_row["name"],
            color=zone_row["color"],
            tree_ids=tree_ids,
        )


def _update_zone(garden_id: UUID, zone_id: UUID, zone_input: ZoneInput) -> Zone | JSONResponse:
    name = zone_input.name.strip()
    if not name:
        return _error_response(422, "VALIDATION_ERROR", "Укажите название зоны.")

    if zone_input.color not in (0, 1, 2):
        return _error_response(422, "VALIDATION_ERROR", "Цвет зоны должен быть 0, 1 или 2.")

    raw_tree_ids = zone_input.tree_ids
    if not raw_tree_ids:
        return _error_response(422, "VALIDATION_ERROR", "Зона должна содержать хотя бы одно дерево.")

    tree_ids = list(dict.fromkeys(raw_tree_ids))

    with psycopg.connect(os.environ["DATABASE_URL"], row_factory=dict_row) as conn:
        garden = conn.execute("SELECT 1 FROM gardens WHERE id = %s", (garden_id,)).fetchone()
        if garden is None:
            return _error_response(404, "NOT_FOUND", "Сад не найден.")

        zone = conn.execute(
            "SELECT id FROM zones WHERE id = %s AND garden_id = %s",
            (zone_id, garden_id),
        ).fetchone()
        if zone is None:
            return _error_response(404, "NOT_FOUND", "Зона не найдена.")

        duplicate = conn.execute(
            "SELECT 1 FROM zones WHERE garden_id = %s AND name = %s AND id != %s",
            (garden_id, name, zone_id),
        ).fetchone()
        if duplicate is not None:
            return _error_response(409, "DUPLICATE", "Имя зоны уже занято.")

        existing_trees = conn.execute(
            "SELECT id FROM trees WHERE garden_id = %s AND id = ANY(%s)",
            (garden_id, tree_ids),
        ).fetchall()
        if len(existing_trees) != len(tree_ids):
            return _error_response(
                404, "NOT_FOUND", "Одно или несколько деревьев не найдены в указанном саду."
            )

        conflict = conn.execute(
            "SELECT tree_id FROM zone_trees WHERE tree_id = ANY(%s) AND zone_id != %s",
            (tree_ids, zone_id),
        ).fetchone()
        if conflict is not None:
            return _error_response(
                409, "CONFLICT", "Одно или несколько деревьев уже входят в другую зону."
            )

        zone_row = conn.execute(
            """
            UPDATE zones
            SET name = %s, color = %s
            WHERE id = %s AND garden_id = %s
            RETURNING id, garden_id, name, color
            """,
            (name, zone_input.color, zone_id, garden_id),
        ).fetchone()

        with conn.cursor() as cur:
            cur.execute("DELETE FROM zone_trees WHERE zone_id = %s", (zone_id,))
            cur.executemany(
                "INSERT INTO zone_trees (zone_id, tree_id) VALUES (%s, %s)",
                [(zone_id, tid) for tid in tree_ids],
            )

        return Zone(
            id=zone_row["id"],
            garden_id=zone_row["garden_id"],
            name=zone_row["name"],
            color=zone_row["color"],
            tree_ids=tree_ids,
        )


def _delete_zone(garden_id: UUID, zone_id: UUID) -> None | JSONResponse:
    with psycopg.connect(os.environ["DATABASE_URL"]) as conn:
        garden = conn.execute("SELECT 1 FROM gardens WHERE id = %s", (garden_id,)).fetchone()
        if garden is None:
            return _error_response(404, "NOT_FOUND", "Сад не найден.")

        deleted = conn.execute(
            "DELETE FROM zones WHERE id = %s AND garden_id = %s",
            (zone_id, garden_id),
        ).rowcount

        if deleted == 0:
            return _error_response(404, "NOT_FOUND", "Зона не найдена.")

        return None


class ZonesApi(BaseZonesApi):
    async def list_zones(self, garden_id: UUID) -> list[Zone]:
        return await run_in_threadpool(_list_zones, garden_id)

    async def create_zone(self, garden_id: UUID, zone_input: ZoneInput) -> Zone:
        return await run_in_threadpool(_create_zone, garden_id, zone_input)

    async def get_zone(self, garden_id: UUID, zone_id: UUID) -> Zone:
        return await run_in_threadpool(_get_zone, garden_id, zone_id)

    async def update_zone(
        self, garden_id: UUID, zone_id: UUID, zone_input: ZoneInput
    ) -> Zone:
        return await run_in_threadpool(_update_zone, garden_id, zone_id, zone_input)

    async def delete_zone(self, garden_id: UUID, zone_id: UUID) -> None:
        return await run_in_threadpool(_delete_zone, garden_id, zone_id)

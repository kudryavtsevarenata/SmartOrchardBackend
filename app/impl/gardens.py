from decimal import Decimal, InvalidOperation
import math
import os
from uuid import UUID

from fastapi.responses import JSONResponse
import psycopg
from psycopg.rows import dict_row
from starlette.concurrency import run_in_threadpool

from app.generated.apis.gardens_api_base import BaseGardensApi
from app.generated.models.error import Error
from app.generated.models.error_error import ErrorError
from app.generated.models.finance import Finance
from app.generated.models.garden import Garden
from app.generated.models.garden_input import GardenInput
from app.generated.models.tree_status import TreeStatus

_MAX_INT64 = (1 << 63) - 1

_GARDEN_SELECT = """
    SELECT
        id,
        name,
        crop_id,
        trim_scale(area_ha)::text AS area_ha,
        planting_date,
        places_per_row,
        initial_tree_count,
        revenue_cents,
        annual_revenue_cents,
        annual_costs_cents
    FROM gardens
"""


def _error_response(status_code: int, code: str, message: str) -> JSONResponse:
    return JSONResponse(
        status_code=status_code,
        content=Error(error=ErrorError(code=code, message=message)).model_dump(),
    )


def _row_to_garden(row: dict) -> Garden:
    return Garden(
        id=row["id"],
        name=row["name"],
        crop_id=row["crop_id"],
        area_ha=row["area_ha"],
        planting_date=row["planting_date"],
        places_per_row=row["places_per_row"],
        initial_tree_count=row["initial_tree_count"],
        finance=Finance(
            revenue_cents=row["revenue_cents"],
            annual_revenue_cents=row["annual_revenue_cents"],
            annual_costs_cents=row["annual_costs_cents"],
        ),
    )


def _list_gardens() -> list[Garden]:
    with psycopg.connect(os.environ["DATABASE_URL"], row_factory=dict_row) as conn:
        rows = conn.execute(f"{_GARDEN_SELECT} ORDER BY name, id").fetchall()
    return [_row_to_garden(r) for r in rows]


def _get_garden(garden_id: UUID) -> Garden | JSONResponse:
    with psycopg.connect(os.environ["DATABASE_URL"], row_factory=dict_row) as conn:
        row = conn.execute(f"{_GARDEN_SELECT} WHERE id = %s", (garden_id,)).fetchone()
    if row is None:
        return _error_response(404, "NOT_FOUND", "Сад не найден.")
    return _row_to_garden(row)


def _create_garden(garden_input: GardenInput) -> Garden | JSONResponse:
    name = garden_input.name.strip()
    if not name:
        return _error_response(422, "VALIDATION_ERROR", "Укажите название сада.")

    try:
        area_ha = Decimal(garden_input.area_ha.strip().replace(",", "."))
    except InvalidOperation:
        return _error_response(422, "VALIDATION_ERROR", "Некорректное значение площади сада.")

    if area_ha <= 0:
        return _error_response(422, "VALIDATION_ERROR", "Площадь сада должна быть положительной.")

    with psycopg.connect(os.environ["DATABASE_URL"], row_factory=dict_row) as conn:
        crop_row = conn.execute(
            "SELECT row_spacing, tree_spacing FROM crops WHERE id = %s",
            (garden_input.crop_id,),
        ).fetchone()
        if crop_row is None:
            return _error_response(422, "VALIDATION_ERROR", "Указанная культура не существует.")

        row_spacing: Decimal = crop_row["row_spacing"]
        tree_spacing: Decimal = crop_row["tree_spacing"]
        initial_tree_count = int((area_ha * Decimal(10000)) // (row_spacing * tree_spacing))

        if initial_tree_count < 1 or initial_tree_count > 10000:
            return _error_response(
                422,
                "VALIDATION_ERROR",
                "Расчётное количество деревьев должно быть от 1 до 10 000.",
            )

        rows_count = math.ceil(initial_tree_count / garden_input.places_per_row)
        if rows_count > 100:
            return _error_response(
                422,
                "VALIDATION_ERROR",
                "Количество рядов в саду не должно превышать 100.",
            )

        garden_row = conn.execute(
            """
            INSERT INTO gardens (
                name, crop_id, area_ha, planting_date, places_per_row, initial_tree_count
            )
            VALUES (%s, %s, %s, %s, %s, %s)
            RETURNING
                id,
                name,
                crop_id,
                trim_scale(area_ha)::text AS area_ha,
                planting_date,
                places_per_row,
                initial_tree_count,
                revenue_cents,
                annual_revenue_cents,
                annual_costs_cents
            """,
            (
                name,
                garden_input.crop_id,
                area_ha,
                garden_input.planting_date,
                garden_input.places_per_row,
                initial_tree_count,
            ),
        ).fetchone()

        garden_id = garden_row["id"]
        places_per_row = garden_input.places_per_row
        with conn.cursor() as cur:
            with cur.copy("COPY trees (garden_id, row, place, status) FROM STDIN") as copy:
                for i in range(initial_tree_count):
                    copy.write_row(
                        (
                            garden_id,
                            i // places_per_row + 1,
                            i % places_per_row + 1,
                            TreeStatus.UNKNOWN.value,
                        )
                    )

    return _row_to_garden(garden_row)


def _update_finance(garden_id: UUID, finance: Finance) -> Finance | JSONResponse:
    values = (
        finance.revenue_cents,
        finance.annual_revenue_cents,
        finance.annual_costs_cents,
    )
    if any(v > _MAX_INT64 for v in values):
        return _error_response(
            422,
            "VALIDATION_ERROR",
            "Финансовая сумма превышает максимально допустимое значение.",
        )

    with psycopg.connect(os.environ["DATABASE_URL"], row_factory=dict_row) as conn:
        row = conn.execute(
            """
            UPDATE gardens
            SET revenue_cents = %s,
                annual_revenue_cents = %s,
                annual_costs_cents = %s
            WHERE id = %s
            RETURNING revenue_cents, annual_revenue_cents, annual_costs_cents
            """,
            (*values, garden_id),
        ).fetchone()

    if row is None:
        return _error_response(404, "NOT_FOUND", "Сад не найден.")

    return Finance(
        revenue_cents=row["revenue_cents"],
        annual_revenue_cents=row["annual_revenue_cents"],
        annual_costs_cents=row["annual_costs_cents"],
    )


def _delete_garden(garden_id: UUID) -> None | JSONResponse:
    with psycopg.connect(os.environ["DATABASE_URL"]) as conn:
        deleted = conn.execute("DELETE FROM gardens WHERE id = %s", (garden_id,)).rowcount
    if deleted == 0:
        return _error_response(404, "NOT_FOUND", "Сад не найден.")
    return None


class GardensApi(BaseGardensApi):
    async def list_gardens(self) -> list[Garden]:
        return await run_in_threadpool(_list_gardens)

    async def create_garden(self, garden_input: GardenInput) -> Garden:
        return await run_in_threadpool(_create_garden, garden_input)

    async def get_garden(self, garden_id: UUID) -> Garden:
        return await run_in_threadpool(_get_garden, garden_id)

    async def delete_garden(self, garden_id: UUID) -> None:
        return await run_in_threadpool(_delete_garden, garden_id)

    async def update_finance(self, garden_id: UUID, finance: Finance) -> Finance:
        return await run_in_threadpool(_update_finance, garden_id, finance)
from decimal import Decimal, InvalidOperation
import os
from uuid import UUID

from fastapi.responses import JSONResponse
import psycopg
from psycopg import errors as pg_errors
from psycopg.rows import class_row
from starlette.concurrency import run_in_threadpool

from app.generated.apis.crops_api_base import BaseCropsApi
from app.generated.models.crop import Crop
from app.generated.models.crop_input import CropInput
from app.generated.models.error import Error
from app.generated.models.error_error import ErrorError

_CROP_SELECT = """
    SELECT
        id,
        name,
        variety,
        trim_scale(row_spacing)::text AS row_spacing,
        trim_scale(tree_spacing)::text AS tree_spacing,
        prefix
    FROM crops
"""


def _error_response(status_code: int, code: str, message: str) -> JSONResponse:
    return JSONResponse(
        status_code=status_code,
        content=Error(error=ErrorError(code=code, message=message)).model_dump(),
    )


def _generate_prefix(name: str) -> str:
    words = ["".join(ch for ch in part if ch.isalnum()) for part in name.split()]
    words = [w for w in words if w]
    if len(words) >= 2:
        return (words[0][0] + words[1][0]).upper()
    if len(words) == 1:
        return words[0][:2].upper()
    return name[:2].upper()


def _parse_crop_input(crop_input: CropInput):
    name = crop_input.name.strip()
    if not name:
        return None, _error_response(
            422, "VALIDATION_ERROR", "Укажите название культуры до 60 символов."
        )

    variety = crop_input.variety.strip() if crop_input.variety is not None else None
    if variety == "":
        variety = None

    try:
        row_spacing = Decimal(crop_input.row_spacing.strip().replace(",", "."))
        tree_spacing = Decimal(crop_input.tree_spacing.strip().replace(",", "."))
    except InvalidOperation:
        return None, _error_response(
            422, "VALIDATION_ERROR", "Некорректный формат расстояний посадки."
        )

    if row_spacing <= 0 or tree_spacing <= 0:
        return None, _error_response(
            422,
            "VALIDATION_ERROR",
            "Расстояния между рядами и деревьями должны быть положительными.",
        )

    raw_prefix = crop_input.prefix.strip() if crop_input.prefix is not None else ""
    prefix = raw_prefix if raw_prefix else _generate_prefix(name)
    return (name, variety, row_spacing, tree_spacing, prefix), None


def read_crops() -> list[Crop]:
    with psycopg.connect(os.environ["DATABASE_URL"], row_factory=class_row(Crop)) as conn:
        return conn.execute(f"{_CROP_SELECT} ORDER BY name, variety NULLS FIRST, id").fetchall()


def _get_crop(crop_id: UUID) -> Crop | JSONResponse:
    with psycopg.connect(os.environ["DATABASE_URL"], row_factory=class_row(Crop)) as conn:
        crop = conn.execute(f"{_CROP_SELECT} WHERE id = %s", (crop_id,)).fetchone()
    if crop is None:
        return _error_response(404, "NOT_FOUND", "Культура не найдена.")
    return crop


def _create_crop(crop_input: CropInput) -> Crop | JSONResponse:
    parsed, err = _parse_crop_input(crop_input)
    if err is not None:
        return err
    name, variety, row_spacing, tree_spacing, prefix = parsed

    try:
        with psycopg.connect(os.environ["DATABASE_URL"], row_factory=class_row(Crop)) as conn:
            return conn.execute(
                """
                INSERT INTO crops (name, variety, row_spacing, tree_spacing, prefix)
                VALUES (%s, %s, %s, %s, %s)
                RETURNING
                    id,
                    name,
                    variety,
                    trim_scale(row_spacing)::text AS row_spacing,
                    trim_scale(tree_spacing)::text AS tree_spacing,
                    prefix
                """,
                (name, variety, row_spacing, tree_spacing, prefix),
            ).fetchone()
    except pg_errors.UniqueViolation:
        return _error_response(
            409,
            "DUPLICATE",
            "Культура с таким названием, сортом и схемой посадки уже существует.",
        )


def _update_crop(crop_id: UUID, crop_input: CropInput) -> Crop | JSONResponse:
    parsed, err = _parse_crop_input(crop_input)
    if err is not None:
        return err
    name, variety, row_spacing, tree_spacing, prefix = parsed

    try:
        with psycopg.connect(os.environ["DATABASE_URL"], row_factory=class_row(Crop)) as conn:
            crop = conn.execute(
                """
                UPDATE crops
                SET name = %s,
                    variety = %s,
                    row_spacing = %s,
                    tree_spacing = %s,
                    prefix = %s
                WHERE id = %s
                RETURNING
                    id,
                    name,
                    variety,
                    trim_scale(row_spacing)::text AS row_spacing,
                    trim_scale(tree_spacing)::text AS tree_spacing,
                    prefix
                """,
                (name, variety, row_spacing, tree_spacing, prefix, crop_id),
            ).fetchone()
    except pg_errors.UniqueViolation:
        return _error_response(
            409,
            "DUPLICATE",
            "Культура с таким названием, сортом и схемой посадки уже существует.",
        )

    if crop is None:
        return _error_response(404, "NOT_FOUND", "Культура не найдена.")
    return crop


def _delete_crop(crop_id: UUID) -> None | JSONResponse:
    try:
        with psycopg.connect(os.environ["DATABASE_URL"]) as conn:
            deleted = conn.execute("DELETE FROM crops WHERE id = %s", (crop_id,)).rowcount
    except pg_errors.ForeignKeyViolation:
        return _error_response(
            409,
            "CONFLICT",
            "Нельзя удалить культуру, которая используется в существующем саду.",
        )

    if deleted == 0:
        return _error_response(404, "NOT_FOUND", "Культура не найдена.")
    return None


class CropsApi(BaseCropsApi):
    async def list_crops(self) -> list[Crop]:
        return await run_in_threadpool(read_crops)

    async def create_crop(self, crop_input: CropInput) -> Crop:
        return await run_in_threadpool(_create_crop, crop_input)

    async def get_crop(self, crop_id: UUID) -> Crop:
        return await run_in_threadpool(_get_crop, crop_id)

    async def update_crop(self, crop_id: UUID, crop_input: CropInput) -> Crop:
        return await run_in_threadpool(_update_crop, crop_id, crop_input)

    async def delete_crop(self, crop_id: UUID) -> None:
        return await run_in_threadpool(_delete_crop, crop_id)
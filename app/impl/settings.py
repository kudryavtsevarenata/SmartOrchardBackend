import os

from fastapi.responses import JSONResponse
import psycopg
from psycopg.rows import dict_row
from starlette.concurrency import run_in_threadpool

from app.generated.apis.settings_api_base import BaseSettingsApi
from app.generated.models.error import Error
from app.generated.models.error_error import ErrorError
from app.generated.models.printer import Printer
from app.generated.models.printer_input import PrinterInput
from app.generated.models.settings import Settings
from app.generated.models.settings_input import SettingsInput


def _error_response(status_code: int, code: str, message: str) -> JSONResponse:
    return JSONResponse(
        status_code=status_code,
        content=Error(error=ErrorError(code=code, message=message)).model_dump(),
    )


def _get_settings() -> Settings | JSONResponse:
    with psycopg.connect(os.environ["DATABASE_URL"], row_factory=dict_row) as conn:
        row = conn.execute(
            """
            SELECT current_garden_id, printer_device
            FROM settings
            WHERE id = 1
            """
        ).fetchone()

        if row is None:
            row = conn.execute(
                """
                INSERT INTO settings (id, current_garden_id, printer_device)
                VALUES (1, NULL, NULL)
                ON CONFLICT (id) DO UPDATE SET id = 1
                RETURNING current_garden_id, printer_device
                """
            ).fetchone()

        current_garden_id = row["current_garden_id"]
        if current_garden_id is None:
            # Fallback to the first existing garden if available
            garden = conn.execute(
                "SELECT id FROM gardens ORDER BY name, id LIMIT 1"
            ).fetchone()
            if garden is not None:
                current_garden_id = garden["id"]
                conn.execute(
                    "UPDATE settings SET current_garden_id = %s WHERE id = 1",
                    (current_garden_id,),
                )

        if current_garden_id is None:
            return JSONResponse(
                status_code=200,
                content={
                    "current_garden_id": None,
                    "printer": {"device": row["printer_device"]},
                },
            )

        return Settings(
            current_garden_id=current_garden_id,
            printer=Printer(device=row["printer_device"]),
        )


def _update_settings(settings_input: SettingsInput) -> Settings | JSONResponse:
    with psycopg.connect(os.environ["DATABASE_URL"], row_factory=dict_row) as conn:
        garden = conn.execute(
            "SELECT 1 FROM gardens WHERE id = %s",
            (settings_input.current_garden_id,),
        ).fetchone()
        if garden is None:
            return _error_response(
                422, "VALIDATION_ERROR", "Указанный сад не существует."
            )

        row = conn.execute(
            """
            INSERT INTO settings (id, current_garden_id, printer_device)
            VALUES (1, %s, NULL)
            ON CONFLICT (id) DO UPDATE SET current_garden_id = EXCLUDED.current_garden_id
            RETURNING current_garden_id, printer_device
            """,
            (settings_input.current_garden_id,),
        ).fetchone()

        return Settings(
            current_garden_id=row["current_garden_id"],
            printer=Printer(device=row["printer_device"]),
        )


def _set_printer(printer_input: PrinterInput) -> Printer | JSONResponse:
    device = printer_input.device.strip()
    if not device:
        return _error_response(422, "VALIDATION_ERROR", "Укажите имя принтера.")

    with psycopg.connect(os.environ["DATABASE_URL"], row_factory=dict_row) as conn:
        row = conn.execute(
            """
            INSERT INTO settings (id, current_garden_id, printer_device)
            VALUES (1, NULL, %s)
            ON CONFLICT (id) DO UPDATE SET printer_device = EXCLUDED.printer_device
            RETURNING printer_device
            """,
            (device,),
        ).fetchone()

        return Printer(device=row["printer_device"])


def _clear_printer() -> Printer | JSONResponse:
    with psycopg.connect(os.environ["DATABASE_URL"], row_factory=dict_row) as conn:
        row = conn.execute(
            """
            INSERT INTO settings (id, current_garden_id, printer_device)
            VALUES (1, NULL, NULL)
            ON CONFLICT (id) DO UPDATE SET printer_device = NULL
            RETURNING printer_device
            """,
        ).fetchone()

        return Printer(device=None)


class SettingsApi(BaseSettingsApi):
    async def get_settings(self) -> Settings:
        return await run_in_threadpool(_get_settings)

    async def update_settings(self, settings_input: SettingsInput) -> Settings:
        return await run_in_threadpool(_update_settings, settings_input)

    async def set_printer(self, printer_input: PrinterInput) -> Printer:
        return await run_in_threadpool(_set_printer, printer_input)

    async def clear_printer(self) -> Printer:
        return await run_in_threadpool(_clear_printer)

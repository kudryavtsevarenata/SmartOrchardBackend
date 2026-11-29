from datetime import date, datetime, time, timedelta, timezone
import os
from typing import Optional
from uuid import UUID

from fastapi.responses import JSONResponse
import psycopg
from psycopg.rows import dict_row
from starlette.concurrency import run_in_threadpool

from app.generated.apis.schedules_api_base import BaseSchedulesApi
from app.generated.models.error import Error
from app.generated.models.error_error import ErrorError
from app.generated.models.schedule import Schedule
from app.generated.models.schedule_input import ScheduleInput


def _error_response(status_code: int, code: str, message: str) -> JSONResponse:
    return JSONResponse(
        status_code=status_code,
        content=Error(error=ErrorError(code=code, message=message)).model_dump(),
    )


def _parse_iso_datetime(dt_str: str) -> Optional[datetime]:
    try:
        dt = datetime.fromisoformat(dt_str)
        if dt.tzinfo is not None:
            dt = dt.astimezone(timezone.utc).replace(tzinfo=None)
        return dt
    except (ValueError, TypeError):
        return None


def _format_iso_datetime(dt: datetime) -> str:
    if dt.second == 0 and dt.microsecond == 0:
        return dt.strftime("%Y-%m-%dT%H:%M")
    return dt.isoformat()


def _list_schedules(
    garden_id: UUID,
    zone_id: Optional[UUID],
    var_date: Optional[date],
) -> list[Schedule] | JSONResponse:
    with psycopg.connect(os.environ["DATABASE_URL"], row_factory=dict_row) as conn:
        garden = conn.execute("SELECT 1 FROM gardens WHERE id = %s", (garden_id,)).fetchone()
        if garden is None:
            return _error_response(404, "NOT_FOUND", "Сад не найден.")

        if zone_id is not None:
            zone = conn.execute(
                "SELECT 1 FROM zones WHERE id = %s AND garden_id = %s",
                (zone_id, garden_id),
            ).fetchone()
            if zone is None:
                return _error_response(404, "NOT_FOUND", "Зона полива не найдена в указанном саду.")

        query = """
            SELECT id, garden_id, zone_id, start_time, end_time
            FROM schedules
            WHERE garden_id = %s
        """
        params: list[object] = [garden_id]

        if zone_id is not None:
            query += " AND zone_id = %s"
            params.append(zone_id)

        if var_date is not None:
            day_start = datetime.combine(var_date, time.min)
            day_end = datetime.combine(var_date + timedelta(days=1), time.min)
            query += " AND start_time < %s AND end_time > %s"
            params.extend([day_end, day_start])

        query += " ORDER BY start_time ASC, id ASC"

        rows = conn.execute(query, params).fetchall()
        return [
            Schedule(
                id=r["id"],
                garden_id=r["garden_id"],
                zone_id=r["zone_id"],
                start=_format_iso_datetime(r["start_time"]),
                end=_format_iso_datetime(r["end_time"]),
            )
            for r in rows
        ]


def _create_schedule(
    garden_id: UUID,
    schedule_input: ScheduleInput,
) -> Schedule | JSONResponse:
    start_dt = _parse_iso_datetime(schedule_input.start)
    end_dt = _parse_iso_datetime(schedule_input.end)

    if start_dt is None or end_dt is None:
        return _error_response(
            422, "VALIDATION_ERROR", "Некорректный формат даты/времени ISO 8601."
        )

    if end_dt <= start_dt:
        return _error_response(
            422, "VALIDATION_ERROR", "Конец интервала должен быть строго позже начала."
        )

    with psycopg.connect(os.environ["DATABASE_URL"], row_factory=dict_row) as conn:
        garden = conn.execute("SELECT 1 FROM gardens WHERE id = %s", (garden_id,)).fetchone()
        if garden is None:
            return _error_response(404, "NOT_FOUND", "Сад не найден.")

        zone = conn.execute(
            "SELECT 1 FROM zones WHERE id = %s AND garden_id = %s",
            (schedule_input.zone_id, garden_id),
        ).fetchone()
        if zone is None:
            return _error_response(
                404, "NOT_FOUND", "Зона полива не найдена в указанном саду."
            )

        overlap = conn.execute(
            """
            SELECT 1 FROM schedules
            WHERE zone_id = %s AND start_time < %s AND end_time > %s
            """,
            (schedule_input.zone_id, end_dt, start_dt),
        ).fetchone()
        if overlap is not None:
            return _error_response(
                409, "CONFLICT", "Пересечение интервалов одной зоны."
            )

        row = conn.execute(
            """
            INSERT INTO schedules (garden_id, zone_id, start_time, end_time)
            VALUES (%s, %s, %s, %s)
            RETURNING id, garden_id, zone_id, start_time, end_time
            """,
            (garden_id, schedule_input.zone_id, start_dt, end_dt),
        ).fetchone()

        return Schedule(
            id=row["id"],
            garden_id=row["garden_id"],
            zone_id=row["zone_id"],
            start=_format_iso_datetime(row["start_time"]),
            end=_format_iso_datetime(row["end_time"]),
        )


def _delete_schedule(garden_id: UUID, schedule_id: UUID) -> None | JSONResponse:
    with psycopg.connect(os.environ["DATABASE_URL"]) as conn:
        garden = conn.execute("SELECT 1 FROM gardens WHERE id = %s", (garden_id,)).fetchone()
        if garden is None:
            return _error_response(404, "NOT_FOUND", "Сад не найден.")

        deleted = conn.execute(
            "DELETE FROM schedules WHERE id = %s AND garden_id = %s",
            (schedule_id, garden_id),
        ).rowcount

        if deleted == 0:
            return _error_response(404, "NOT_FOUND", "Расписание не найдено.")

        return None


class SchedulesApi(BaseSchedulesApi):
    async def list_schedules(
        self,
        garden_id: UUID,
        zone_id: Optional[UUID],
        var_date: Optional[date],
    ) -> list[Schedule]:
        return await run_in_threadpool(_list_schedules, garden_id, zone_id, var_date)

    async def create_schedule(
        self,
        garden_id: UUID,
        schedule_input: ScheduleInput,
    ) -> Schedule:
        return await run_in_threadpool(_create_schedule, garden_id, schedule_input)

    async def delete_schedule(
        self,
        garden_id: UUID,
        schedule_id: UUID,
    ) -> None:
        return await run_in_threadpool(_delete_schedule, garden_id, schedule_id)

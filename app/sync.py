"""Consistent conditional reads for the web and Android clients."""
import os
from uuid import UUID

import psycopg
from fastapi import APIRouter, Response
from psycopg.rows import dict_row
from pydantic import BaseModel

from app.generated.models.crop import Crop
from app.generated.models.expense import Expense
from app.generated.models.garden import Garden
from app.generated.models.observation import Observation
from app.generated.models.printer import Printer
from app.generated.models.schedule import Schedule
from app.generated.models.tree import Tree
from app.generated.models.tree_note import TreeNote
from app.generated.models.zone import Zone
from app.impl.crops import _CROP_SELECT
from app.impl.gardens import _GARDEN_SELECT, _row_to_garden
from app.impl.schedules import _format_iso_datetime

router = APIRouter()


class SyncSettings(BaseModel):
    current_garden_id: UUID | None
    printer: Printer


class Snapshot(BaseModel):
    crops: list[Crop]
    gardens: list[Garden]
    trees_by_garden: dict[str, list[Tree]]
    zones: list[Zone]
    schedules: list[Schedule]
    expenses: list[Expense]
    observations: list[Observation]
    notes: list[TreeNote]
    settings: SyncSettings


class SyncResponse(BaseModel):
    revision: UUID
    data: Snapshot | None


@router.get("/sync", tags=["sync"], summary="Изменения с последней синхронизации")
def read_snapshot(response: Response, since: UUID | None = None) -> SyncResponse:
    response.headers["Cache-Control"] = "no-store"
    with psycopg.connect(os.environ["DATABASE_URL"], row_factory=dict_row) as conn:
        # Every query below must see the same commit as the revision check.
        conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        revision = conn.execute("SELECT revision FROM sync_revision WHERE singleton").fetchone()["revision"]
        if revision == since:
            return SyncResponse(revision=revision, data=None)

        settings = conn.execute("SELECT current_garden_id, printer_device FROM settings WHERE id = 1").fetchone()
        gardens = [_row_to_garden(row) for row in conn.execute(_GARDEN_SELECT + " ORDER BY name, id")]
        trees = {str(g.id): [] for g in gardens}
        for row in conn.execute("SELECT garden_id, id, row, place, status FROM trees ORDER BY garden_id, row, place"):
            trees[str(row.pop("garden_id"))].append(row)

        zones = conn.execute("""
            SELECT z.id, z.garden_id, z.name, z.color,
                   array_agg(zt.tree_id ORDER BY zt.tree_id) AS tree_ids
            FROM zones z JOIN zone_trees zt ON zt.zone_id = z.id
            GROUP BY z.id ORDER BY z.name, z.id
        """).fetchall()
        schedules = conn.execute("""
            SELECT id, garden_id, zone_id, start_time, end_time FROM schedules ORDER BY start_time, id
        """).fetchall()
        for row in schedules:
            row["start"] = _format_iso_datetime(row.pop("start_time"))
            row["end"] = _format_iso_datetime(row.pop("end_time"))

        return SyncResponse(revision=revision, data=Snapshot(
            crops=conn.execute(_CROP_SELECT + " ORDER BY name, variety NULLS FIRST, id").fetchall(),
            gardens=gardens,
            trees_by_garden=trees,
            zones=zones,
            schedules=schedules,
            expenses=conn.execute("""
                SELECT id, garden_id, title, category, trim_scale(quantity)::text AS quantity,
                       unit, trim_scale(price)::text AS price, total_cents, date
                FROM expenses ORDER BY date DESC, id
            """).fetchall(),
            observations=conn.execute("""
                SELECT o.* FROM observations o
                JOIN trees t ON t.id = o.tree_id AND t.garden_id = o.garden_id
                ORDER BY o.created_at DESC, o.id DESC
            """).fetchall(),
            notes=conn.execute("SELECT id, tree_id, text, created_at FROM tree_notes ORDER BY created_at, id").fetchall(),
            settings=SyncSettings(
                current_garden_id=settings["current_garden_id"] if settings else None,
                printer=Printer(device=settings["printer_device"] if settings else None),
            ),
        ))

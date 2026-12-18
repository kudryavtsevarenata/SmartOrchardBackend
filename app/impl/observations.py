import filecmp
import os
import re
import uuid
from datetime import datetime
from pathlib import Path
from uuid import UUID
from typing import List, Optional
from fastapi import UploadFile, HTTPException
from fastapi.responses import FileResponse, JSONResponse
from starlette.concurrency import run_in_threadpool
import psycopg
from psycopg.rows import class_row
from psycopg.types.json import Jsonb

from app.generated.apis.observations_api_base import BaseObservationsApi
from app.generated.models.observation import Observation
from app.generated.models.tree_status import TreeStatus
from app.generated.models.ai_result import AiResult

UPLOAD_DIR = "/srv/uploads"  # Папка внутри Docker-контейнера
MAX_PHOTO_SIZE = 10 * 1024 * 1024
PHOTO_KEY = re.compile(
    r"observations/([\da-f]{8}-(?:[\da-f]{4}-){3}[\da-f]{12}\.(?:jpe?g|png))",
    re.IGNORECASE | re.ASCII,
)

# --- Делал по аналогии crops.py, который как я понял использует синхронные функции для БД ---

# Список осмотров дерева — GET /gardens/{garden_id}/trees/{tree_id}/observations
def db_list_observations(garden_id: UUID, tree_id: UUID) -> List[Observation]:
    with psycopg.connect(os.environ["DATABASE_URL"], row_factory=class_row(Observation)) as conn:
        return conn.execute("""
            SELECT id, garden_id, tree_id, created_at, status, comment, diagnosis, 
                   recommendations, sample_photo, photo_path, original_ai
            FROM observations 
            WHERE garden_id = %s AND tree_id = %s
            ORDER BY created_at DESC, id DESC
        """, (garden_id, tree_id)).fetchall()

# Получить осмотр — GET /gardens/{garden_id}/trees/{tree_id}/observations/{observation_id}
def db_get_observation(garden_id: UUID, tree_id: UUID, observation_id: UUID) -> Observation | None:
    with psycopg.connect(os.environ["DATABASE_URL"], row_factory=class_row(Observation)) as conn:
        return conn.execute("""
            SELECT * FROM observations
            WHERE id = %s AND garden_id = %s AND tree_id = %s
        """, (observation_id, garden_id, tree_id)).fetchone()


def get_photo(garden_id: UUID, tree_id: UUID, observation_id: UUID) -> FileResponse | JSONResponse:
    observation = db_get_observation(garden_id, tree_id, observation_id)
    key = observation.photo_path if observation else None
    match = PHOTO_KEY.fullmatch(key or "")
    if match:
        path = Path(UPLOAD_DIR) / match[1]
        if path.is_file():
            return FileResponse(path, headers={"X-Content-Type-Options": "nosniff"})

    return JSONResponse(
        status_code=404,
        content={"error": {"code": "NOT_FOUND", "message": "Фотография осмотра не найдена."}},
    )


def save_photo(photo: UploadFile) -> Path:
    data = photo.file.read(MAX_PHOTO_SIZE + 1)
    if len(data) > MAX_PHOTO_SIZE:
        raise HTTPException(status_code=422, detail="Размер фото превышает 10 МБ.")
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        extension = ".png"
    elif data.startswith(b"\xff\xd8\xff"):
        extension = ".jpg"
    else:
        raise HTTPException(status_code=422, detail="Поддерживаются только фотографии JPEG и PNG.")

    path = Path(UPLOAD_DIR) / f"{uuid.uuid4()}{extension}"
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        path.write_bytes(data)
    except OSError:
        path.unlink(missing_ok=True)
        raise
    return path


def same_photo(existing: str | None, uploaded: str | None) -> bool:
    if not existing or not uploaded:
        return existing == uploaded
    old = PHOTO_KEY.fullmatch(existing)
    new = PHOTO_KEY.fullmatch(uploaded)
    if not old or not new:
        return False
    path = Path(UPLOAD_DIR) / old[1]
    return path.is_file() and filecmp.cmp(path, Path(UPLOAD_DIR) / new[1], shallow=False)


def db_create_observation(
    garden_id: UUID, tree_id: UUID, status: TreeStatus,
    comment: str, diagnosis: str, recommendations: str,
    sample_photo: bool, photo_path: Optional[str], original_ai: Optional[AiResult],
    observation_id: UUID | None = None, created_at: datetime | None = None,
    previous_status: TreeStatus | None = None,
) -> Observation:
    with psycopg.connect(os.environ["DATABASE_URL"]) as conn:
        # Serialize uploads for this tree, including simultaneous retries.
        tree = conn.execute(
            "SELECT status FROM trees WHERE id = %s AND garden_id = %s FOR UPDATE",
            (tree_id, garden_id),
        ).fetchone()
        if not tree:
            raise HTTPException(status_code=404, detail="NOT_FOUND")

        with conn.cursor(row_factory=class_row(Observation)) as cur:
            if observation_id is not None:
                saved = cur.execute("SELECT * FROM observations WHERE id = %s", (observation_id,)).fetchone()
                if saved:
                    if (saved.garden_id == garden_id and saved.tree_id == tree_id
                            and (created_at is None or saved.created_at == created_at)
                            and saved.status == status and saved.comment == comment
                            and saved.diagnosis == diagnosis and saved.recommendations == recommendations
                            and saved.sample_photo == sample_photo and saved.original_ai == original_ai
                            and same_photo(saved.photo_path, photo_path)):
                        return saved
                    raise HTTPException(409, "Этот идентификатор уже занят другим осмотром.")

            # A second device may already have reported the same change while this one was offline.
            baseline = previous_status.value if previous_status is not None else tree[0]
            if not any([comment.strip(), photo_path, diagnosis.strip(), sample_photo, baseline != status.value]):
                raise HTTPException(422, "Для осмотра нужны комментарий, фото, диагноз или изменение статуса дерева.")

            ai_json = Jsonb(original_ai.model_dump()) if original_ai else None
            try:
                obs = cur.execute("""
                    INSERT INTO observations (id, created_at, garden_id, tree_id, status, comment,
                                              diagnosis, recommendations, sample_photo, photo_path, original_ai)
                    VALUES (%s, COALESCE(%s, clock_timestamp()), %s, %s, %s, %s, %s, %s, %s, %s, %s)
                    RETURNING *
                """, (observation_id or uuid.uuid4(), created_at, garden_id, tree_id, status.value,
                      comment, diagnosis, recommendations, sample_photo, photo_path, ai_json)).fetchone()
            except psycopg.errors.UniqueViolation as exc:
                raise HTTPException(409, "Этот идентификатор уже занят другим осмотром.") from exc

        # An older offline inspection must not roll back the current tree status.
        conn.execute("""
            UPDATE trees SET status = (
                SELECT status FROM observations WHERE tree_id = %s AND garden_id = %s
                ORDER BY created_at DESC, id DESC LIMIT 1
            ) WHERE id = %s
        """, (tree_id, garden_id, tree_id))
        return obs


# --- КЛАСС API ---

class ObservationsApi(BaseObservationsApi):
    
    async def list_observations(self, garden_id: UUID, tree_id: UUID) -> List[Observation]:
        return await run_in_threadpool(db_list_observations, garden_id, tree_id)

    async def get_observation(self, garden_id: UUID, tree_id: UUID, observation_id: UUID) -> Observation:
        observation = await run_in_threadpool(db_get_observation, garden_id, tree_id, observation_id)
        if observation is None:
            raise HTTPException(status_code=404, detail="NOT_FOUND")
        return observation

    async def get_observation_photo(
        self, garden_id: UUID, tree_id: UUID, observation_id: UUID
    ) -> FileResponse | JSONResponse:
        return await run_in_threadpool(get_photo, garden_id, tree_id, observation_id)

    async def create_observation(
        self, garden_id: UUID, tree_id: UUID, status: TreeStatus, 
        comment: Optional[str], diagnosis: Optional[str], 
        recommendations: Optional[str], sample_photo: Optional[bool], 
        photo: Optional[UploadFile], original_ai: Optional[AiResult],
        observation_id: UUID | None = None, created_at: datetime | None = None,
        previous_status: TreeStatus | None = None,
    ) -> Observation:

        path = await run_in_threadpool(save_photo, photo) if photo is not None else None
        photo_path = f"observations/{path.name}" if path else None
        try:
            result = await run_in_threadpool(
                db_create_observation, garden_id, tree_id, status,
                comment or "", diagnosis or "", recommendations or "",
                bool(sample_photo), photo_path, original_ai, observation_id, created_at, previous_status,
            )
        except Exception:
            if path is not None:
                await run_in_threadpool(path.unlink, missing_ok=True)
            raise
        if path is not None and result.photo_path != photo_path:
            await run_in_threadpool(path.unlink, missing_ok=True)
        return result

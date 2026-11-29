import os
import json
import uuid
import shutil
from datetime import datetime
from uuid import UUID
from typing import List, Optional
from fastapi import UploadFile, HTTPException
from starlette.concurrency import run_in_threadpool
import psycopg
from psycopg.rows import class_row, dict_row
from psycopg.types.json import Jsonb

from app.generated.apis.observations_api_base import BaseObservationsApi
from app.generated.models.observation import Observation
from app.generated.models.tree_status import TreeStatus
from app.generated.models.ai_result import AiResult

UPLOAD_DIR = "/srv/uploads"  # Папка внутри Docker-контейнера
os.makedirs(UPLOAD_DIR, exist_ok=True)

# --- Делал по аналогии crops.py, который как я понял использует синхронные функции для БД ---

# Список осмотров дерева — GET /gardens/{garden_id}/trees/{tree_id}/observations
def db_list_observations(garden_id: UUID, tree_id: UUID) -> List[Observation]:
    with psycopg.connect(os.environ["DATABASE_URL"], row_factory=class_row(Observation)) as conn:
        return conn.execute("""
            SELECT id, garden_id, tree_id, created_at, status, comment, diagnosis, 
                   recommendations, sample_photo, photo_path, original_ai
            FROM observations 
            WHERE garden_id = %s AND tree_id = %s
            ORDER BY created_at DESC
        """, (garden_id, tree_id)).fetchall()

# Получить осмотр — GET /gardens/{garden_id}/trees/{tree_id}/observations/{observation_id}
def db_get_observation(garden_id: UUID, tree_id: UUID, observation_id: UUID) -> Observation:
    with psycopg.connect(os.environ["DATABASE_URL"], row_factory=class_row(Observation)) as conn:
        obs = conn.execute("""
            SELECT * FROM observations 
            WHERE id = %s AND garden_id = %s AND tree_id = %s
        """, (observation_id, garden_id, tree_id)).fetchone()
        if not obs:
            raise HTTPException(status_code=404, detail="NOT_FOUND")
        return obs

# Создать осмотр — POST /gardens/{garden_id}/trees/{tree_id}/observations
def db_create_observation(garden_id: UUID, tree_id: UUID, status: TreeStatus, 
                          comment: str, diagnosis: str, recommendations: str, 
                          sample_photo: bool, photo_path: Optional[str], original_ai: Optional[AiResult]) -> Observation:
    with psycopg.connect(os.environ["DATABASE_URL"], row_factory=class_row(Observation)) as conn:
        # 1. Проверяем, существует ли дерево (иначе 404)
        tree_exists = conn.execute("SELECT 1 FROM trees WHERE id = %s AND garden_id = %s", (tree_id, garden_id)).fetchone()
        if not tree_exists:
            raise HTTPException(status_code=404, detail="NOT_FOUND")

        # 2. Обновляем статус дерева
        conn.execute("UPDATE trees SET status = %s WHERE id = %s", (status, tree_id))

        # 3. Создаем осмотр
        ai_json = Jsonb(original_ai.model_dump()) if original_ai else None

        obs = conn.execute("""
            INSERT INTO observations (garden_id, tree_id, status, comment, diagnosis, recommendations, sample_photo, photo_path, original_ai)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
            RETURNING *
        """, (garden_id, tree_id, status, comment, diagnosis, recommendations, sample_photo, photo_path, ai_json)).fetchone()
        
        conn.commit()
        return obs

# --- КЛАСС API ---

class ObservationsApi(BaseObservationsApi):
    
    async def list_observations(self, garden_id: UUID, tree_id: UUID) -> List[Observation]:
        return await run_in_threadpool(db_list_observations, garden_id, tree_id)

    async def get_observation(self, garden_id: UUID, tree_id: UUID, observation_id: UUID) -> Observation:
        return await run_in_threadpool(db_get_observation, garden_id, tree_id, observation_id)

    async def create_observation(
        self, garden_id: UUID, tree_id: UUID, status: TreeStatus, 
        comment: Optional[str], diagnosis: Optional[str], 
        recommendations: Optional[str], sample_photo: Optional[bool], 
        photo: Optional[UploadFile], original_ai: Optional[AiResult]
    ) -> Observation:
        
        # Валидация по ТЗ: "Для ручного осмотра нужны комментарий, фото или изменение статуса."
        # Будет выдавать ошибку, если ничего из этого нет
        if not any([comment, photo, diagnosis]):
            raise HTTPException(status_code=422, detail="VALIDATION_ERROR: Empty observation")

        photo_path = None
        
        # Сохраняем фото, если оно есть (буду сохранять на диске)
        if photo:
            file_extension = os.path.splitext(photo.filename)[1]
            unique_filename = f"{uuid.uuid4()}{file_extension}"
            photo_path = f"observations/{unique_filename}"
            full_path = os.path.join(UPLOAD_DIR, unique_filename)
            
            with open(full_path, "wb") as buffer:
                shutil.copyfileobj(photo.file, buffer)
                
        # Вызываем функцию БД в пуле потоков
        return await run_in_threadpool(
            db_create_observation, garden_id, tree_id, status, 
            comment or "", diagnosis or "", recommendations or "", 
            bool(sample_photo), photo_path, original_ai
        )
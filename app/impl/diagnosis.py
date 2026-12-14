import os
import httpx
from starlette.concurrency import run_in_threadpool
from fastapi import HTTPException, UploadFile
from app.generated.apis.diagnosis_api_base import BaseDiagnosisApi
from app.generated.models.ai_result import AiResult

MAX_FILE_SIZE = 10 * 1024 * 1024  # 10 MB
AI_SERVICE_URL = os.environ.get("AI_SERVICE_URL", "http://ai-service:5000/predict")


def process_ai_analysis(file_bytes: bytes, filename: str) -> dict:
    # Здесь должен быть реальный вызов нейронки, поэтому пока оставлю заглушку
    # Реальный вызов скорее всего будет через request к внешнему сервису на ollama
    # Заглушка сделана по структуре AiResult, если я правильно её понял
    # return {
    #     "disease_id": "apple_scab",
    #     "confidence": 0.95,
    #     "recommendations": "Обработайте дерево фунгицидом."
    # }

    # Пример реального вызова нейронки
    files = {"file": (filename, file_bytes, "image/jpeg")}
    try:
        # Таймаут 30 секунд (по условию AI-диагностики)
        response = httpx.post(AI_SERVICE_URL, files=files, timeout=30.0)
        response.raise_for_status()
        data = response.json()
        # AI-сервис должен вернуть JSON вида: {"diagnosis": "...", "recommendations": "..."}
        return data
    except httpx.TimeoutException:
        raise HTTPException(status_code=503, detail="SERVICE_UNAVAILABLE")
    except Exception as e:
        raise HTTPException(status_code=422, detail="ANALYSIS_FAILED")

# Запустить анализ POST /diagnosis/analyze
class DiagnosisApi(BaseDiagnosisApi):
    async def analyze_photo(self, photo: UploadFile | None, sample_photo: bool) -> AiResult:
        if sample_photo:
            return AiResult(
                diagnosis="Тестовый диагноз",
                recommendations="Тестовые рекомендации"
            )
        if photo is None:
            raise HTTPException(status_code=400, detail="NO_PHOTO")

        # 1. Читаем файл
        content = await photo.read()
        
        # 2. Проверяем размер
        if len(content) > MAX_FILE_SIZE:
            raise HTTPException(status_code=400, detail="FILE_TOO_LARGE")
            
        # 3. Проверяем формат
        if not photo.filename or not photo.filename.lower().endswith(('.jpg', '.jpeg', '.png')):
            raise HTTPException(status_code=400, detail="INVALID_FORMAT")

        # 4. Отправляем нейронке в отдельном потоке
        try:
            result_data = await run_in_threadpool(process_ai_analysis, content, photo.filename)
            return AiResult(
            diagnosis=result_data.get("diagnosis", "Неизвестно"),
            recommendations=result_data.get("recommendations", "Требуется консультация агронома")
        )
        except HTTPException:
            raise
        except Exception:
            raise HTTPException(status_code=422, detail="ANALYSIS_FAILED")

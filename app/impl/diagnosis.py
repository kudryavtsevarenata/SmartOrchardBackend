import os
from starlette.concurrency import run_in_threadpool
from fastapi import HTTPException, UploadFile
from app.generated.apis.diagnosis_api_base import BaseDiagnosisApi
from app.generated.models.ai_result import AiResult

MAX_FILE_SIZE = 10 * 1024 * 1024  # 10 MB

def process_ai_analysis(file_bytes: bytes, filename: str) -> dict:
    # Здесь должен быть реальный вызов нейронки, поэтому пока оставлю заглушку
    # Реальный вызов скорее всего будет через request к внешнему сервису на ollama
    # Заглушка сделана по структуре AiResult, если я правильно её понял
    return {
        "disease_id": "apple_scab",
        "confidence": 0.95,
        "recommendations": "Обработайте дерево фунгицидом."
    }

# Запустить анализ POST /diagnosis/analyze
class DiagnosisApi(BaseDiagnosisApi):
    async def analyze_photo(self, sample_photo: UploadFile) -> AiResult:
        if not sample_photo:
            raise HTTPException(status_code=400, detail="NO_PHOTO")
        
        # 1. Читаем файл
        content = await sample_photo.read()
        
        # 2. Проверяем размер
        if len(content) > MAX_FILE_SIZE:
            raise HTTPException(status_code=400, detail="FILE_TOO_LARGE")
            
        # 3. Проверяем формат
        if not sample_photo.filename.lower().endswith(('.jpg', '.jpeg', '.png')):
            raise HTTPException(status_code=400, detail="INVALID_FORMAT")

        # 4. Отправляем нейронке в отдельном потоке
        try:
            result_data = await run_in_threadpool(process_ai_analysis, content, sample_photo.filename)
            return AiResult(**result_data)
        except Exception as e:
            raise HTTPException(status_code=422, detail="ANALYSIS_FAILED")
import os

from fastapi import UploadFile
from fastapi.responses import JSONResponse
import httpx
from starlette.concurrency import run_in_threadpool

from app.generated.apis.diagnosis_api_base import BaseDiagnosisApi
from app.generated.models.ai_result import AiResult
from app.generated.models.error import Error
from app.generated.models.error_error import ErrorError

MAX_FILE_SIZE = 10 * 1024 * 1024  # 10 MB
AI_SERVICE_URL = os.environ.get("AI_SERVICE_URL", "http://ai-service:5000/predict")
_ALLOWED_EXTS = {".jpg", ".jpeg", ".png"}
_ALLOWED_TYPES = {"image/jpeg", "image/jpg", "image/png"}


def _error_response(status_code: int, code: str, message: str) -> JSONResponse:
    return JSONResponse(
        status_code=status_code,
        content=Error(error=ErrorError(code=code, message=message)).model_dump(),
    )


def process_ai_analysis(
    file_bytes: bytes,
    filename: str,
    content_type: str = "image/jpeg",
) -> AiResult | JSONResponse:
    files = {"file": (filename, file_bytes, content_type)}
    try:
        # Таймаут 30 секунд по спецификации OpenAPI
        response = httpx.post(AI_SERVICE_URL, files=files, timeout=30.0)
        response.raise_for_status()
        data = response.json()
    except (httpx.TimeoutException, httpx.ConnectError):
        return _error_response(
            503, "SERVICE_UNAVAILABLE", "Сервис диагностики временно недоступен."
        )
    except httpx.HTTPStatusError as exc:
        if exc.response.status_code >= 500:
            return _error_response(
                503, "SERVICE_UNAVAILABLE", "Сервис диагностики временно недоступен."
            )
        return _error_response(
            422, "ANALYSIS_FAILED", "Не удалось проанализировать изображение."
        )
    except Exception:
        return _error_response(
            422, "ANALYSIS_FAILED", "Не удалось обработать ответ сервиса диагностики."
        )

    diagnosis = str(data.get("diagnosis") or "").strip()
    recommendations = str(data.get("recommendations") or "").strip()
    if not diagnosis or not recommendations:
        return _error_response(
            422, "ANALYSIS_FAILED", "Сервис диагностики вернул неполный результат."
        )

    return AiResult(diagnosis=diagnosis, recommendations=recommendations)


class DiagnosisApi(BaseDiagnosisApi):
    async def analyze_photo(
        self, photo: UploadFile | None, sample_photo: bool
    ) -> AiResult | JSONResponse:
        if sample_photo:
            return AiResult(
                diagnosis="Грибковая пятнистость / Клястероспориоз (демо)",
                recommendations=(
                    "Симптомы: Округлые светло-коричневые или бурые пятна с тёмной каймой, "
                    "подсыхание и выпадение ткани (дырчатость).\n"
                    "Агротехника: Сбор и уничтожение опавшей листвы осенью; вырезка усохших и камедетечащих побегов.\n"
                    "Биозащита: Обработка препаратами на основе сенной палочки (Фитоспорин-М, Алирин-Б) каждые 10–14 дней.\n"
                    "Химобработка: Ранневесеннее опрыскивание 3% бордоской жидкостью; по вегетации — Скор или Хорус."
                ),
            )

        if photo is None:
            return _error_response(
                400,
                "NO_PHOTO",
                "Добавьте фото или включите деморежим (sample_photo).",
            )

        content = await photo.read()
        if not content:
            return _error_response(400, "NO_PHOTO", "Передан пустой файл изображения.")

        if len(content) > MAX_FILE_SIZE:
            return _error_response(
                422, "ANALYSIS_FAILED", "Размер изображения не должен превышать 10 МБ."
            )

        filename = photo.filename or "photo.jpg"
        content_type = (photo.content_type or "").lower()
        ext = os.path.splitext(filename)[1].lower()
        if (ext and ext not in _ALLOWED_EXTS) or (
            not ext and content_type not in _ALLOWED_TYPES
        ):
            return _error_response(
                422,
                "ANALYSIS_FAILED",
                "Поддерживаются только изображения в формате JPEG или PNG.",
            )

        upload_type = content_type if content_type in _ALLOWED_TYPES else "image/jpeg"
        return await run_in_threadpool(process_ai_analysis, content, filename, upload_type)

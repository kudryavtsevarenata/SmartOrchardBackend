# coding: utf-8

from typing import ClassVar, Dict, List, Tuple  # noqa: F401

from fastapi import UploadFile
from app.generated.models.ai_result import AiResult
from app.generated.models.error import Error


class BaseDiagnosisApi:
    subclasses: ClassVar[Tuple] = ()

    def __init_subclass__(cls, **kwargs):
        super().__init_subclass__(**kwargs)
        BaseDiagnosisApi.subclasses = BaseDiagnosisApi.subclasses + (cls,)
    async def analyze_photo(
        self,
        photo: UploadFile | None,
        sample_photo: bool,
    ) -> AiResult:
        """Запланированный метод для подключения модели. Анализ предшествует сохранению осмотра. Таймаут модели 30 секунд."""
        ...

from pathlib import Path

from fastapi import FastAPI, File, HTTPException, UploadFile
from PIL import Image, UnidentifiedImageError
from starlette.concurrency import run_in_threadpool

from predictor import AlmondDiseasePredictor

WEIGHTS_DIR = Path(__file__).resolve().parent / "weights"

app = FastAPI(title="SmartOrchard AI Service", version="1.0.0")
predictor = AlmondDiseasePredictor(WEIGHTS_DIR)


@app.get("/health")
async def health() -> dict:
    return {"status": "ok"}


@app.post("/predict")
async def predict(file: UploadFile = File(...)) -> dict:
    content = await file.read()
    if not content:
        raise HTTPException(status_code=422, detail="Empty image file")

    try:
        return await run_in_threadpool(predictor.predict, content)
    except (UnidentifiedImageError, Image.DecompressionBombError, ValueError) as exc:
        raise HTTPException(status_code=422, detail=f"Invalid image: {exc}") from exc
    except Exception as exc:
        raise HTTPException(status_code=422, detail=f"Prediction failed: {exc}") from exc

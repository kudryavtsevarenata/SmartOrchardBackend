import io
import json
from pathlib import Path

import numpy as np
import onnxruntime as ort
from PIL import Image, ImageOps

from protocols import PROTOCOLS, format_recommendations

Image.MAX_IMAGE_PIXELS = 40_000_000


class AlmondDiseasePredictor:
    """ONNX CPU classifier for Amygdalus L. leaf and shoot conditions."""

    def __init__(self, weights_dir: Path) -> None:
        self.labels: list[str] = json.loads(
            (weights_dir / "labels.json").read_text(encoding="utf-8")
        )
        self.processor: dict = json.loads(
            (weights_dir / "preprocessor_config.json").read_text(encoding="utf-8")
        )
        options = ort.SessionOptions()
        options.intra_op_num_threads = 2
        options.inter_op_num_threads = 1
        self.session = ort.InferenceSession(
            str(weights_dir / "model.onnx"),
            sess_options=options,
            providers=["CPUExecutionProvider"],
        )
        self.input_name = self.session.get_inputs()[0].name

    def _preprocess(self, image_bytes: bytes) -> np.ndarray:
        image = ImageOps.exif_transpose(Image.open(io.BytesIO(image_bytes))).convert("RGB")
        edge = int(self.processor["size"]["shortest_edge"])
        width, height = image.size
        if width <= height:
            resized = (edge, max(1, int(height * edge / width)))
        else:
            resized = (max(1, int(width * edge / height)), edge)
        image = image.resize(resized, Image.Resampling.BILINEAR)

        crop = self.processor["crop_size"]
        crop_w, crop_h = int(crop["width"]), int(crop["height"])
        left = (image.width - crop_w) // 2
        top = (image.height - crop_h) // 2
        image = image.crop((left, top, left + crop_w, top + crop_h))

        pixels = np.asarray(image, dtype=np.float32) * float(self.processor["rescale_factor"])
        mean = np.asarray(self.processor["image_mean"], dtype=np.float32)
        std = np.asarray(self.processor["image_std"], dtype=np.float32)
        pixels = (pixels - mean) / std
        return np.transpose(pixels, (2, 0, 1))[None].astype(np.float32)

    def predict(self, image_bytes: bytes) -> dict:
        pixels = self._preprocess(image_bytes)
        logits = self.session.run(None, {self.input_name: pixels})[0][0]
        if logits.shape != (len(self.labels),) or not np.isfinite(logits).all():
            raise ValueError(f"Unexpected model output shape: {logits.shape}")

        exp = np.exp(logits - logits.max())
        probabilities = exp / exp.sum()
        indices = np.argsort(-probabilities)

        top_idx = int(indices[0])
        top_label = self.labels[top_idx]
        top_score = float(probabilities[top_idx])
        second_score = float(probabilities[int(indices[1])]) if len(indices) > 1 else 0.0

        uncertain = (
            top_label == "other"
            or top_score < 0.72
            or (top_score - second_score) < 0.20
        )

        protocol = PROTOCOLS.get(top_label, PROTOCOLS["other"])
        diagnosis = protocol["title"]
        recommendations = format_recommendations(top_label, top_score, uncertain)

        return {
            "diagnosis": diagnosis,
            "recommendations": recommendations,
            "label": top_label,
            "confidence": round(top_score, 4),
            "uncertain": uncertain,
        }

"""Integration test. Use a dedicated disposable PostgreSQL database and upload directory."""
import base64
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
import os
from pathlib import Path
import unittest
from uuid import uuid4

from fastapi.testclient import TestClient

from app.main import app
from app.impl.observations import UPLOAD_DIR

PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
)


@unittest.skipUnless(os.environ.get("ORCHARD_DISPOSABLE_DB") == "1", "requires a disposable database")
class ObservationHistoryTest(unittest.TestCase):
    def test_history_and_retries(self):
        with TestClient(app) as api:
            crop = api.post("/v1/crops", json=dict(name="Вишня " + uuid4().hex[:6], prefix="ВШ",
                                                   row_spacing="5", tree_spacing="4")).raise_for_status().json()
            garden = api.post("/v1/gardens", json=dict(
                name="Тест истории", crop_id=crop["id"], area_ha="0.004",
                planting_date="2026-01-01", places_per_row=2,
            )).raise_for_status().json()
            trees = f'/v1/gardens/{garden["id"]}/trees'
            first, other = api.get(trees).raise_for_status().json()
            path = f'{trees}/{first["id"]}/observations'
            other_path = f'{trees}/{other["id"]}/observations'
            fields = dict(observation_id=str(uuid4()), created_at="2026-10-14T10:21:03.123456+05:00",
                          status="HEALTHY", comment="Новый осмотр", diagnosis="Здорово",
                          recommendations="Наблюдать", original_ai='{"diagnosis":"А","recommendations":"Б"}')
            files = {"photo": ("leaf.png", PNG, "image/png")}
            before = set(Path(UPLOAD_DIR).glob("*"))
            with ThreadPoolExecutor(max_workers=3) as pool:
                results = list(pool.map(lambda _: api.post(path, data=fields, files=files), range(3)))
            for result in results:
                self.assertEqual(result.status_code, 201, result.text)
                self.assertEqual(result.json(), results[0].json())
            saved = results[0].json()
            self.assertEqual(saved["id"], fields["observation_id"])
            self.assertEqual(datetime.fromisoformat(saved["created_at"]), datetime.fromisoformat(fields["created_at"]))
            self.assertEqual(saved["original_ai"]["diagnosis"], "А")
            self.assertEqual(api.get(f'{path}/{saved["id"]}/photo').content, PNG)
            version = api.get("/v1/sync").json()["revision"]
            self.assertEqual(api.post(path, data=fields, files=files).json(), saved)
            self.assertEqual(api.post(path, data={**fields, "comment": "Иная запись"}, files=files).status_code, 409)
            self.assertEqual(api.post(other_path, data=fields, files=files).status_code, 409)
            self.assertEqual(api.post(path, data=fields, files={"photo": ("new.png", PNG+b"!", "image/png")}).status_code, 409)
            self.assertEqual(len(set(Path(UPLOAD_DIR).glob("*")) - before), 1)
            self.assertIsNone(api.get("/v1/sync", params={"since": version}).json()["data"])
            old = dict(observation_id=str(uuid4()), created_at="2026-10-12T15:00:00Z",
                       status="WARNING", comment="Осмотр без сети")
            self.assertEqual(api.post(path, data=old).status_code, 201)
            history = api.get(path).json()
            self.assertEqual([row["id"] for row in history], [saved["id"], old["observation_id"]])
            self.assertEqual(api.get(other_path).json(), [])
            self.assertEqual(api.get(trees).json()[0]["status"], "HEALTHY")
            data = api.get("/v1/sync", params={"since": version}).json()["data"]
            self.assertEqual([o for o in data["observations"] if o["tree_id"] == first["id"]], history)
            self.assertEqual(api.post(other_path, data={"status": "WARNING"}).status_code, 201)
            change = dict(status="WARNING", previous_status="UNKNOWN", observation_id=str(uuid4()),
                          created_at="2026-10-10T13:00:00+05:00")
            self.assertEqual(api.post(other_path, data=change).status_code, 201)
            self.assertEqual(api.post(other_path, data=change).status_code, 201)
            self.assertEqual(len(api.get(other_path).json()), 2)
            self.assertEqual(api.post(other_path, data={"status": "WARNING"}).status_code, 422)
            self.assertEqual(api.post(other_path, data={"status": "WARNING", "created_at": "2026-10-11T13:00:00"}).status_code, 422)


if __name__ == "__main__":
    unittest.main()

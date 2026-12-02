from __future__ import annotations

import json
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path

from core import ConversionService
from engines import app_web_dir
from server import FormatKitServer


class ServerTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.temp = tempfile.TemporaryDirectory(
            prefix="formatkit-server-test-",
            dir=Path(__file__).resolve().parent,
        )
        cls.service = ConversionService(
            output_dir=Path(cls.temp.name) / "outputs",
            work_parent=Path(cls.temp.name),
        )
        cls.server = FormatKitServer(
            ("127.0.0.1", 0),
            cls.service,
            "test-token",
            app_web_dir(),
        )
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.base = f"http://127.0.0.1:{cls.server.server_port}"

    @classmethod
    def tearDownClass(cls) -> None:
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join(timeout=5)
        cls.service.shutdown()
        cls.temp.cleanup()

    def test_index_is_served(self) -> None:
        with urllib.request.urlopen(self.base + "/", timeout=5) as response:
            data = response.read().decode("utf-8")
        self.assertIn("FormatKit", data)
        self.assertIn("本地格式转换", data)

    def test_status_requires_token(self) -> None:
        with self.assertRaises(urllib.error.HTTPError) as raised:
            urllib.request.urlopen(self.base + "/api/status", timeout=5)
        self.assertEqual(raised.exception.code, 401)

        request = urllib.request.Request(
            self.base + "/api/status",
            headers={"X-FormatKit-Token": "test-token"},
        )
        with urllib.request.urlopen(request, timeout=5) as response:
            data = response.read().decode("utf-8")
        self.assertIn('"name": "FormatKit"', data)

    def test_packs_endpoint_lists_engines(self) -> None:
        request = urllib.request.Request(
            self.base + "/api/packs",
            headers={"X-FormatKit-Token": "test-token"},
        )
        with urllib.request.urlopen(request, timeout=5) as response:
            payload = json.loads(response.read().decode("utf-8"))
        ids = [item["id"] for item in payload["packs"]]
        self.assertEqual(ids, ["libreoffice", "pandoc"])
        self.assertIn("installed", payload["packs"][0])

    def test_upload_preflight_convert_and_download(self) -> None:
        boundary = "----FormatKitTestBoundary"
        file_data = "# API 集成测试\n\n这是一份上传转换测试。\n".encode("utf-8")
        body = (
            f"--{boundary}\r\n"
            'Content-Disposition: form-data; name="files"; filename="api-test.md"\r\n'
            "Content-Type: text/markdown\r\n\r\n"
        ).encode("utf-8") + file_data + f"\r\n--{boundary}--\r\n".encode("utf-8")
        request = urllib.request.Request(
            self.base + "/api/upload",
            data=body,
            method="POST",
            headers={
                "X-FormatKit-Token": "test-token",
                "Content-Type": f"multipart/form-data; boundary={boundary}",
            },
        )
        with urllib.request.urlopen(request, timeout=10) as response:
            uploaded = json.loads(response.read().decode("utf-8"))
        file_id = uploaded["files"][0]["id"]

        body = json.dumps({"file_id": file_id, "target": "html"}).encode("utf-8")
        request = urllib.request.Request(
            self.base + "/api/preflight",
            data=body,
            method="POST",
            headers={
                "X-FormatKit-Token": "test-token",
                "Content-Type": "application/json",
            },
        )
        with urllib.request.urlopen(request, timeout=10) as response:
            preflight = json.loads(response.read().decode("utf-8"))
        self.assertTrue(preflight["can_convert"])

        body = json.dumps({"file_ids": [file_id], "target": "html"}).encode("utf-8")
        request = urllib.request.Request(
            self.base + "/api/jobs",
            data=body,
            method="POST",
            headers={
                "X-FormatKit-Token": "test-token",
                "Content-Type": "application/json",
            },
        )
        with urllib.request.urlopen(request, timeout=10) as response:
            submitted = json.loads(response.read().decode("utf-8"))
        job_id = submitted["job_ids"][0]

        deadline = time.time() + 30
        job = None
        while time.time() < deadline:
            request = urllib.request.Request(
                self.base + "/api/jobs",
                headers={"X-FormatKit-Token": "test-token"},
            )
            with urllib.request.urlopen(request, timeout=10) as response:
                jobs = json.loads(response.read().decode("utf-8"))["jobs"]
            job = next((item for item in jobs if item["id"] == job_id), None)
            if job and job["status"] in {"done", "failed", "skipped"}:
                break
            time.sleep(0.1)
        self.assertIsNotNone(job)
        self.assertEqual(job["status"], "done", job.get("error"))

        with urllib.request.urlopen(
            self.base + f"/api/download/{job_id}?token=test-token",
            timeout=10,
        ) as response:
            downloaded = response.read().decode("utf-8")
        self.assertIn("API 集成测试", downloaded)


if __name__ == "__main__":
    unittest.main()

from __future__ import annotations

import tempfile
import threading
import time
import unittest
from pathlib import Path

from core import ConversionService


def _make_docx(path: Path) -> None:
    from docx import Document

    document = Document()
    document.add_heading("FormatKit 转换测试", level=1)
    document.add_paragraph("这是一份用于验证 DOCX 转 PDF 和 HTML 的测试文档。")
    table = document.add_table(rows=2, cols=2)
    table.cell(0, 0).text = "格式"
    table.cell(0, 1).text = "说明"
    table.cell(1, 0).text = "PDF"
    table.cell(1, 1).text = "版面固定"
    document.save(path)


def _make_pdf(path: Path, image_path: Path | None = None) -> None:
    try:
        import pymupdf as fitz
    except ImportError:
        import fitz  # type: ignore

    document = fitz.open()
    page = document.new_page()
    if image_path:
        page.insert_image(page.rect, filename=str(image_path))
    else:
        page.insert_text((72, 80), "FormatKit PDF conversion test", fontsize=18)
        page.insert_text((72, 115), "Readable text layer for PDF to Word.", fontsize=11)
    document.save(path)
    document.close()


def _make_image(path: Path) -> None:
    from PIL import Image, ImageDraw

    image = Image.new("RGB", (640, 420), "#f2f8f5")
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle((50, 50, 590, 370), radius=24, fill="#0b7f72")
    draw.text((90, 150), "FORMATKIT", fill="white")
    image.save(path)


class ConversionTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.temp = tempfile.TemporaryDirectory(
            prefix="formatkit-tests-",
            dir=Path(__file__).resolve().parent,
        )
        cls.root = Path(cls.temp.name)
        cls.fixtures = cls.root / "fixtures"
        cls.outputs = cls.root / "outputs"
        cls.fixtures.mkdir()
        cls.outputs.mkdir()

        cls.markdown = cls.fixtures / "sample.md"
        cls.markdown.write_text(
            "# FormatKit\n\n这是一段 **Markdown** 测试。\n\n- PDF\n- Word\n- HTML\n",
            encoding="utf-8",
        )
        cls.image = cls.fixtures / "sample.png"
        _make_image(cls.image)
        cls.pdf = cls.fixtures / "text.pdf"
        _make_pdf(cls.pdf)
        cls.scanned = cls.fixtures / "scanned.pdf"
        _make_pdf(cls.scanned, cls.image)
        cls.docx = cls.fixtures / "sample.docx"
        _make_docx(cls.docx)

        cls.service = ConversionService(output_dir=cls.outputs, work_parent=cls.root)

    @classmethod
    def tearDownClass(cls) -> None:
        cls.service.shutdown()
        cls.temp.cleanup()

    def _upload(self, path: Path):
        with path.open("rb") as handle:
            return self.service.add_upload(path.name, handle)

    def _convert(self, path: Path, target: str) -> dict:
        upload = self._upload(path)
        job_id = self.service.submit([upload.id], target)[0]
        deadline = time.time() + 120
        while time.time() < deadline:
            job = self.service.get_job(job_id)
            if job and job["status"] in {"done", "failed", "skipped"}:
                return job
            time.sleep(0.1)
        self.fail("转换任务超时")

    def test_scan_pdf_is_blocked(self) -> None:
        upload = self._upload(self.scanned)
        result = self.service.preflight(upload.id, "docx")
        self.assertFalse(result["can_convert"])
        self.assertEqual(result["status"], "scan_unsupported")
        self.assertTrue(result["details"]["scanned"])

    def test_image_to_pdf(self) -> None:
        job = self._convert(self.image, "pdf")
        self.assertEqual(job["status"], "done", job["error"])
        output = self.outputs / job["output_name"]
        self.assertTrue(output.is_file())
        self.assertGreater(output.stat().st_size, 1000)
        self.assertTrue(output.stem.startswith("sample"))

    def test_markdown_to_html(self) -> None:
        job = self._convert(self.markdown, "html")
        self.assertEqual(job["status"], "done", job["error"])
        text = (self.outputs / job["output_name"]).read_text(encoding="utf-8")
        self.assertIn("FormatKit", text)
        self.assertIn("<h1", text.lower())

    def test_pdf_to_text(self) -> None:
        job = self._convert(self.pdf, "txt")
        self.assertEqual(job["status"], "done", job["error"])
        text = (self.outputs / job["output_name"]).read_text(encoding="utf-8")
        self.assertIn("FormatKit PDF conversion test", text)

    def test_pdf_to_docx(self) -> None:
        job = self._convert(self.pdf, "docx")
        self.assertEqual(job["status"], "done", job["error"])
        output = self.outputs / job["output_name"]
        self.assertTrue(output.is_file())
        self.assertGreater(output.stat().st_size, 1000)
        self.assertTrue(output.stem.startswith("text"))

    def test_docx_to_pdf(self) -> None:
        job = self._convert(self.docx, "pdf")
        self.assertEqual(job["status"], "done", job["error"])
        output = self.outputs / job["output_name"]
        self.assertTrue(output.is_file())
        self.assertGreater(output.stat().st_size, 1000)

    def test_docx_to_html(self) -> None:
        job = self._convert(self.docx, "html")
        self.assertEqual(job["status"], "done", job["error"])
        text = (self.outputs / job["output_name"]).read_text(encoding="utf-8")
        self.assertIn("FormatKit", text)

    def test_docx_to_markdown(self) -> None:
        job = self._convert(self.docx, "md")
        self.assertEqual(job["status"], "done", job["error"])
        text = (self.outputs / job["output_name"]).read_text(encoding="utf-8")
        self.assertIn("FormatKit", text)
        self.assertIn("转换测试", text)

    def test_html_to_markdown(self) -> None:
        html_source = self.fixtures / "source.html"
        html_source.write_text(
            "<h1>网页标题</h1><p>用于验证 HTML 到 Markdown。</p>",
            encoding="utf-8",
        )
        job = self._convert(html_source, "md")
        self.assertEqual(job["status"], "done", job["error"])
        text = (self.outputs / job["output_name"]).read_text(encoding="utf-8")
        self.assertIn("# 网页标题", text)

    def test_duplicate_conversion_does_not_overwrite(self) -> None:
        first = self._convert(self.image, "pdf")
        second = self._convert(self.image, "pdf")
        self.assertEqual(first["status"], "done", first["error"])
        self.assertEqual(second["status"], "done", second["error"])
        self.assertNotEqual(first["output_name"], second["output_name"])
        self.assertTrue((self.outputs / first["output_name"]).exists())
        self.assertTrue((self.outputs / second["output_name"]).exists())

    def test_markdown_to_pdf(self) -> None:
        job = self._convert(self.markdown, "pdf")
        self.assertEqual(job["status"], "done", job["error"])
        output = self.outputs / job["output_name"]
        self.assertGreater(output.stat().st_size, 2000)
        # 内置排版应该只嵌入用到字形的子集，而不是整份中文字体
        self.assertLess(output.stat().st_size, 3 * 1024 * 1024)

    def test_html_to_pdf_keeps_chinese_text(self) -> None:
        html_source = self.fixtures / "page.html"
        html_source.write_text(
            "<html><body><h1>中文标题</h1><p>正文测试 English 123。</p></body></html>",
            encoding="utf-8",
        )
        job = self._convert(html_source, "pdf")
        self.assertEqual(job["status"], "done", job["error"])
        import pymupdf

        document = pymupdf.open(self.outputs / job["output_name"])
        try:
            text = document[0].get_text()
        finally:
            document.close()
        self.assertIn("中文标题", text)
        self.assertIn("English", text)

    def test_txt_to_docx(self) -> None:
        plain = self.fixtures / "notes.txt"
        plain.write_text("第一段\n\n第二段", encoding="utf-8")
        job = self._convert(plain, "docx")
        self.assertEqual(job["status"], "done", job["error"])
        self.assertGreater((self.outputs / job["output_name"]).stat().st_size, 1000)

    def test_pdf_to_xlsx_falls_back_to_text(self) -> None:
        job = self._convert(self.pdf, "xlsx")
        self.assertEqual(job["status"], "done", job["error"])
        from openpyxl import load_workbook

        workbook = load_workbook(self.outputs / job["output_name"])
        try:
            values = [
                str(cell.value)
                for sheet in workbook.worksheets
                for row in sheet.iter_rows()
                for cell in row
                if cell.value
            ]
        finally:
            workbook.close()
        self.assertTrue(any("FormatKit" in value for value in values))

    def test_sparse_text_pdf_is_not_treated_as_scanned(self) -> None:
        """每页只有几个字的真 PDF（设计图/乐谱/图表）不能被判成扫描件。"""
        import pymupdf

        sparse = self.fixtures / "sparse.pdf"
        document = pymupdf.open()
        for index in range(30):
            page = document.new_page()
            page.insert_text((72, 100), f"P{index + 1}", fontsize=10)
        document.save(sparse)
        document.close()

        upload = self._upload(sparse)
        result = self.service.preflight(upload.id, "docx")
        self.assertFalse(result["details"].get("scanned"), result["details"])
        self.assertTrue(result["can_convert"], result["warnings"])

    def test_pdf_to_xlsx_does_not_create_formulas(self) -> None:
        """PDF 原文以 = + - @ 开头时，必须按文本写入，不能被 Excel 当公式执行。"""
        import pymupdf
        from openpyxl import load_workbook

        source = self.fixtures / "formula.pdf"
        document = pymupdf.open()
        page = document.new_page()
        page.insert_text((72, 80), "=SUM(A1:A2)", fontsize=12)
        page.insert_text((72, 110), "@cmd|' /C calc'!A0", fontsize=12)
        page.insert_text((72, 140), "\\-5", fontsize=12)
        document.save(source)
        document.close()

        job = self._convert(source, "xlsx")
        self.assertEqual(job["status"], "done", job["error"])
        workbook = load_workbook(self.outputs / job["output_name"])
        try:
            cells = [
                cell
                for row in workbook.active.iter_rows()
                for cell in row
                if cell.value
            ]
        finally:
            workbook.close()
        texts = [str(cell.value) for cell in cells]
        self.assertIn("=SUM(A1:A2)", texts)
        self.assertIn("@cmd|' /C calc'!A0", texts)
        self.assertTrue(all(cell.data_type != "f" for cell in cells))

    def test_output_reservation_is_unique(self) -> None:
        """并发选名必须是原子占位：两次占位得到两个不同的真实文件。"""
        from core import unique_path

        first = unique_path(self.outputs, "same-name", ".pdf")
        second = unique_path(self.outputs, "same-name", ".pdf")
        try:
            self.assertNotEqual(first, second)
            self.assertTrue(first.exists())
            self.assertTrue(second.exists())
        finally:
            first.unlink(missing_ok=True)
            second.unlink(missing_ok=True)

    def test_preflight_can_return_pending_without_blocking(self) -> None:
        """预检未算完时立刻返回 pending，HTTP 线程不被 500 页 PDF 卡住。"""
        import threading

        import core as core_module

        gate = threading.Event()
        original = core_module.inspect_pdf

        def slow_inspect(_path):
            gate.wait(10)
            return {
                "pages": 1,
                "characters": 100,
                "textual": True,
                "scanned": False,
                "encrypted": False,
            }

        core_module.inspect_pdf = slow_inspect  # type: ignore[assignment]
        try:
            upload = self._upload(self.pdf)
            started = time.time()
            first = self.service.preflight(upload.id, "docx", blocking=False)
            self.assertLess(time.time() - started, 1.0, "非阻塞预检不应等 PDF 分析")
            self.assertTrue(first.get("pending"), first)
            gate.set()
            result = first
            deadline = time.time() + 5
            while time.time() < deadline:
                result = self.service.preflight(upload.id, "docx", blocking=False)
                if not result.get("pending"):
                    break
                time.sleep(0.05)
            self.assertFalse(result.get("pending"), result)
            self.assertTrue(result["can_convert"], result)
        finally:
            gate.set()
            core_module.inspect_pdf = original  # type: ignore[assignment]

    def test_delete_job_drops_record_and_upload_copy(self) -> None:
        """移除记录后，上传副本和内存索引一起清掉；产物文件保留。"""
        upload = self._upload(self.markdown)
        job_id = self.service.submit([upload.id], "html")[0]
        deadline = time.time() + 60
        job = None
        while time.time() < deadline:
            job = self.service.get_job(job_id)
            if job and job["status"] in {"done", "failed", "skipped"}:
                break
            time.sleep(0.1)
        self.assertEqual(job["status"], "done", job["error"])
        source = self.service.uploads[upload.id].path
        self.assertTrue(source.exists())

        self.assertTrue(self.service.delete_job(job_id))
        self.assertNotIn(job_id, self.service.jobs)
        self.assertFalse(source.exists())
        self.assertTrue((self.outputs / job["output_name"]).is_file())

    def test_local_image_reference_warns(self) -> None:
        page = self.fixtures / "local-image.html"
        page.write_text(
            '<html><body><p>正文内容足够长，避免预检误判。</p>'
            '<img src="./pic.png"></body></html>',
            encoding="utf-8",
        )
        job = self._convert(page, "docx")
        self.assertEqual(job["status"], "done", job["error"])
        self.assertTrue(any("本地图片" in item for item in job["report"]["warnings"]))

    def test_image_applies_exif_orientation(self) -> None:
        from PIL import Image

        import pymupdf

        photo = self.fixtures / "rotated.jpg"
        image = Image.new("RGB", (160, 60), "red")
        exif = image.getexif()
        exif[0x0112] = 6  # 需要顺时针旋转 90°
        image.save(photo, exif=exif)

        job = self._convert(photo, "pdf")
        self.assertEqual(job["status"], "done", job["error"])
        document = pymupdf.open(self.outputs / job["output_name"])
        try:
            rect = document[0].rect
        finally:
            document.close()
        self.assertGreater(rect.height, rect.width, f"方向未应用：{rect}")

    def test_multiframe_tiff_keeps_all_frames(self) -> None:
        from PIL import Image

        import pymupdf

        tiff = self.fixtures / "frames.tiff"
        first = Image.new("RGB", (80, 80), "blue")
        second = Image.new("RGB", (80, 80), "green")
        first.save(tiff, save_all=True, append_images=[second])

        job = self._convert(tiff, "pdf")
        self.assertEqual(job["status"], "done", job["error"])
        document = pymupdf.open(self.outputs / job["output_name"])
        try:
            pages = document.page_count
        finally:
            document.close()
        self.assertEqual(pages, 2)
        self.assertTrue(any("多帧" in item for item in job["report"]["warnings"]))

    def test_wps_process_names_are_watched(self) -> None:
        from lightconvert import _process_image_names

        self.assertIn("wps.exe", _process_image_names("Word.Application"))
        self.assertIn("et.exe", _process_image_names("Excel.Application"))
        self.assertIn("wpp.exe", _process_image_names("PowerPoint.Application"))

    def test_console_decode_handles_gbk(self) -> None:
        from lightconvert import _decode_console

        raw = '"WINWORD.EXE","1234","Console","1","50,000 K"\r\n'.encode("gbk")
        self.assertIn("WINWORD.EXE", _decode_console(raw))

    def test_markdown_media_links_become_relative(self) -> None:
        from core import _relativize_media

        media = self.outputs / "doc_media"
        media.mkdir()
        picture = media / "a.png"
        picture.write_bytes(b"png")
        markdown = self.outputs / "doc.md"
        markdown.write_text(
            f'![图]({picture})\n<img src="{picture}">\n', encoding="utf-8"
        )
        missing = _relativize_media(markdown, media)
        text = markdown.read_text(encoding="utf-8")
        self.assertIn("doc_media/a.png", text)
        self.assertNotIn(str(self.outputs), text)
        self.assertEqual(missing, [])

    def test_prune_keeps_recent_records_only(self) -> None:
        from core import Job

        self.service.jobs.clear()
        for index in range(6):
            job = Job(
                id=f"old-{index}",
                upload_id=f"u-{index}",
                name="x.txt",
                source=self.markdown,
                target="pdf",
                output_dir=self.outputs,
                status="done",
            )
            job.created_at = 1_000 + index
            self.service.jobs[job.id] = job
        self.service._prune(keep=2)
        self.assertEqual(len(self.service.jobs), 2)
        self.assertEqual(sorted(self.service.jobs), ["old-4", "old-5"])

    def test_delete_active_job_is_rejected(self) -> None:
        from core import Job

        job = Job(
            id="running-1",
            upload_id="u",
            name="x.pdf",
            source=self.pdf,
            target="docx",
            output_dir=self.outputs,
            status="running",
        )
        self.service.jobs[job.id] = job
        with self.assertRaises(ValueError):
            self.service.delete_job(job.id)
        self.assertIn(job.id, self.service.jobs)

    def test_submit_returns_without_waiting_for_preflight(self) -> None:
        import threading

        import core as core_module

        gate = threading.Event()
        original = core_module.inspect_pdf

        def slow_inspect(_path):
            gate.wait(10)
            return {
                "pages": 1,
                "characters": 100,
                "textual": True,
                "scanned": False,
                "encrypted": False,
            }

        core_module.inspect_pdf = slow_inspect  # type: ignore[assignment]
        try:
            upload = self._upload(self.pdf)
            started = time.time()
            job_id = self.service.submit([upload.id], "txt")[0]
            self.assertLess(time.time() - started, 0.5, "提交不应等待预检")
            gate.set()
            deadline = time.time() + 30
            while time.time() < deadline:
                job = self.service.get_job(job_id)
                if job and job["status"] in {"done", "failed", "skipped"}:
                    break
                time.sleep(0.05)
            self.assertIn(job["status"], {"done", "skipped"}, job)
        finally:
            gate.set()
            core_module.inspect_pdf = original  # type: ignore[assignment]

    def test_safe_filename_escapes_windows_device_names(self) -> None:
        from core import safe_filename

        self.assertEqual(safe_filename("CON.txt"), "_CON.txt")
        self.assertEqual(safe_filename("NUL"), "_NUL")
        self.assertEqual(safe_filename("com1.pdf"), "_com1.pdf")

    def test_pdf2docx_progress_raises_on_cancel(self) -> None:
        import logging

        from core import Pdf2DocxProgress
        from errors import JobCancelled

        handler = Pdf2DocxProgress()
        thread_id = threading.get_ident()

        def callback(_ratio: float) -> None:
            raise JobCancelled("用户取消")

        handler.bind(thread_id, callback)
        try:
            record = logging.LogRecord(
                "pdf2docx", logging.INFO, __file__, 1, "(1/10) Page 1", None, None
            )
            record.thread = thread_id
            with self.assertRaises(JobCancelled):
                handler.emit(record)
        finally:
            handler.unbind(thread_id)

    def test_story_cancel_is_not_swallowed(self) -> None:
        from errors import JobCancelled
        from lightconvert import html_to_pdf

        html = self.fixtures / "cancel.html"
        html.write_text("<html><body><p>" + "取消测试。" * 200 + "</p></body></html>", encoding="utf-8")
        destination = self.outputs / "cancel.pdf"

        def progress(_pages: int) -> None:
            raise JobCancelled("用户取消")

        with self.assertRaises(JobCancelled):
            html_to_pdf(html, destination, progress=progress)

    def test_prune_releases_uploads_of_dropped_jobs(self) -> None:
        from core import Job

        upload = self._upload(self.markdown)
        path = self.service.uploads[upload.id].path
        job = Job(
            id="prune-1",
            upload_id=upload.id,
            name="x.md",
            source=path,
            target="html",
            output_dir=self.outputs,
            status="done",
        )
        self.service.jobs[job.id] = job
        self.service._prune(keep=0)
        self.assertNotIn(job.id, self.service.jobs)
        self.assertFalse(path.exists())

    def test_cancel_queued_job(self) -> None:
        """排队中的任务取消后立即结束，不再进入转换。"""
        from core import Job

        job = Job(
            id="cancel-me",
            upload_id="u",
            name="x.pdf",
            source=self.pdf,
            target="txt",
            output_dir=self.outputs,
            status="queued",
        )
        self.service.jobs[job.id] = job
        result = self.service.cancel_job(job.id)
        self.assertEqual(result["status"], "cancelled")
        self.assertEqual(job.status, "cancelled")

    def test_failed_conversion_releases_reserved_name(self) -> None:
        """转换失败不能留下 0 字节文件占着干净名字。"""
        broken = self.fixtures / "broken.docx"
        broken.write_bytes(b"not a real docx")
        upload = self._upload(broken)
        job_id = self.service.submit([upload.id], "html")[0]
        deadline = time.time() + 60
        while time.time() < deadline:
            job = self.service.get_job(job_id)
            if job and job["status"] in {"done", "failed", "skipped"}:
                break
            time.sleep(0.1)
        self.assertEqual(job["status"], "failed", job)
        # Pandoc 子进程退出后 Windows 可能延迟释放句柄，轮询而不是立刻断言
        deadline = time.time() + 2
        leftovers = []
        while time.time() < deadline:
            leftovers = [
                p for p in self.outputs.iterdir()
                if p.name.startswith("broken") and p.stat().st_size == 0
            ]
            if not leftovers:
                break
            time.sleep(0.1)
        self.assertEqual(leftovers, [])


if __name__ == "__main__":
    unittest.main()

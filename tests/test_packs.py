from __future__ import annotations

import tempfile
import unittest
import zipfile
from pathlib import Path

import packs


class PackInstallTest(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory(prefix="formatkit-packs-")
        self.root = Path(self.temp.name)
        self.original_engines_root = packs.engines_root
        packs.engines_root = lambda: self.root / "engines"  # type: ignore[assignment]

    def tearDown(self) -> None:
        packs.engines_root = self.original_engines_root  # type: ignore[assignment]
        self.temp.cleanup()

    def _make_zip(self, entries: dict[str, bytes]) -> Path:
        archive = self.root / "pack.zip"
        with zipfile.ZipFile(archive, "w") as handle:
            for name, payload in entries.items():
                handle.writestr(name, payload)
        return archive

    def test_installs_pandoc_pack(self) -> None:
        archive = self._make_zip({"Pandoc/pandoc.exe": b"MZ fake"})
        result = packs.install_archive(archive)
        self.assertEqual([item["id"] for item in result["installed"]], ["pandoc"])
        self.assertTrue((self.root / "engines" / "Pandoc" / "pandoc.exe").is_file())

    def test_installs_libreoffice_pack_with_extra_folder(self) -> None:
        archive = self._make_zip(
            {"engines-1.0/LibreOffice/program/soffice.exe": b"MZ fake"}
        )
        result = packs.install_archive(archive)
        self.assertEqual([item["id"] for item in result["installed"]], ["libreoffice"])
        self.assertTrue(
            (self.root / "engines" / "LibreOffice" / "program" / "soffice.exe").is_file()
        )

    def test_rejects_path_traversal(self) -> None:
        archive = self._make_zip({"../evil.exe": b"MZ fake"})
        with self.assertRaises(packs.PackError):
            packs.install_archive(archive)

    def test_rejects_unknown_archive(self) -> None:
        archive = self._make_zip({"readme.txt": b"nothing here"})
        with self.assertRaises(packs.PackError):
            packs.install_archive(archive)

    def test_download_url_requires_repo_config(self) -> None:
        spec = packs.spec_by_id("pandoc")
        self.assertIsNotNone(spec)
        self.assertEqual(packs.pack_download_url(spec), "")

    def test_embedded_checksum_is_used_without_network(self) -> None:
        import hashlib

        archive = self._make_zip({"Pandoc/pandoc.exe": b"MZ fake"})
        digest = hashlib.sha256(archive.read_bytes()).hexdigest()
        config = self.root / "FormatKit.config.json"
        config.write_text(
            '{"repo": "isolateovo/formatkit", "engines_sha256": {"pack.zip": "'
            + digest + '"}}',
            encoding="utf-8",
        )
        original_config = packs.config_file
        original_fetch = packs._fetch_checksums
        packs.config_file = lambda: config  # type: ignore[assignment]

        def boom(timeout: float = 20.0) -> dict:
            raise AssertionError("有包内校验值就不该联网取清单")

        packs._fetch_checksums = boom  # type: ignore[assignment]
        try:
            ok, note = packs.verify_archive(archive, "pack.zip", require_manifest=True)
        finally:
            packs.config_file = original_config  # type: ignore[assignment]
            packs._fetch_checksums = original_fetch  # type: ignore[assignment]
        self.assertTrue(ok, note)
        self.assertIn("通过", note)

    def test_checksum_skips_when_manifest_missing(self) -> None:
        archive = self._make_zip({"Pandoc/pandoc.exe": b"MZ fake"})
        ok, note = packs.verify_archive(archive, "engines-pandoc-win64.zip")
        self.assertTrue(ok)
        self.assertIn("跳过", note)

    def test_checksum_detects_mismatch(self) -> None:
        archive = self._make_zip({"Pandoc/pandoc.exe": b"MZ fake"})
        fake = {"engines-pandoc-win64.zip": "0" * 64}
        original = packs._fetch_checksums
        packs._fetch_checksums = lambda timeout=20.0: fake  # type: ignore[assignment]
        try:
            ok, note = packs.verify_archive(archive, "engines-pandoc-win64.zip")
        finally:
            packs._fetch_checksums = original  # type: ignore[assignment]
        self.assertFalse(ok)
        self.assertIn("SHA256", note)

    def test_config_with_bom_is_read(self) -> None:
        """PowerShell 5.1 写出的 config.json 带 BOM，不能因此把 repo 读空。"""
        config = self.root / "FormatKit.config.json"
        config.write_text('\ufeff{"repo": "isolateovo/formatkit"}', encoding="utf-8")
        original = packs.config_file
        packs.config_file = lambda: config  # type: ignore[assignment]
        try:
            self.assertEqual(
                packs.download_base(),
                "https://github.com/isolateovo/formatkit/releases/latest/download",
            )
        finally:
            packs.config_file = original  # type: ignore[assignment]

    def test_install_rolls_back_when_move_fails(self) -> None:
        from unittest import mock

        destination = self.root / "engines" / "Pandoc"
        destination.mkdir(parents=True)
        (destination / "pandoc.exe").write_bytes(b"old")
        archive = self._make_zip({"Pandoc/pandoc.exe": b"new"})

        with mock.patch("packs.shutil.move", side_effect=OSError("disk full")):
            with self.assertRaises(Exception):
                packs.install_archive(archive)

        self.assertEqual((destination / "pandoc.exe").read_bytes(), b"old")

    def test_background_import_finishes_and_cleans_up(self) -> None:
        import time

        archive = self._make_zip({"Pandoc/pandoc.exe": b"MZ fake"})
        manager = packs.PackManager()
        manager.start_import(archive, "engines-pandoc-win64.zip")
        state = None
        deadline = time.time() + 15
        while time.time() < deadline:
            state = manager.state("__import__")
            if state and state.status in {"done", "failed"}:
                break
            time.sleep(0.05)
        self.assertIsNotNone(state)
        self.assertEqual(state.status, "done", state.error)
        self.assertTrue((self.root / "engines" / "Pandoc" / "pandoc.exe").is_file())
        self.assertFalse(archive.exists(), "导入完成后临时包应被删除")


if __name__ == "__main__":
    unittest.main()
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


if __name__ == "__main__":
    unittest.main()
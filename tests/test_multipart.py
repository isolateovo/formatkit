from __future__ import annotations

import io
import unittest

from multipart import MultipartError, iter_parts


def build_body(parts, boundary="----fkboundary"):
    chunks = []
    for headers, payload in parts:
        chunks.append(f"--{boundary}\r\n".encode())
        for key, value in headers.items():
            chunks.append(f"{key}: {value}\r\n".encode())
        chunks.append(b"\r\n")
        chunks.append(payload)
        chunks.append(b"\r\n")
    chunks.append(f"--{boundary}--\r\n".encode())
    return b"".join(chunks), f"multipart/form-data; boundary={boundary}"


class MultipartTests(unittest.TestCase):
    def test_file_part_is_streamed_to_temp(self) -> None:
        body, content_type = build_body([
            (
                {"Content-Disposition": 'form-data; name="files"; filename="测试 文档.md"'},
                "第一行\n第二行\n".encode("utf-8"),
            )
        ])
        parts = list(iter_parts(io.BytesIO(body), content_type, len(body)))
        self.assertEqual(len(parts), 1)
        part = parts[0]
        try:
            self.assertEqual(part.name, "files")
            self.assertIn("测试 文档", part.filename)
            self.assertEqual(part.path.read_bytes(), "第一行\n第二行\n".encode("utf-8"))
        finally:
            part.path.unlink(missing_ok=True)

    def test_field_part_stays_in_memory(self) -> None:
        body, content_type = build_body([
            ({"Content-Disposition": 'form-data; name="target"'}, b"pdf")
        ])
        parts = list(iter_parts(io.BytesIO(body), content_type, len(body)))
        self.assertEqual(parts[0].data, b"pdf")
        self.assertIsNone(parts[0].path)

    def test_two_files_in_one_body(self) -> None:
        body, content_type = build_body([
            ({"Content-Disposition": 'form-data; name="files"; filename="a.txt"'}, b"AAA"),
            ({"Content-Disposition": 'form-data; name="files"; filename="b.txt"'}, b"BBB"),
        ])
        parts = list(iter_parts(io.BytesIO(body), content_type, len(body)))
        try:
            self.assertEqual([p.path.read_bytes() for p in parts], [b"AAA", b"BBB"])
        finally:
            for part in parts:
                part.path.unlink(missing_ok=True)

    def test_mid_parse_error_cleans_temp_file(self) -> None:
        """请求中途断开时，已经写了一半的临时文件必须删掉。"""
        import pathlib
        import tempfile

        body = (
            b'--b\r\nContent-Disposition: form-data; name="files"; '
            b'filename="a.txt"\r\n\r\nhello'
        )
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(MultipartError):
                list(
                    iter_parts(
                        io.BytesIO(body),
                        "multipart/form-data; boundary=b",
                        len(body),
                        pathlib.Path(tmp),
                    )
                )
            self.assertEqual(list(pathlib.Path(tmp).glob("fk-part-*")), [])

    def test_boundary_bytes_inside_content_are_kept(self) -> None:
        """内容里出现 --boundary 但没有前置 CRLF 时，不能被当成结束标记截断。"""
        body, content_type = build_body([
            (
                {"Content-Disposition": 'form-data; name="files"; filename="a.bin"'},
                b"abc--fkboundaryXYZdef",
            )
        ])
        parts = list(iter_parts(io.BytesIO(body), content_type, len(body)))
        try:
            self.assertEqual(parts[0].path.read_bytes(), b"abc--fkboundaryXYZdef")
        finally:
            parts[0].path.unlink(missing_ok=True)

    def test_missing_boundary_is_rejected(self) -> None:
        with self.assertRaises(MultipartError):
            list(iter_parts(io.BytesIO(b"x"), "multipart/form-data", 1))


if __name__ == "__main__":
    unittest.main()
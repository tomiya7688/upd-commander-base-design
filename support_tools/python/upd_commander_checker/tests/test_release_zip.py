import io
import stat
import struct
import unittest
import zipfile
import zlib
from unittest.mock import patch

from scripts import verify_release_zip as verifier


def archive_with(entries):
    """Build an in-memory ZIP from names or explicit ZipInfo objects."""
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w") as archive:
        for entry in entries:
            archive.writestr(entry, b"content")
    data.seek(0)
    return data


class ReleaseZipTests(unittest.TestCase):
    def test_accepts_exact_inventory(self):
        """Check nested files without extracting them."""
        verifier.verify(
            archive_with(["bin/app.exe", "LICENSE"]), ["LICENSE", "bin/app.exe"]
        )

    def test_rejects_unsafe_names(self):
        """Reject traversal, Windows aliases and nonportable separators."""
        for name in ("../app", "/app", "a\\b", "a:b", "NUL.txt", "a./b", "a ", "a//b"):
            with self.subTest(name=name), self.assertRaises(ValueError):
                verifier.verify(archive_with([name]), [name])

    def test_rejects_inventory_mismatch_and_duplicates(self):
        """Reject missing, unexpected, case-colliding and conflicting paths."""
        for entries, expected in (
            (["a", "extra"], ["a"]),
            (["a"], ["a", "missing"]),
            (["a", "A"], ["a"]),
            (["a"], ["a", "A"]),
            (["a", "a/b"], ["a", "a/b"]),
            (["A", "a/b"], ["A", "a/b"]),
            ([], []),
        ):
            with (
                self.subTest(entries=entries, expected=expected),
                self.assertRaises(ValueError),
            ):
                verifier.verify(archive_with(entries), expected)

    def test_rejects_symlink_and_size_limit(self):
        """Reject links and archives exceeding the declared size limit."""
        link = zipfile.ZipInfo("link")
        link.create_system = 3
        link.external_attr = (stat.S_IFLNK | 0o777) << 16
        with self.assertRaisesRegex(ValueError, "non-regular"):
            verifier.verify(archive_with([link]), ["link"])
        with (
            patch.object(verifier, "MAX_BYTES", 2),
            self.assertRaisesRegex(ValueError, "size limit"),
        ):
            verifier.verify(archive_with(["a"]), ["a"])

    def test_rejects_corrupt_payload(self):
        """Read every entry so CRC failures cannot pass inventory checks."""
        data = archive_with(["a"]).getvalue().replace(b"content", b"corrupt", 1)
        with self.assertRaises((zipfile.BadZipFile, ValueError)):
            verifier.verify(io.BytesIO(data), ["a"])

    def test_rejects_unsupported_compression(self):
        """Keep accepted compression methods explicit."""
        entry = zipfile.ZipInfo("a")
        entry.compress_type = zipfile.ZIP_BZIP2
        with self.assertRaisesRegex(ValueError, "compression"):
            verifier.verify(archive_with([entry]), ["a"])

    def test_rejects_alternate_names_in_extra_fields(self):
        """Reject Unicode path metadata even when the primary name matches."""
        entry = zipfile.ZipInfo("app.exe")
        alternate = b"\x01" + struct.pack("<I", zlib.crc32(b"app.exe")) + b"other.exe"
        entry.extra = struct.pack("<HH", 0x7075, len(alternate)) + alternate
        with self.assertRaises(ValueError):
            verifier.verify(archive_with([entry]), ["app.exe"])

    def test_rejects_declared_size_truncation(self):
        """Check all decompressed bytes even when the declared CRC matches a prefix."""
        data = io.BytesIO()
        with zipfile.ZipFile(data, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("app", b"x" * 10000)
        raw = bytearray(data.getvalue())
        central = raw.index(b"PK\x01\x02")
        for crc_offset, size_offset in ((14, 22), (central + 16, central + 24)):
            struct.pack_into("<I", raw, crc_offset, zlib.crc32(b"x"))
            struct.pack_into("<I", raw, size_offset, 1)
        with self.assertRaisesRegex(ValueError, "exceeds declared size"):
            verifier.verify(io.BytesIO(raw), ["app"])

    def test_accepts_deflated_payload(self):
        """Read a deflated payload larger than the decompression chunk size."""
        data = io.BytesIO()
        with zipfile.ZipFile(data, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("app", b"x" * (3 * 1024 * 1024))
        verifier.verify(data, ["app"])


if __name__ == "__main__":
    unittest.main()

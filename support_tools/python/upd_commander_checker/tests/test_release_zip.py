import io
import stat
import unittest
import zipfile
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
        with self.assertRaises(zipfile.BadZipFile):
            verifier.verify(io.BytesIO(data), ["a"])

    def test_rejects_unsupported_compression(self):
        """Keep accepted compression methods explicit."""
        entry = zipfile.ZipInfo("a")
        entry.compress_type = zipfile.ZIP_BZIP2
        with self.assertRaisesRegex(ValueError, "compression"):
            verifier.verify(archive_with([entry]), ["a"])


if __name__ == "__main__":
    unittest.main()

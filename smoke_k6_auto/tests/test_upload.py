import tempfile
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from importlib import import_module
upload = import_module("upload-fixture")


class UploadFixtureTests(unittest.TestCase):
    def test_synthetic_fixture_has_correct_signature(self):
        with tempfile.TemporaryDirectory() as directory:
            with patch.object(upload.tempfile, "mkdtemp", return_value=directory):
                for kind, header in (("png", b"\x89PNG\r\n\x1a\n"), ("pdf", b"%PDF-1.4"), ("csv", b"id,name\n")):
                    result = upload.create(kind)
                    data = Path(result["path"]).read_bytes()
                    self.assertTrue(data.startswith(header))
                    self.assertEqual(len(data), result["bytes"])

    def test_android_indexes_the_staged_picture_without_assuming_scan_response(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "qa sample.png"
            path.write_bytes(upload.png())
            remote = ""
            def command(*args, stdin=None):
                nonlocal remote
                if stdin:
                    self.assertEqual(stdin.read(), path.read_bytes())
                    remote = args[-1].split("'", 2)[1]
                elif "wc -c" in args[-1]:
                    return str(path.stat().st_size)
                elif "--method" in args:
                    return "Result: Bundle[{unknown=Supplier}]"
                elif "query" in args:
                    return "Row: 3 _data=" + remote.replace("/sdcard/", "/storage/emulated/0/", 1)
                return ""
            with patch.object(upload, "run", side_effect=command):
                result = upload.stage("android", "emulator-5556", "media", path)
            self.assertEqual(result["device_path"], remote)
            self.assertTrue(result["location"].startswith("Pictures/auto-smoke-"))

    def test_ios_media_cannot_silently_use_a_document_or_unbooted_device(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "test.pdf"
            path.write_bytes(upload.pdf("smoke"))
            with self.assertRaisesRegex(ValueError, "image or video"):
                upload.stage("ios", "test", "media", path)
            with self.assertRaisesRegex(ValueError, "serve-files"):
                upload.stage("ios", "test", "files", path)
            picture = Path(directory) / "test.png"
            picture.write_bytes(upload.png())
            with patch.object(upload, "run", return_value='{"devices":{}}') as run:
                with self.assertRaisesRegex(ValueError, "booted"):
                    upload.stage("ios", "test", "media", picture)
                self.assertEqual(run.call_count, 1)

    def test_camera_scene_requires_emulator_and_rejects_console_ko(self):
        with tempfile.TemporaryDirectory() as directory:
            picture = Path(directory) / "test.png"
            picture.write_bytes(upload.png())
            with patch.object(upload, "run", return_value="KO: unsupported command\nOK\n") as run:
                with self.assertRaisesRegex(ValueError, "emulator serial"):
                    upload.camera_scene("physical-serial", "wall", picture)
                run.assert_not_called()
                with self.assertRaisesRegex(ValueError, "did not accept"):
                    upload.camera_scene("emulator-5582", "wall", picture)
                run.assert_called_once_with(
                    "adb", "-s", "emulator-5582", "emu", "virtualscene-image", "wall", str(picture))
            with patch.object(upload, "run", return_value="OK\r\n"):
                self.assertEqual(upload.camera_scene("emulator-5582", "wall", picture)["state"], "scene_image_loaded")


if __name__ == "__main__":
    unittest.main()

import io
import json
import tempfile
import unittest
import zipfile
from pathlib import Path

from build import build, compile_icons, validate_path, vector

ROOT = Path(__file__).parent


class CollectionTest(unittest.TestCase):
    def setUp(self):
        self.catalog = json.loads((ROOT / "catalog.json").read_text(encoding="utf-8"))

    def test_reproducible_archive(self):
        version, data = build(ROOT)
        self.assertEqual((version, data), build(ROOT))
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            self.assertEqual(["catalog.json"], archive.namelist())
            catalog = json.loads(archive.read("catalog.json"))
            self.assertEqual(version, catalog["version"])
            self.assertEqual(len(self.catalog["icons"]), len(catalog["icons"]))
            icons = {icon["name"]: icon for icon in catalog["icons"]}
            self.assertIn("org.smarttube.stable", icons["youtube"]["packages"])
            self.assertTrue(icons["youtube"]["neutral"]["paths"][0]["evenOdd"])
            self.assertEqual("b8ffffff", icons["google_play"]["neutral"]["paths"][1]["argb"])

    def test_vanya_tv_keeps_the_letter_when_the_launcher_tints_the_shield(self):
        rows = compile_icons(self.catalog["icons"], ROOT / "icons")
        matches = [icon for icon in rows if "com.vanyavpn.android.client" in icon["packages"]]
        self.assertEqual(["vanyavpn"], [icon["name"] for icon in matches])
        shield, letter = matches[0]["vector"]["paths"]
        neutral, = matches[0]["neutral"]["paths"]
        self.assertNotEqual(shield["argb"], letter["argb"])
        self.assertTrue(neutral["evenOdd"])
        self.assertEqual(shield["d"] + " " + letter["d"], neutral["d"])

    def test_video_apps_resolve_by_package(self):
        rows = compile_icons(self.catalog["icons"], ROOT / "icons")
        packages = {package: row["name"] for row in rows for package in row["packages"]}
        for package, name in (
            ("ru.ivi.client", "ivi"),
            ("ru.kinopoisk.tv", "kinopoisk"),
            ("ru.kinopoisk", "kinopoisk"),
            ("tv.okko.androidtv", "okko"),
            ("ru.more.play", "okko"),
            ("com.tcl.ui_mediaCenter", "tcl_media_player"),
            ("com.tcl.mediaCenter", "tcl_media_player"),
            ("com.tcl.mediacenter", "tcl_media_player"),
        ):
            with self.subTest(package=package):
                self.assertEqual(name, packages.get(package))

    def test_rejects_bad_metadata(self):
        rows = self.catalog["icons"]
        for updates in ({"packages": ["a.b", "a.b"]}, {"scale": 0}, {"scale": True},
                        {"neutral": "../sample"}, {"packages": ["*"]}, {"name": "../x"},
                        {"tint": "red"}, {"badge": [0, 100]}, {"badge": [10]}, {"external": "url"}):
            with self.subTest(updates=updates), self.assertRaises(ValueError):
                compile_icons([dict(rows[0], **updates), *rows[1:]], ROOT / "icons")

    def test_rejects_external_content(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp, "invalid.svg")
            for body in ('<image href="https://example.org"/>', '<script/>',
                         '<path fill="#ffffff" d="M1 1" onclick="x"/>'):
                path.write_text(f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24">{body}</svg>')
                with self.assertRaises(ValueError):
                    vector(path)

    def test_rejects_invalid_paths(self):
        for data in ("", "L1 2", "M1", "M1 2B1 1", "M0 0Z1", "M0 0A0 4 0 1 1 2 3", "M0 0L99999 0"):
            with self.subTest(data=data), self.assertRaises(ValueError):
                validate_path(data)

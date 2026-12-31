import os
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from packager import compile_profiles
from unittest import mock
import actions
from profile_store import ProfileStore
from routing import route
from security import ValidationError, load_settings

BOT = "123456789:" + "A" * 35


class BackendTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.store = ProfileStore(self.root)
        self.gif = self.root / "dummy.gif"
        self.gif.write_bytes(b"GIF89a" + bytes(20))
        self.png = self.root / "dummy.png"
        self.png.write_bytes(b"\x89PNG\r\n\x1a\n" + bytes(20))

    def test_merge_dedup(self):
        self.store.add_gif(None, "kiss", self.gif)
        self.store.set_automations(None, {
            "reminders": [{"gif": "Kiss", "message": "Hi   Love!"}],
            "phrases": {"  LOVE   uuuu ": "kiss"},
        })
        self.store.create_profile("alice", include_global=False, automations={
            "reminders": [{"gif": "kiss", "message": "hi love!"}],
            "phrases": {"love uuuu": "kiss"},
        })
        self.store.apply_global("merge")
        self.store.apply_global("merge")
        own = self.store.automations("alice")
        self.assertEqual(len(own["reminders"]), 1)
        self.assertEqual(len(own["phrases"]), 1)
        self.assertEqual(len(self.store.gifs("alice")["kiss"]), 1)

    def test_ignore_global_flag(self):
        self.store.set_automations(None, {"phrases": {"yo": "kiss"}})
        self.store.create_profile("bob", include_global=False, ignore_global=True)
        self.store.apply_global("override")
        self.assertEqual(self.store.automations("bob")["phrases"], {})

    def test_invalid_names_rejected(self):
        for bad in ("../x", "a b", "all", "CON", "x" * 33, "", "alice\n", "a&calc", "%TEMP%"):
            with self.subTest(bad=bad), self.assertRaises(ValidationError):
                self.store.create_profile(bad)
        with self.assertRaises(ValidationError):
            self.store.add_gif(None, "../evil", self.gif)
        self.assertFalse((self.root / "builder_data" / "profiles").exists())

    def test_multi_target_zips(self):
        self.store.add_gif(None, "kiss", self.gif)
        self.store.set_sprite(None, "sitting.png", self.png)
        for name in ("alice", "bob"):
            self.store.create_profile(name)
        exe = self.root / "petnotif.exe"
        exe.write_bytes(b"MZ")
        options = dict(store=self.store, bot_api=BOT, user_id=42, exe_path=exe,
                       output_dir=self.root / "bundles")
        results = compile_profiles(None, **options)
        self.assertTrue(all(r.ok for r in results), [r.error for r in results])
        for result in results:
            with zipfile.ZipFile(result.path) as archive:
                self.assertTrue({
                    "petnotif.exe", "install.bat", "settings.json", "config.json",
                    "gifs/kiss/dummy.gif", "sprites/sitting.png", "LICENSE",
                } <= set(archive.namelist()))
                raw = archive.read("settings.json")
            self.assertNotIn(BOT.encode(), raw)
            check = self.root / "check.json"
            check.write_bytes(raw)
            settings = load_settings(check)
            self.assertEqual((settings.target_username, settings.user_id),
                             (result.target_username, 42))
        bob = self.root / "bundles" / "bob" / "bob.zip"
        before = bob.stat().st_mtime_ns
        compile_profiles(["alice"], **options)
        self.assertEqual(bob.stat().st_mtime_ns, before)

    def test_routing(self):
        self.assertEqual(route("/say alice kiss hi", "alice", True), "/say kiss hi")
        self.assertIsNone(route("/say bob kiss hi", "alice", True))
        self.assertEqual(route("@ALL love uuuu", "alice", True), "love uuuu")
        self.assertIsNone(route("love uuuu", "alice", True))
        self.assertEqual(route("/say kiss hi", None, False), "/say kiss hi")

    def test_build_without_media(self):
        self.store.create_profile("carol")
        exe = self.root / "petnotif.exe"
        exe.write_bytes(b"MZ")
        result = compile_profiles(None, store=self.store, bot_api=BOT, user_id=42,
                                  exe_path=exe, output_dir=self.root / "bundles")[0]
        self.assertTrue(result.ok, result.error)
        with zipfile.ZipFile(result.path) as archive:
            self.assertFalse([n for n in archive.namelist() if n.startswith(("gifs/", "sprites/"))])

    def test_actions_with_no_gifs(self):
        with mock.patch.object(actions, "GIF_DIR", str(self.root / "none")):
            self.assertEqual(actions.names(), [])
            self.assertIsNone(actions.pick_gif("kiss"))
            self.assertEqual(actions.action_for({}, "hi"), "kiss")


if __name__ == "__main__":
    unittest.main()

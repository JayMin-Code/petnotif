"""Unit tests for Nyanko-sensei Play Mode physics, multi-screen jumping, and sprite manifest."""

import json
import os
import struct
import sys
import tempfile
import unittest
import zlib
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from pet_engine import PlayModeEngine, ScreenBounds, find_screen_index
from profile_store import ProfileStore


def make_dual_screens():
    # Primary 1920x1080 with 40px taskbar; Secondary 2560x1440 shifted upward with 48px taskbar
    s0 = ScreenBounds(0, 0, 0, 1920, 1080, 0, 0, 1920, 1040)
    s1 = ScreenBounds(1, 1920, -100, 2560, 1440, 1920, -100, 2560, 1392)
    return [s0, s1]


class TestPlayModeEngine(unittest.TestCase):
    def setUp(self) -> None:
        self.single = [ScreenBounds(0, 0, 0, 1920, 1080, 0, 0, 1920, 1040)]
        self.engine = PlayModeEngine(pet_size=200, ground_offset_in_sprite=158)
        self.engine.x = 400.0
        self.engine.y = self.single[0].ground_y
        self.engine.grounded = True

    def test_follows_and_catches_cursor_without_jumping_in_normal_reach(self):
        # Cursor far right at floor level (within normal_reach)
        cursor_x, cursor_y = 900.0, self.single[0].ground_y - 40.0
        saw_run = False
        saw_walk = False
        saw_play = False

        for _ in range(300):  # up to 4.8 seconds at 16ms
            state = self.engine.step(16, cursor_x, cursor_y, self.single, play_mode=True)
            self.assertNotEqual(state, "jump", "Should not jump when cursor is within normal reach")
            self.assertTrue(self.engine.grounded)
            if state == "run":
                saw_run = True
            elif state == "walk":
                saw_walk = True
            elif state == "play_paws":
                saw_play = True
                break

        self.assertTrue(saw_run, "Expected running when cursor starts far away")
        self.assertTrue(saw_walk, "Expected walking as pet nears cursor")
        self.assertTrue(saw_play, "Expected playing with paws upon catching cursor")
        self.assertLessEqual(abs(self.engine.x - cursor_x), self.engine.catch_enter_dx + 2.0)

    def test_jumps_only_when_cursor_higher_than_normal_reach(self):
        # Cursor directly above pet, higher than normal_reach (135) and within max_jump_reach (360)
        cursor_x = 430.0
        cursor_y = self.single[0].ground_y - 240.0
        saw_jump = False
        landed_after_jump = False
        min_y = self.engine.y

        for _ in range(120):
            state = self.engine.step(16, cursor_x, cursor_y, self.single, play_mode=True)
            min_y = min(min_y, self.engine.y)
            if state == "jump":
                saw_jump = True
            if saw_jump and self.engine.grounded:
                landed_after_jump = True
                break

        self.assertTrue(saw_jump, "Expected jump when cursor is above normal reach")
        self.assertLess(min_y, self.single[0].ground_y - 180.0, "Expected arc to rise near cursor height")
        self.assertTrue(landed_after_jump, "Expected landing back on ground after jump")

    def test_out_of_reach_vertically_sits_idle_and_blinks(self):
        # Cursor high near top of monitor (> max_jump_reach above ground)
        cursor_x = 900.0
        cursor_y = self.single[0].ground_y - 700.0
        start_x = self.engine.x

        for _ in range(60):
            state = self.engine.step(16, cursor_x, cursor_y, self.single, play_mode=True)
            self.assertEqual(state, "idle_blink")
            self.assertTrue(self.engine.grounded)

        self.assertEqual(self.engine.x, start_x, "Should not chase horizontally when cursor is out of reach")
        self.assertEqual(self.engine.facing, 1, "Should gently face cursor side")

    def test_20s_chase_then_stretch_then_3s_sit_then_resume(self):
        cursor_x, cursor_y = 700.0, self.single[0].ground_y - 20.0

        # Simulate 20 seconds (20_000 ms) in 20ms steps
        for _ in range(1000):
            self.engine.step(20, cursor_x, cursor_y, self.single, play_mode=True)

        # Next step triggers stretch (ignores cursor even if moved far away!)
        far_cursor_x = 1500.0
        state = self.engine.step(20, far_cursor_x, cursor_y, self.single, play_mode=True)
        self.assertEqual(state, "stretch")
        freeze_x = self.engine.x

        # Complete stretch (exact 1500 ms) -> transitions to sit on final step
        stretch_steps = PlayModeEngine.STRETCH_DURATION_MS // 20
        states = []
        for _ in range(stretch_steps):
            states.append(self.engine.step(20, far_cursor_x, cursor_y, self.single, play_mode=True))
            self.assertEqual(self.engine.x, freeze_x, "Must ignore cursor and stay put while stretching")

        self.assertEqual(states[-1], "sit", "Should transition from stretch to sit")

        # Sit for 3 seconds (2980 ms elapsed while staying put) ignoring cursor
        for _ in range((PlayModeEngine.SIT_REST_DURATION_MS // 20) - 1):
            st = self.engine.step(20, far_cursor_x, cursor_y, self.single, play_mode=True)
            self.assertEqual(st, "sit")
            self.assertEqual(self.engine.x, freeze_x, "Must ignore cursor while sitting for 3s")

        # After 3 seconds are over, resumes chasing cursor!
        resumed_after = False
        for _ in range(5):
            st = self.engine.step(20, far_cursor_x, cursor_y, self.single, play_mode=True)
            if st in ("walk", "run"):
                resumed_after = True
                break
        self.assertTrue(resumed_after, "Expected pet to resume chasing cursor after 3s sit")

    def test_extended_display_boundary_jump_across_screens(self):
        dual = make_dual_screens()
        self.engine.x = 1650.0
        self.engine.y = dual[0].ground_y
        self.engine.current_screen_idx = 0

        # Cursor on secondary screen at reachable floor height
        cursor_x = 2400.0
        cursor_y = dual[1].ground_y - 30.0

        saw_boundary_jump = False
        landed_on_screen1 = False

        for _ in range(400):
            state = self.engine.step(16, cursor_x, cursor_y, dual, play_mode=True)
            if state == "jump" and self.engine.crossing_dest_idx == 1:
                saw_boundary_jump = True
            if self.engine.current_screen_idx == 1 and self.engine.grounded:
                landed_on_screen1 = True
                break

        self.assertTrue(saw_boundary_jump, "Expected boundary jump from screen 0 to screen 1")
        self.assertTrue(landed_on_screen1, "Expected pet to land cleanly on screen 1 floor")
        self.assertAlmostEqual(self.engine.y, dual[1].ground_y, places=2)
        self.assertGreaterEqual(self.engine.x, dual[1].avail_x)

        # Now jump back left from screen 1 to screen 0!
        cursor_back_x = 1400.0
        cursor_back_y = dual[0].ground_y - 30.0
        saw_return_jump = False
        landed_on_screen0 = False

        for _ in range(500):
            state = self.engine.step(16, cursor_back_x, cursor_back_y, dual, play_mode=True)
            if state == "jump" and self.engine.crossing_dest_idx == 0:
                saw_return_jump = True
            if self.engine.current_screen_idx == 0 and self.engine.grounded:
                landed_on_screen0 = True
                break

        self.assertTrue(saw_return_jump, "Expected boundary jump back from screen 1 to screen 0")
        self.assertTrue(landed_on_screen0, "Expected pet to land cleanly on screen 0 floor")
        self.assertAlmostEqual(self.engine.y, dual[0].ground_y, places=2)

    def test_drag_and_drop_falls_to_ground(self):
        self.engine.start_drag()
        self.assertEqual(self.engine.state, "hang")
        self.engine.x = 500.0
        self.engine.y = 400.0
        self.engine.end_drag(self.single)
        self.assertFalse(self.engine.grounded)

        for _ in range(200):
            self.engine.step(16, 500.0, 100.0, self.single, play_mode=True)
            if self.engine.grounded:
                break
        self.assertTrue(self.engine.grounded)
        self.assertEqual(self.engine.y, self.single[0].ground_y)

    def test_drag_and_drop_stays_put_when_play_mode_disabled(self):
        self.engine.start_drag()
        self.engine.x = 500.0
        self.engine.y = 400.0
        self.engine.end_drag(self.single, play_mode=False)
        self.assertTrue(self.engine.grounded)
        state = self.engine.step(16, 900.0, 900.0, self.single, play_mode=False)
        self.assertEqual(state, "idle_blink")
        self.assertEqual(self.engine.y, 400.0)


def dummy_png(width: int, height: int) -> bytes:
    def chunk(tag, data):
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data))
    rows = (b"\x00" + bytes(width * 4)) * height
    header = struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header)
            + chunk(b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b""))


class TestSpriteAssets(unittest.TestCase):
    ROOT = Path(__file__).resolve().parent.parent

    def test_user_sprite_pack_import(self):
        with tempfile.TemporaryDirectory() as temp:
            source = Path(temp) / "pack"
            source.mkdir()
            (source / "walk.png").write_bytes(dummy_png(12, 2))
            meta = {"sheet": "walk.png", "frames": 6, "frame_width": 2, "frame_height": 2}
            (source / "manifest.json").write_text(json.dumps({"animations": {"walk": meta}}))
            store = ProfileStore(Path(temp) / "store")
            store.import_sprite_pack(None, source)
            self.assertEqual(set(store.sprites()), {"manifest.json", "walk.png"})

    def test_no_size_change_option_in_main(self):
        src = (self.ROOT / "main.py").read_text(encoding="utf-8")
        self.assertNotIn("Play Mode Pet Size", src)
        self.assertNotIn("set_pet_size", src)
        self.assertIn("PET_SIZE = 200", src)

    def test_no_bundled_asset_references(self):
        for name in ("main.py", "pet_engine.py", "actions.py", "profile_store.py",
                     "packager.py", "petnotif.spec"):
            src = (self.ROOT / name).read_text(encoding="utf-8")
            for banned in ('"assets"', "'assets'", "nyanko_", "cat_sitting", "kiss.gif"):
                self.assertNotIn(banned, src, f"{banned} found in {name}")

if __name__ == "__main__":
    unittest.main()

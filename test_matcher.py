"""Unit tests for image and color matching logic."""

import unittest

import numpy as np

from matcher import find_color_target, find_image_target


class TestMatcher(unittest.TestCase):
    def test_find_image_target_locates_moved_patch_with_offset(self) -> None:
        screen = np.zeros((200, 300, 3), dtype=np.uint8)
        rng = np.random.default_rng(42)
        patch = rng.integers(30, 240, size=(32, 32, 3), dtype=np.uint8)
        screen[80:112, 150:182] = patch

        res = find_image_target(screen, patch, threshold=0.95, offset_x=100, offset_y=50)
        self.assertTrue(res.found)
        self.assertEqual(res.x, 100 + 150 + 16)
        self.assertEqual(res.y, 50 + 80 + 16)
        self.assertGreaterEqual(res.confidence, 0.99)

    def test_find_image_target_returns_false_when_missing(self) -> None:
        screen = np.zeros((150, 150, 3), dtype=np.uint8)
        patch = np.zeros((24, 24, 3), dtype=np.uint8)
        patch[:12, :12] = [255, 0, 0]
        patch[12:, 12:] = [0, 255, 0]

        res = find_image_target(screen, patch, threshold=0.80)
        self.assertFalse(res.found)

    def test_find_image_target_rejects_flat_patch(self) -> None:
        screen = np.zeros((100, 100, 3), dtype=np.uint8)
        flat_patch = np.full((20, 20, 3), 200, dtype=np.uint8)

        res = find_image_target(screen, flat_patch)
        self.assertFalse(res.found)
        self.assertIn("no visual detail", res.reason)

    def test_find_image_target_rejects_wrong_color_same_shape(self) -> None:
        # Both patches have identical (+40, +40, +40) per-channel step so NCC == 1.0;
        # the color/brightness check must reject the wrong-color match.
        patch = np.full((24, 24, 3), [200, 80, 20], dtype=np.uint8)
        patch[6:18, 6:18] = [240, 120, 60]

        screen = np.zeros((120, 120, 3), dtype=np.uint8)
        gray_disabled = np.full((24, 24, 3), [80, 80, 80], dtype=np.uint8)
        gray_disabled[6:18, 6:18] = [120, 120, 120]
        screen[40:64, 40:64] = gray_disabled

        res = find_image_target(screen, patch, threshold=0.90)
        self.assertFalse(res.found)
        self.assertIn("color/brightness differed", res.reason)

    def test_find_color_target_picks_cluster_center_nearest_anchor(self) -> None:
        screen = np.zeros((120, 160, 3), dtype=np.uint8)
        # Cluster A around (25, 25)
        screen[20:31, 20:31] = [20, 220, 40]
        # Cluster B around (125, 85)
        screen[80:91, 120:131] = [22, 218, 42]

        res = find_color_target(
            screen,
            target_rgb=(20, 220, 40),
            tolerance=5,
            anchor_xy=(120, 90),
            offset_x=10,
            offset_y=20,
        )
        # Anchor (120, 90) in global coords -> (110, 70) local -> closest to Cluster B.
        self.assertTrue(res.found)
        self.assertTrue(130 <= res.x <= 140)
        self.assertTrue(100 <= res.y <= 110)

    def test_find_color_target_rejects_background_flood(self) -> None:
        screen = np.full((100, 100, 3), 255, dtype=np.uint8)
        res = find_color_target(screen, target_rgb=(255, 255, 255), tolerance=5)
        self.assertFalse(res.found)
        self.assertIn("background", res.reason)


if __name__ == "__main__":
    unittest.main()

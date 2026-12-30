"""Tests. Run with: python3 -m unittest discover -s tests"""
import contextlib
import io
import json
import os
import re
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import nibwright  # noqa: E402
from nibwright import curves, guides, native  # noqa: E402
from nibwright.camera import Camera  # noqa: E402
from nibwright.cli import main, page_list  # noqa: E402
from nibwright.compose import render_page  # noqa: E402
from nibwright.document import Ctx, Document, parse_json  # noqa: E402
from nibwright.errors import DrawError, DrawErrors  # noqa: E402
from nibwright.lines import END_DEFAULTS, parse_thickness, pressure  # noqa: E402
from nibwright.text import parse_ranges  # noqa: E402


def draw(spec, scale=1.0, **kw):
    spec = {"size": [200, 200], **spec}
    c = render_page(nibwright.load(spec).pages[0], scale, **kw)
    return c.array(), c.warnings


def px(a, x, y):
    return tuple(int(v) for v in a[y, x, :3])


RED, GREEN, BLUE, WHITE = (255, 0, 0), (0, 128, 0), (0, 0, 255), (255, 255, 255)


class Raises(unittest.TestCase):
    def problem(self, spec, *words):
        with self.assertRaises((DrawError, DrawErrors)) as cm:
            draw(spec)
        for w in words:
            self.assertIn(w, str(cm.exception))


class TestCurves(unittest.TestCase):
    def test_passes_through_points(self):
        pts = [(0, 0), (50, 80), (120, 20), (200, 90)]
        s = curves.spline(pts)
        np.testing.assert_allclose(s.bez[:, 0], pts[:-1], atol=1e-9)
        np.testing.assert_allclose(s.bez[-1, 3], pts[-1])

    def test_four_points_make_a_circle(self):
        s = curves.spline([(100, 0), (200, 100), (100, 200), (0, 100)], closed=True)
        r = np.hypot(*(curves.flatten(s) - 100).T)
        self.assertLess(np.abs(r - 100).max(), 0.3)

    def test_angle_sets_direction(self):
        for a in (0, 90, -45, 200):
            s = curves.spline([(0, 0), (100, 0), (200, 50)], [None, a, None])
            d = s.bez[1, 1] - s.bez[1, 0]
            self.assertAlmostEqual((np.degrees(np.arctan2(d[1], d[0])) - a + 180) % 360 - 180, 0, places=5)
            d = s.bez[0, 3] - s.bez[0, 2]
            self.assertAlmostEqual((np.degrees(np.arctan2(d[1], d[0])) - a + 180) % 360 - 180, 0, places=5)

    def test_two_points_are_straight(self):
        p = curves.flatten(curves.spline([(0, 0), (30, 40)]))
        np.testing.assert_allclose(p[:, 1] * 3, p[:, 0] * 4, atol=1e-9)

    def test_svg_path(self):
        s = curves.svg_path("M10 10h20v20H10z m5 5 l1,1")
        self.assertEqual((len(s), s[0].closed, s[1].closed), (2, True, False))
        with self.assertRaises(DrawError):
            curves.svg_path("M 1 2 L 3")
        with self.assertRaises(DrawError):
            curves.svg_path("M 1 2 X 3")

    def test_svg_arc(self):
        p = curves.flatten(curves.svg_path("M 0 50 A 50 50 0 0 1 100 50")[0])
        np.testing.assert_allclose(np.hypot(*(p - [50, 50]).T), 50, atol=0.05)
        self.assertLess(p[:, 1].min(), 1)

    def test_pressure_does_not_overshoot(self):
        w = pressure(parse_thickness([1, 9, 2, 2], "t"), np.linspace(0, 1, 200))
        self.assertGreaterEqual(w.min(), 1 - 1e-9)
        self.assertLessEqual(w.max(), 9 + 1e-9)


class TestRaster(unittest.TestCase):
    def test_exact_coverage(self):
        m = native.fill([np.array([[1.25, 1], [5, 1], [5, 4], [1.25, 4]])], (0, 0, 8, 6))
        self.assertAlmostEqual(float(m.sum()), 3.75 * 3, places=4)

    def test_overlap_counts_once(self):
        a = np.array([[1, 1], [6, 1], [6, 6], [1, 6]], float)
        self.assertAlmostEqual(float(native.fill([a, a + 2], (0, 0, 10, 10)).max()), 1)

    def test_blur_keeps_mass(self):
        for sigma in (1.0, 4.0, 9.5):
            m = np.zeros((121, 121), np.float32)
            m[60, 60] = 1
            native.blur(m, sigma)
            self.assertAlmostEqual(float(m.sum()), 1, places=2)
            yy, xx = np.mgrid[:121, :121] - 60
            self.assertAlmostEqual(float(np.sqrt((m * xx * xx).sum() / m.sum())), sigma, delta=sigma * 0.06)


class TestLines(Raises):
    def test_thickness(self):
        a, _ = draw({"lines": [{"start": [20, 100], "end": [180, 100], "thickness": 10, "ends": "flat"}]})
        self.assertEqual(int((a[:, 100, 0] < 128).sum()), 10)

    def test_ends_change_reach(self):
        def right(e):
            a, _ = draw({"lines": [{"start": [20, 100], "end": [150, 100], "thickness": 20, "ends": e}]})
            return int(np.flatnonzero(a[100, :, 0] < 128).max()) + 1
        self.assertEqual(right("flat"), 150)
        self.assertEqual(right("block"), 160)
        self.assertEqual(right("round"), 160)

    def test_every_end_draws(self):
        for t in END_DEFAULTS:
            e = {"type": t, **({"points": [[0, -1], [2, 0], [0, 1]]} if t == "shape" else {})}
            a, _ = draw({"lines": [{"start": [60, 100], "end": [140, 100], "thickness": 8, "ends": e}]})
            self.assertLess(a[100, 100, 0], 60, t)

    def test_zero_thickness_rejects_fill(self):
        self.problem({"lines": [{"id": "x", "start": [0, 0], "end": [9, 9], "thickness": 0, "fill": "red"}]}, "thickness 0", "lines[0] (x)")

    def test_zero_thickness_ignores_default_fill(self):
        a, _ = draw({"defaults": {"line": {"fill": "red"}}, "lines": [{"start": [0, 0], "end": [200, 200], "thickness": 0}]})
        self.assertTrue((a[..., :3] == 255).all())

    def test_gradient_and_angle(self):
        a, _ = draw({"lines": [{"start": [20, 100], "end": [180, 100], "thickness": 20,
                                "fill": {"type": "linear", "angle": 0, "colors": ["#f00", "#00f"]}}]})
        self.assertGreater(a[100, 25, 0], 220)
        self.assertGreater(a[100, 175, 2], 220)

    def test_dash_and_outline(self):
        a, _ = draw({"lines": [{"start": [0, 50], "end": [200, 50], "thickness": 4, "dash": [20, 20], "ends": "flat"},
                               {"start": [50, 150], "end": [150, 150], "thickness": 10, "fill": "red", "outline": {"thickness": 5, "fill": "blue"}}]})
        self.assertLess(a[50, 10, 0], 50)
        self.assertEqual(px(a, 30, 50), WHITE)
        self.assertEqual((px(a, 100, 150), px(a, 100, 157)), (RED, BLUE))

    def test_wobble_keeps_end_points(self):
        from nibwright.lines import Line
        l = Line({"start": [10, 10], "end": [190, 150], "wobble": 8}, Ctx("."), "l")
        p = l.polylines((1, 0, 0, 1, 0, 0))[0][0]
        np.testing.assert_allclose(p[[0, -1]], [[10, 10], [190, 150]], atol=1e-6)

    def test_errors_name_the_place(self):
        self.problem({"lines": [{"start": [0, 0], "end": [1, 1], "thicknes": 3}]}, "thickness", "lines[0]")
        self.problem({"lines": [{"start": [0, 0]}]}, "'end'")
        self.problem({"lines": [{"start": [0, 0], "end": [1, 1], "ends": "rond"}]}, "round")
        self.problem({"lines": [{"start": [0, 0, 5], "end": [1, 1]}]}, "camera")

    def test_all_errors_at_once(self):
        with self.assertRaises(DrawErrors) as cm:
            draw({"lines": [{"start": [0, 0]}, {"start": [0, 0], "end": [1, 1], "fill": "redd"}], "colors": [{"at": [1, 1]}]})
        self.assertEqual(len(cm.exception.errors), 3)


class TestColors(Raises):
    BOX = {"id": "box", "rect": [50, 50, 100, 100], "thickness": 4}

    def test_section_fill(self):
        a, w = draw({"lines": [self.BOX], "colors": [{"at": [100, 100], "fill": "red"}]})
        self.assertEqual((px(a, 100, 100), px(a, 20, 20)), (RED, WHITE))
        self.assertEqual(w, [])

    def test_outside_fill(self):
        a, _ = draw({"lines": [self.BOX], "colors": [{"at": [5, 5], "fill": "blue"}]})
        self.assertEqual((px(a, 100, 100), px(a, 195, 195), px(a, 5, 195)), (WHITE, BLUE, BLUE))

    def test_section_split_by_invisible_line(self):
        a, _ = draw({"lines": [self.BOX, {"start": [100, 50], "end": [100, 150], "thickness": 0}],
                     "colors": [{"at": [70, 100], "fill": "red"}, {"at": [130, 100], "fill": "blue"}]})
        self.assertEqual((px(a, 97, 100), px(a, 103, 100)), (RED, BLUE))

    def test_blur_on_invisible_line_fades(self):
        a, _ = draw({"lines": [self.BOX, {"start": [100, 50], "end": [100, 150], "thickness": 0, "blur": 8}],
                     "colors": [{"at": [70, 100], "fill": "red"}, {"at": [130, 100], "fill": "blue"}]})
        r = a[100, 55:145, 0].astype(int)
        self.assertTrue(60 < a[100, 100, 0] < 200)
        self.assertTrue((np.diff(r) <= 2).all())
        self.assertEqual(px(a, 40, 100), WHITE)  # nothing bleeds past the ink

    def test_fade_line_sticking_out_does_not_bleed(self):
        a, w = draw({"size": [400, 400], "lines": [{"circle": [200, 200, 140], "thickness": 6},
                     {"start": [240, 50], "end": [240, 350], "curve": [[290, 200]], "thickness": 0, "blur": 14}],
                     "colors": [{"at": [150, 200], "fill": "#f2a65a"}, {"at": [325, 200], "fill": "#a34a3a"}]})
        yy, xx = np.mgrid[:400, :400]
        r = np.hypot(xx + 0.5 - 200, yy + 0.5 - 200)
        self.assertTrue((a[r > 145][:, :3] == 255).all())
        self.assertFalse((a[r < 135][:, 2] > 120).any())  # and no white gets in
        self.assertEqual(w, [])

    def test_small_gap_is_closed_and_large_gap_reported(self):
        def corner(g):
            return [{"start": [50, 50], "end": [150, 50]}, {"start": [150, 50 + g], "end": [150, 150]}, {"start": [150, 150], "end": [50, 150]},
                    {"start": [50, 150], "end": [50, 50]}]
        a, _ = draw({"lines": corner(3), "colors": [{"at": [100, 100], "fill": "red"}]})
        self.assertEqual((px(a, 100, 100), px(a, 20, 20)), (RED, WHITE))
        a, w = draw({"layers": [{"colors": [{"all": True, "fill": "#eee"}]}], "lines": corner(30), "colors": [{"at": [100, 100], "fill": "red"}]})
        self.assertEqual(px(a, 20, 20), RED)
        self.assertTrue(any("spilled" in x for x in w))

    def test_same_section_twice_warns(self):
        _, w = draw({"lines": [self.BOX], "colors": [{"at": [80, 80], "fill": "red"}, {"at": [120, 120], "fill": "blue"}]})
        self.assertTrue(any("same section" in x for x in w))

    def test_inside_joins_lines_in_any_direction(self):
        lines = [{"id": "a", "start": [50, 50], "end": [150, 50]}, {"id": "b", "start": [150, 150], "end": [150, 50]}, {"id": "c", "start": [150, 150], "end": [50, 50]}]
        a, _ = draw({"lines": lines, "colors": [{"inside": ["a", "c", "b"], "fill": "red"}]})
        self.assertEqual((px(a, 130, 80), px(a, 80, 130)), (RED, WHITE))

    def test_clip_to_other_colour(self):
        a, _ = draw({"colors": [{"id": "r", "rect": [0, 0, 100, 200], "fill": "red"}, {"circle": [100, 100, 50], "fill": "blue", "clip": "r"}]})
        self.assertEqual((px(a, 80, 100), px(a, 120, 100)), (BLUE, WHITE))

    def test_radial_and_patterns(self):
        a, _ = draw({"colors": [{"circle": [100, 100, 80], "fill": {"type": "radial", "colors": ["#f00", "#00f"]}}]})
        self.assertGreater(a[100, 100, 0], 250)
        self.assertGreater(a[100, 176, 2], 230)
        for t in ("halftone", "hatch", "crosshatch", "noise"):
            a, _ = draw({"colors": [{"all": True, "fill": {"type": t, "color": "#000", "density": 0.3, "size": 10}}]})
            self.assertTrue(90 < a[..., 0].mean() < 235, t)

    def test_flat_colour_is_exact(self):
        a, _ = draw({"background": "#5277a3"})
        self.assertTrue((a[..., :3] == (0x52, 0x77, 0xa3)).all())

    def test_gradient_errors(self):
        self.problem({"background": {"type": "linear", "colors": ["#fff"]}}, "at least 2")
        self.problem({"background": {"type": "liner", "colors": []}}, "linear")
        self.problem({"colors": [{"inside": "nope", "fill": "red"}]}, "nope")

    def test_shape_hanging_off_the_page(self):
        spec = {"layers": [{"name": "c", "position": [-60, 0], "lines": [{"rect": [20, 50, 100, 100]}], "colors": [{"at": [40, 100], "fill": "red"}]}]}
        a, _ = draw(spec)
        self.assertEqual((px(a, 10, 100), px(a, 100, 100)), (RED, WHITE))


class TestLayers(Raises):
    def test_order(self):
        a, _ = draw({"layers": [{"colors": [{"all": True, "fill": "red"}]}, {"colors": [{"rect": [0, 0, 100, 200], "fill": "blue"}]}]})
        self.assertEqual((px(a, 50, 100), px(a, 150, 100)), (BLUE, RED))

    def test_transform_and_flip(self):
        l = {"colors": [{"rect": [0, 0, 10, 10], "fill": "red"}], "position": [100, 100], "scale": 3}
        a, _ = draw({"layers": [l]})
        self.assertEqual((px(a, 115, 115), px(a, 85, 115)), (RED, WHITE))
        a, _ = draw({"layers": [{**l, "flip": "x"}]})
        self.assertEqual((px(a, 115, 115), px(a, 85, 115)), (WHITE, RED))

    def test_blend_and_opacity(self):
        a, _ = draw({"background": "#808080", "layers": [{"blend": "multiply", "colors": [{"all": True, "fill": "#808080"}]}]})
        self.assertAlmostEqual(int(a[5, 5, 0]), 64, delta=1)
        a, _ = draw({"layers": [{"opacity": 0.5, "colors": [{"all": True, "fill": "#000"}]}]})
        self.assertAlmostEqual(int(a[5, 5, 0]), 128, delta=1)

    def test_symbols_show_hide_palette(self):
        sym = {"s": {"palette": {"c": "red"}, "layers": [{"name": "a", "colors": [{"all": True, "fill": "c"}]},
                                                         {"name": "b", "hidden": True, "colors": [{"rect": [0, 0, 50, 50], "fill": "green"}]}]}}
        a, _ = draw({"symbols": sym, "layers": [{"use": "s"}]})
        self.assertEqual(px(a, 20, 20), RED)
        a, _ = draw({"symbols": sym, "layers": [{"use": "s", "show": "b", "palette": {"c": "blue"}}]})
        self.assertEqual((px(a, 20, 20), px(a, 100, 100)), (GREEN, BLUE))
        self.problem({"symbols": sym, "layers": [{"use": "s", "show": "zzz"}]}, "zzz")
        self.problem({"symbols": {"s": {"layers": [{"use": "s"}]}}, "layers": [{"use": "s"}]}, "uses itself")

    def test_scale_is_vector(self):
        a, _ = draw({"lines": [{"rect": [50, 50, 100, 100], "thickness": 4}], "colors": [{"at": [100, 100], "fill": "red"}]}, 2.0)
        self.assertEqual(a.shape[:2], (400, 400))
        self.assertEqual(int((a[200, :150, 0] < 128).sum()), 8)

    def test_repeat(self):
        a, _ = draw({"colors": [{"rect": [0, 0, 10, 10], "fill": "red", "repeat": {"count": [3, 2], "offset": [[40, 0], [0, 50]]}}]})
        self.assertEqual([px(a, x, y) for x, y in ((5, 5), (85, 55), (125, 5), (25, 5))], [RED, RED, WHITE, WHITE])

    def test_guide_layers_are_hidden(self):
        s = {"layers": [{"guide": True, "colors": [{"all": True, "fill": "red"}]}]}
        self.assertEqual(px(draw(s)[0], 5, 5), WHITE)
        self.assertEqual(px(draw(s, guides=True)[0], 5, 5), RED)


class TestShapes(Raises):
    def test_repeat_in_three_directions(self):
        a, _ = draw({"shapes": [{"rect": [0, 0, 5, 5], "fill": "#f00", "line": False, "repeat": {"count": [2, 2, 2], "offset": [[10, 0], [0, 10], [100, 100]]}}]})
        self.assertEqual([px(a, x + 2, y + 2)[1] for x, y in ((0, 0), (10, 10), (100, 100), (110, 110), (50, 50))], [0, 0, 0, 0, 255])
        self.problem({"shapes": [{"rect": [0, 0, 5, 5], "repeat": {"count": [2, 2, 2], "offset": [[1, 0], [0, 1]]}}]}, "one offset for each")

    def test_clip_to_several_shapes(self):
        a, _ = draw({"layers": [{"clip": [{"rect": [0, 0, 60, 60]}, {"polygon": [[40, 40], [40, 100], [100, 100], [100, 40]]}], "colors": [{"all": True, "fill": "#f00"}]}]})
        self.assertEqual([px(a, *p)[1] for p in ((10, 10), (50, 50), (90, 90), (90, 10), (150, 150))], [0, 0, 0, 255, 255])

    CAM = {"camera": {"position": [0, 2, 0], "fov": 90}}

    def test_shape_is_filled_shaded_and_inked(self):
        a, w = draw({"shapes": [{"rect": [50, 50, 100, 100], "fill": "red", "line": 4, "shade": [{"rect": [120, 0, 200, 200], "fill": "blue"}]}]})
        self.assertEqual((px(a, 80, 100), px(a, 140, 100), px(a, 170, 100), px(a, 50, 100)), (RED, BLUE, WHITE, (0, 0, 0)))
        self.assertEqual(w, [])

    def test_later_shapes_cover_earlier_lines(self):
        a, _ = draw({"shapes": [{"rect": [20, 90, 160, 20], "fill": "red"}, {"rect": [80, 40, 40, 120], "fill": "blue", "line": False}]})
        self.assertEqual((px(a, 100, 90), px(a, 100, 100), px(a, 40, 100)), (BLUE, BLUE, RED))

    def test_fills_cycle_over_copies(self):
        a, _ = draw({"shapes": [{"rect": [0, 0, 20, 20], "line": False, "fills": ["red", "blue"], "repeat": {"count": 4, "offset": [30, 0]}}]})
        self.assertEqual([px(a, x, 10) for x in (10, 40, 70, 100, 130)], [RED, BLUE, RED, BLUE, WHITE])

    def test_errors_point_at_the_shape(self):
        self.problem({"shapes": [{"id": "x", "rect": [0, 0, 5, 5], "fill": "redd"}]}, "shapes[0] (x).fill")
        self.problem({"shapes": [{"rect": [0, 0, 5, 5], "shade": [{"circle": [1, 1, 2], "fill": "redd"}]}]}, "shapes[0].shade[0].fill")
        self.problem({"shapes": [{"rect": [0, 0, 5, 5], "lines": [{"start": [0, 0]}]}]}, "shapes[0].lines[0]", "'end'")
        self.problem({"shapes": [{"rect": [0, 0, 5, 5], "fil": "red"}]}, "did you mean 'fill'")

    def test_open_outline(self):
        spec = {"polygon": [[50, 50], [150, 50], [150, 150], [50, 150]], "fill": "red", "line": 6}
        for n, dark in ((0, True), (1, False)):
            a, _ = draw({"shapes": [{**spec, **({"open": n} if n else {})}]})
            self.assertEqual(a[100, 50, 0] < 60, dark)
            self.assertEqual(px(a, 60, 100), RED)

    def test_corners_make_straight_edges(self):
        a, _ = draw({"shapes": [{"points": [[50, 50], [150, 50], [150, 150], [50, 150]], "corners": True, "fill": "red", "line": False}]})
        self.assertEqual(int((a[..., 1] < 128).sum()), 10000)

    def test_bumps_point_outwards(self):
        def reach(sub, h):
            q = curves.flatten(curves.bumps(sub, 20, h))
            return np.hypot(*(q - 100).T).max()
        c = curves.ellipse(100, 100, 50, 50)
        back = curves.Sub(c.bez[::-1, ::-1], True)
        for s in (c, back):
            self.assertGreater(reach(s, 8), 55)
            self.assertLess(reach(s, -8), 51.5)

    def test_scatter(self):
        def dots(seed):
            return draw({"colors": [{"circle": [0, 0, 3], "fill": "red", "scatter": {"count": 12, "box": [50, 50, 100, 100], "apart": 12, "seed": seed}}]})[0]
        a, b = dots(1), dots(1)
        self.assertTrue((a == b).all())
        self.assertTrue((a != dots(2)).any())
        ys, xs = np.nonzero(a[..., 1] < 128)
        self.assertTrue(xs.min() >= 46 and xs.max() <= 154 and ys.min() >= 46 and ys.max() <= 154)

    def test_flat_shapes_scatter_in_space(self):
        cam = Camera(self.CAM["camera"], (200, 200))
        for kind in ("shapes", "colors"):
            a, _ = draw({**self.CAM, kind: [{"circle": [0, 0, 4], "fill": "red", "scatter": {"count": 9, "box": [[1, 2, 4], [2, 3, 5]]}}]})
            ys, xs = np.nonzero(a[..., 1] < 128)
            (x0, y1), (x1, y0) = cam.project([1, 2, 5]), cam.project([2, 3, 4])
            self.assertTrue(xs.min() > x0 - 6 and xs.max() < x1 + 6 and ys.min() > y0 - 6 and ys.max() < y1 + 6, kind)
        self.problem({"shapes": [{"circle": [0, 0, 4], "scatter": {"box": [[1, 2, 4], [2, 3, 5]]}}]}, "camera")

    def test_ring_is_round_in_space(self):
        d = nibwright.load({"size": [200, 200], **self.CAM, "lines": [{"ring": [0, 0, 5, 1]}]})
        p, cam = curves.flatten(d.pages[0].root.lines[0].subs[0]), Camera(self.CAM["camera"], (200, 200))
        np.testing.assert_allclose(p[:, 0].max() - 100, -(p[:, 0].min() - 100), atol=0.01)
        np.testing.assert_allclose(p[:, 1].max(), cam.project([0, 0, 4])[1], atol=0.01)
        self.problem({"lines": [{"ring": [0, 0, 5, 1]}]}, "camera")

    def test_cast_lands_where_the_light_goes(self):
        cam = Camera(self.CAM["camera"], (200, 200))
        cast = {"light": [1, -1, 0], "on": {"y": 0}}
        d = nibwright.load({"size": [200, 200], **self.CAM, "lines": [{"polyline": [[-1, 1, 4], [-1, 2, 4]], "cast": cast}]})
        p = d.pages[0].root.lines[0].subs[0].bez
        np.testing.assert_allclose([p[0, 0], p[-1, 3]], [cam.project([0, 0, 4]), cam.project([1, 0, 4])], atol=1e-6)
        self.problem({**self.CAM, "lines": [{"polyline": [[0, 1, 4], [0, 2, 4]], "cast": {"light": [1, 1, 0]}}]}, "never reaches y = 0")

    def test_repeat_around_an_axis(self):
        cam = Camera(self.CAM["camera"], (200, 200))
        d = nibwright.load({"size": [200, 200], **self.CAM, "lines": [{"start": [1, 0, 5], "end": [1, 1, 5], "repeat": {"count": 4, "around": [0, 5]}}]})
        got = [s.bez[0, 0] for s in d.pages[0].root.lines[0].subs]
        np.testing.assert_allclose(got, [cam.project(q) for q in ([1, 0, 5], [0, 0, 6], [-1, 0, 5], [0, 0, 4])], atol=1e-6)

    def test_layer_placed_in_space(self):
        for z, half in ((5, 20), (10, 10)):
            a, _ = draw({**self.CAM, "layers": [{"position": [0, 2, z], "unit": 100, "colors": [{"rect": [-100, -100, 200, 200], "fill": "red"}]}]})
            self.assertEqual(int((a[100, :, 1] < 128).sum()), 2 * half)
        self.problem({"layers": [{"position": [0, 0, 5]}]}, "camera")

    def test_cylinder_and_shadow(self):
        a, w = draw({**self.CAM, "solids": [{"cylinder": [0, 0, 5, 1, 1], "fill": "red", "shade": 0, "line": False, "shadow": "blue", "light": [-1, 1, 0]}]})
        x, y = Camera(self.CAM["camera"], (200, 200)).project([0, 0.5, 5])
        self.assertEqual(px(a, int(x), int(y)), RED)
        x, y = Camera(self.CAM["camera"], (200, 200)).project([1.6, 0, 5])
        self.assertEqual(px(a, int(x), int(y)), BLUE)

    def test_along(self):
        sym = {"dot": {"colors": [{"circle": [0, 0, 6], "fill": "red"}]}, "sq": {"colors": [{"rect": [-6, -6, 12, 12], "fill": "blue"}]}}
        a, _ = draw({"symbols": sym, "layers": [{"along": {"start": [20, 100], "end": [180, 100], "use": ["dot", "sq"], "count": 5}}]})
        self.assertEqual([px(a, x, 100) for x in (22, 60, 100, 140, 177, 80)], [RED, BLUE, RED, BLUE, RED, WHITE])
        self.problem({"symbols": sym, "layers": [{"along": {"start": [0, 0], "end": [9, 9], "use": "dto"}}]}, "dot")


class TestCamera(unittest.TestCase):
    def test_line_weight_by_distance(self):
        def ink(z, **k):
            a, _ = draw({"camera": {"position": [0, 0, 0], "fov": 90}, "lines": [{"start": [-9, 0, z], "end": [9, 0, z], "thickness": 10, **k}]})
            return sum(px(a, 100, y)[0] < 128 for y in range(200))
        self.assertEqual((ink(4), ink(8)), (10, 10))
        self.assertEqual((ink(4, depth=4), ink(8, depth=4), ink(2, depth=4)), (10, 5, 20))

    def test_projection(self):
        c = Camera({"position": [0, 1.6, 0], "horizon": 300}, (1000, 800))
        self.assertAlmostEqual(c.project([0, 1.6, 10])[1], 300)  # eye height is on the horizon
        self.assertAlmostEqual(c.project([3, 1.6, 50])[1], 300)
        near, far = c.project([1, 0, 5]), c.project([1, 0, 50])
        vp = c.vanishing_point([0, 0, 1])
        self.assertLess(np.hypot(*(far - vp)), np.hypot(*(near - vp)))

    def test_polygon_behind_camera_is_cut(self):
        c = Camera({}, (1000, 800))
        self.assertIsNotNone(c.project_poly([[-1, 0, -5], [1, 0, -5], [1, 0, 5], [-1, 0, 5]], True))
        self.assertIsNone(c.project_poly([[-1, 0, -5], [1, 0, -5], [1, 0, -2]], True))

    def test_nearer_solid_covers_farther(self):
        s = {"camera": {"position": [0, 1, 0]}, "solids": [{"box": [-1, 0, 4, 2, 2, 1], "fill": "red", "shade": 0, "line": False},
                                                           {"box": [-3, 0, 9, 6, 4, 1], "fill": "blue", "shade": 0, "line": False}]}
        self.assertEqual(px(draw(s)[0], 100, 100), RED)


class TestText(Raises):
    def test_ranges(self):
        f = parse_ranges([2, 3], "abcdefg", "p")
        self.assertEqual("".join("x" if v else "." for v in f), "..xxx..")
        self.assertEqual(sum(parse_ranges([{"index": 0, "range": 1}, "fg"], "abcdefg", "p")), 3)
        with self.assertRaises(DrawError):
            parse_ranges([5, 9], "abcdefg", "p")
        with self.assertRaises(DrawError):
            parse_ranges("zz", "abcdefg", "p")

    def test_position_is_top_left_of_capitals(self):
        a, _ = draw({"text": [{"text": "HI", "position": [40, 60], "font_size": 50}]})
        ys, xs = np.nonzero(a[..., 0] < 128)
        self.assertAlmostEqual(int(ys.min()), 60, delta=2)
        self.assertAlmostEqual(int(xs.min()), 40, delta=6)

    def test_bold_is_heavier_and_wraps(self):
        ink = lambda **k: int((draw({"text": [{"text": "some words", "position": [5, 20], "font_size": 30, **k}]})[0][..., 0] < 128).sum())  # noqa: E731
        self.assertGreater(ink(bold=True), ink() * 1.15)
        d = nibwright.load({"size": [400, 400], "text": [{"text": "one two three four five", "width": 100, "font_size": 24}]})
        self.assertGreater(len(d.pages[0].texts[0].lines), 2)

    def test_unknown_font(self):
        self.problem({"text": [{"text": "x", "font": "Banger"}]}, "Bangers")

    def test_text_is_above_bubbles(self):
        a, _ = draw({"bubbles": [{"text": "x", "position": [100, 100], "size": [150, 150], "type": "box"}],
                     "text": [{"text": "I", "position": [80, 60], "font_size": 80, "fill": "red"}]})
        self.assertTrue((a[..., :3] == RED).all(-1).any())


class TestBubbles(Raises):
    def test_every_type_fits_its_text(self):
        for t in ("speech", "round", "box", "caption", "thought", "shout", "whisper", "electric", "wavy"):
            d = nibwright.load({"size": [800, 600], "bubbles": [{"type": t, "text": "Some longer words to wrap around", "position": [400, 300], "tail": [600, 520]}]})
            b = d.pages[0].bubbles[0]
            self.assertLessEqual(b.text.w, 2 * b.hw, t)
            self.assertLessEqual(b.text.h, 2 * b.hh, t)
            self.assertEqual(d.warnings, [], t)

    def test_bubble_covers_lines(self):
        a, _ = draw({"lines": [{"start": [0, 100], "end": [200, 100], "thickness": 20}], "bubbles": [{"text": " ", "position": [100, 100], "size": [100, 80]}]})
        self.assertEqual(px(a, 100, 100), WHITE)

    def test_edge(self):
        for side in ("left", "right", "top", "bottom", "top-left", "top-right", "bottom-left", "bottom-right"):
            for t in ("speech", "round", "box", "caption", "thought", "shout"):
                d = nibwright.load({"size": [800, 600], "bubbles": [{"type": t, "text": "Stuck to the edge", "edge": side}]})
                b = d.pages[0].bubbles[0]
                self.assertEqual(d.warnings, [], (side, t))
                x0, y0, x1, y1 = b.visible()
                self.assertEqual((x0 == 0, y0 == 0, x1 == 800, y1 == 600), tuple(s in side for s in ("left", "top", "right", "bottom")), (side, t))
                x, y, w, h = b.text.box
                self.assertTrue(x >= x0 and y >= y0 and x + w <= x1 and y + h <= y1, (side, t))

    def test_edge_of_panels(self):
        d = {"size": [400, 300], "panels": [{"id": "p", "points": [[50, 50], [350, 50], [250, 250], [50, 250]], "border": 4, "background": "#00f"}],
             "bubbles": [{"panel": "p", "edge": "right", "text": " ", "size": [80, 100], "fill": "#f00", "outline": 0}]}
        a, w = draw(d)
        self.assertEqual(w, [])
        self.assertEqual(px(a, 285, 150), RED)  # right up to the slanted border
        self.assertEqual(px(a, 320, 150), WHITE)
        d["bubbles"][0]["edge"] = {"side": "top", "span": True}
        d["bubbles"][0]["type"] = "caption"
        a, _ = draw(d)
        self.assertEqual([px(a, x, 60) for x in (60, 200, 330)], [RED] * 3)

    def test_edge_problems(self):
        b = {"text": "a", "edge": "left"}
        self.problem({"bubbles": [{**b, "anchor": "top"}]}, "anchor")
        self.problem({"bubbles": [{**b, "edge": "bottom-left", "position": [5, 5]}]}, "position")
        self.problem({"bubbles": [{**b, "edge": {"side": "top-left", "span": True}}]}, "single side")
        self.problem({"bubbles": [{**b, "edge": "lft"}]}, "left")

    def test_clip_and_outlines(self):
        a, w = draw({"bubbles": [{"text": " ", "position": [100, 100], "size": [60, 60], "type": "caption", "fill": "#fff",
                                  "outline": [4, {"thickness": 6, "fill": "#f00"}]}]})
        self.assertEqual((px(a, 68, 100)[:3], px(a, 63, 100)[:3], px(a, 57, 100)), ((17, 17, 17), (255, 0, 0), WHITE))
        _, w = draw({"bubbles": [{"text": "a", "position": [195, 100], "size": [80, 60], "clip": True}]})
        self.assertEqual(w, [])

    def test_shape_keys(self):
        def size(**k):
            b = nibwright.load({"size": [900, 600], "bubbles": [{"text": "Some words that wrap around", "position": [450, 300], **k}]}).pages[0].bubbles[0]
            return b.hw / b.hh
        self.assertGreater(size(aspect=5), size(aspect=1) * 1.8)
        for k in ({"wobble": 4}, {"roundness": 5}, {"padding": [30, 8]}, {"tail": {"to": [700, 500], "type": "zigzag", "gap": 20, "from": 45}}):
            self.assertEqual(nibwright.load({"size": [900, 600], "bubbles": [{"text": "Hello", "position": [450, 300], **k}]}).warnings, [])

    def test_warnings(self):
        _, w = draw({"bubbles": [{"text": "off the page", "position": [5, 100]}]})
        self.assertTrue(any("runs off" in x for x in w))
        _, w = draw({"bubbles": [{"text": "aaaa", "position": [90, 100]}, {"text": "bbbb", "position": [110, 100]}]})
        self.assertTrue(any("overlaps" in x for x in w))
        self.problem({"bubbles": [{"text": "a", "position": [90, 100], "join": "q"}]}, "'q'")


class TestImagesAndPanels(Raises):
    def test_panel_clips_its_drawing(self):
        a, _ = draw({"panels": [{"id": "p", "box": [50, 50, 100, 100], "border": 0, "drawing": {"colors": [{"rect": [-50, 0, 300, 300], "fill": "red"}]}}]})
        self.assertEqual((px(a, 100, 100), px(a, 20, 100), px(a, 160, 100)), (RED, WHITE, WHITE))

    def test_picture_file_scale_and_position(self):
        from PIL import Image
        with tempfile.TemporaryDirectory() as t:
            Image.new("RGB", (20, 10), "#ff0000").save(Path(t) / "r.png")
            (Path(t) / "d.json").write_text(json.dumps({"size": [200, 200], "images": [{"src": "r.png", "position": [40, 40], "scale": 4}]}))
            a = render_page(nibwright.load(Path(t) / "d.json").pages[0]).array()
        self.assertEqual([px(a, x, y) for x, y in ((45, 45), (115, 75), (125, 50), (80, 85))], [RED, RED, WHITE, WHITE])

    def test_rotated_drawing_keeps_sections(self):
        a, _ = draw({"images": [{"drawing": {"size": [100, 100], "lines": [{"start": [50, 0], "end": [50, 100]}],
                                             "colors": [{"at": [20, 50], "fill": "red"}, {"at": [80, 50], "fill": "blue"}]},
                                 "position": [100, 100], "anchor": "center", "rotate": 30}]})
        self.assertEqual((px(a, 75, 86), px(a, 125, 114), px(a, 5, 5)), (RED, BLUE, WHITE))

    def test_layout(self):
        d = nibwright.load({"size": [1000, 1000], "layout": {"margin": 50, "gutter": 20, "rows": [[1, 1], {"height": 2, "cols": 1}]}, "panels": [{}, {}, {}]})
        b = [v["box"] for v in d.pages[0].panels.values()]
        self.assertEqual(b[0][:2], [50, 50])
        self.assertEqual(b[1][0] - b[0][0] - b[0][2], 20)
        self.assertEqual(b[2][1] + b[2][3], 950)

    def test_self_reference(self):
        with tempfile.TemporaryDirectory() as t:
            f = Path(t) / "a.json"
            f.write_text('{"size": [9, 9], "images": [{"src": "a.json"}]}')
            with self.assertRaises(DrawErrors) as cm:
                nibwright.load(f)
        self.assertIn("contains itself", str(cm.exception))


class TestGuides(unittest.TestCase):
    def test_faces_render_cleanly(self):
        for yaw in (-90, -60, -45, -20, 0, 10, 35, 50, 75, 100):
            for e in ("neutral", "shout", "laugh"):
                _, w = draw({"size": [600, 700], "layers": [guides.face_layer(guides.face((300, 330), 400, yaw, 5, 3, e))]})
                self.assertEqual(w, [], (yaw, e))

    def test_face_proportions(self):
        f = guides.face((400, 400), 400)
        self.assertAlmostEqual(f["chin"][1] - f["crown"][1], 400, delta=3)
        self.assertAlmostEqual(f["left_eye"]["iris"]["center"][0] + f["right_eye"]["iris"]["center"][0], 800, delta=1)
        t = guides.face((400, 400), 400, yaw=30)
        self.assertGreater(t["nose"]["tip"][0], 440)

    def test_figures_stand_on_the_ground(self):
        for p in guides.POSES:
            f = guides.figure((300, 900), 800, p)
            self.assertLess(max(v[1] for v in f["joints"].values()), 900.1)
            draw({"size": [800, 1000], "layers": [guides.figure_layer(f)]})


class TestFiles(unittest.TestCase):
    def run_cli(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                code = main([str(a) for a in args])
            except SystemExit as e:
                code = e.code
        return code, out.getvalue(), err.getvalue()

    def test_json_comments(self):
        self.assertEqual(parse_json('{"a": "http://x, ]", /* c */ "b": [1, 2,], // d\n}'), {"a": "http://x, ]", "b": [1, 2]})
        with self.assertRaises(DrawError) as cm:
            parse_json('{\n "a": 1\n "b": 2}')
        self.assertIn("line 3", str(cm.exception))

    def test_page_list(self):
        self.assertEqual(page_list("1,3-4", 5), [0, 2, 3])

    def test_templates(self):
        for f in (ROOT / "nibwright" / "templates").glob("*.json"):
            c = render_page(nibwright.load(f).pages[0], 0.4)
            self.assertEqual([w for w in c.warnings], [], f.name)

    def test_cli(self):
        with tempfile.TemporaryDirectory() as t:
            t = Path(t)
            self.assertEqual(self.run_cli("new", t / "a.json", "-t", "page")[0], 0)
            self.assertNotEqual(self.run_cli("new", t / "a.json")[0], 0)  # never overwrites
            code, out, _ = self.run_cli("render", t / "a.json", "-o", t / "a.png", "-s", 0.25, "--json")
            self.assertEqual((code, json.loads(out)["files"][0]["width"]), (0, 400))
            self.assertEqual(self.run_cli("render", t / "a.json", "-o", t / "c.png", "--crop", "60,60,400,300", "--grid", "--names")[0], 0)
            (t / "book.json").write_text(json.dumps({"pages": ["a.json", {"size": [300, 400]}], "output": "out/p.png"}))
            self.assertEqual(self.run_cli("render", t / "book.json", "-s", 0.2)[0], 0)
            self.assertTrue((t / "out" / "p_001.png").exists() and (t / "out" / "p_002.png").exists())
            self.assertEqual(self.run_cli("render", t / "book.json", "-s", 0.2, "-o", t / "b.cbz")[0], 0)
            self.assertEqual(zipfile.ZipFile(t / "b.cbz").namelist(), ["page_001.png", "page_002.png"])
            self.assertEqual(self.run_cli("render", t / "book.json", "-s", 0.2, "-o", t / "b.pdf")[0], 0)
            self.assertTrue((t / "b.pdf").read_bytes().startswith(b"%PDF"))
            (t / "bad.json").write_text('{"size": [10, 10], "linse": []}')
            code, out, _ = self.run_cli("validate", t / "bad.json", "--json")
            self.assertEqual((code, json.loads(out)["ok"]), (1, False))
            self.assertIn("lines", out)
            code, out, _ = self.run_cli("inspect", t / "a.json", "--image", t / "s.png")
            self.assertNotEqual(code, None)
        self.assertEqual(self.run_cli("guide", "face", "--at", "-20,40", "--layer")[0], 0)

    def test_script_guide_comes_with_the_skill(self):
        with tempfile.TemporaryDirectory() as t:
            self.assertEqual(self.run_cli("skill", "--install", "--dir", t)[0], 0)
            for name in ("SKILL.md", "SCRIPTING.md"):
                self.assertEqual((Path(t) / "nibwright" / name).read_text(encoding="utf-8"), (ROOT / name).read_text(encoding="utf-8"))
        self.assertIn("# Writing the script", self.run_cli("docs", "scripting")[1])

    def test_script_drawing(self):
        with tempfile.TemporaryDirectory() as t:
            f = Path(t) / "s.py"
            f.write_text("drawing = {'size': [50, 40], 'background': 'red'}")
            self.assertEqual(nibwright.render(f).size, (50, 40))


class TestDocs(unittest.TestCase):
    def test_json_blocks_in_the_docs_are_valid(self):
        """Every ```json block in the manual and the skill loads; fragments are wrapped into a drawing first."""
        n = 0
        for name in ("DOCS.md", "SKILL.md", "SCRIPTING.md", "README.md"):
            for m in re.finditer(r"```json\n(.*?)```", (ROOT / name).read_text(encoding="utf-8"), re.S):
                d = parse_json(m.group(1), f"{name} block:\n{m.group(1)}\n")
                if "size" not in d and "pages" not in d:
                    d = {"size": [1600, 2400], **d}
                with self.subTest(file=name, block=m.group(1)[:80]):
                    doc = Document(d, ROOT / "nibwright" / "templates", "doc")
                    for p in doc.pages:
                        render_page(p, 0.25)
                n += 1
        self.assertGreater(n, 15)


if __name__ == "__main__":
    unittest.main()

"""edit_image, the Desktop tool that edits an image FILE with Pillow (2026-12-11).

Asked for after the user found Paint 3D has no API: rather than drive an
editor through screenshots and clicks, the agent changes the file itself.
Placed in the Desktop group beside view_image (the user's placement for that
tool, 2026-10-13; this one is its other half). The pure work is in
myagent/image_edit.py; DesktopMixin.do_edit_image wraps it and returns the
result the way view_image returns a file.

Pinned here: the schema, its group and its enum; the dispatch in both apps;
every operation on real temp files (clockwise rotation with the canvas
turning, other angles growing it, flip, crop, resize, the enhancements); the
saving rules (the source kept, the numbered default name, a taken save_path
refused, overwrite through a temporary file, JPEG from a transparent image on
white); EXIF orientation applied, the rest of the EXIF and a fitting colour
profile kept; a multi-frame file
refused; a bad step writing nothing; and the result's text opening with
FILE_IMAGE_MARKER, with no "(WxH pixels)" and the coordinate state untouched.
"""

import inspect
import os
import re
import tempfile
import unittest

from myagent import constants as C
from myagent import image_edit
from myagent.desktop_mixin import DesktopMixin
from myagent.helpers import _SCREENSHOT_DIMS_RE, FILE_IMAGE_MARKER, is_camera_result
from myagent.streaming_mixin import StreamingMixin

try:
    from PIL import Image
except ImportError:          # pragma: no cover - the venv has Pillow
    Image = None

BLUE = (0, 0, 255)
RED = (200, 0, 0)


def _host(provider="Anthropic"):
    host = object.__new__(DesktopMixin)
    host.provider = provider
    return host


def _marked(path, size=(400, 200), fmt="PNG"):
    """A red picture with a blue square in its top-left corner."""
    im = Image.new("RGB", size, RED)
    im.paste(BLUE, (0, 0, 50, 50))
    im.save(path, format=fmt)
    return path


def _near(pixel, colour, tol=40):
    return all(abs(a - b) <= tol for a, b in zip(pixel[:3], colour))


class SurfaceTests(unittest.TestCase):
    def _schema(self):
        return next(t for t in C.DESKTOP_TOOLS if t["name"] == "edit_image")

    def test_in_the_desktop_group_beside_view_image_and_not_parallel_safe(self):
        names = [t["name"] for t in C.DESKTOP_TOOLS]
        self.assertEqual(names.index("edit_image"), names.index("view_image") + 1)
        self.assertNotIn("edit_image", C.PARALLEL_SAFE_TOOLS)   # it writes
        for group in (C.TOOLS, C.FILE_TOOLS, C.META_TOOLS, C.EXCEL_TOOLS, C.PHYSICAL_TOOLS):
            self.assertNotIn("edit_image", [t["name"] for t in group])

    def test_schema_enum_is_the_module_tuple(self):
        schema = self._schema()["input_schema"]
        self.assertEqual(schema["required"], ["path", "operations"])
        item = schema["properties"]["operations"]["items"]
        self.assertEqual(tuple(item["properties"]["op"]["enum"]), image_edit.OPERATIONS)
        self.assertIs(image_edit.OPERATIONS, C.IMAGE_EDIT_OPERATIONS)
        # No unions anywhere (provider JSON-schema quirks): one type per field.
        for prop in item["properties"].values():
            self.assertIsInstance(prop["type"], str)

    def test_dispatch_in_both_apps_behind_the_desktop_gate(self):
        src = inspect.getsource(StreamingMixin._execute_tool)
        self.assertIn('"view_image", "edit_image"):', src)
        self.assertIn('if block.name == "edit_image":', src)
        self.assertIn("return self.do_edit_image(inp)", src)
        selfbot = open(os.path.join(os.path.dirname(__file__), "..", "SelfBot.py"),
                       encoding="utf-8").read()
        self.assertIn('"view_image", "edit_image"):', selfbot)
        self.assertIn("return self.do_edit_image(inp)", selfbot)


@unittest.skipIf(Image is None, "Pillow not installed")
class OperationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = self.tmp.name
        self.src = _marked(os.path.join(self.dir, "wide.png"))

    def tearDown(self):
        self.tmp.cleanup()

    def _edit(self, ops, **kw):
        return image_edit.edit_file(self.src, ops, **kw)

    def test_rotate_90_is_clockwise_and_turns_the_canvas(self):
        done = self._edit([{"op": "rotate", "degrees": 90}])
        with Image.open(done["path"]) as out:
            self.assertEqual(out.size, (200, 400))
            self.assertTrue(_near(out.getpixel((190, 10)), BLUE))   # top-left -> top-right
            self.assertTrue(_near(out.getpixel((10, 10)), RED))

    def test_rotate_minus_90_and_270_are_anticlockwise(self):
        for degrees in (-90, 270):
            done = self._edit([{"op": "rotate", "degrees": degrees}])
            with Image.open(done["path"]) as out:
                self.assertEqual(out.size, (200, 400))
                self.assertTrue(_near(out.getpixel((10, 390)), BLUE))  # -> bottom-left

    def test_rotate_other_angle_grows_the_canvas(self):
        done = self._edit([{"op": "rotate", "degrees": 30}])
        w, h = done["size"]
        self.assertGreater(w, 400)
        self.assertGreater(h, 200)

    def test_rotate_full_turn_does_nothing(self):
        done = self._edit([{"op": "rotate", "degrees": 360}])
        self.assertEqual(done["size"], (400, 200))
        self.assertIn("nothing to do", done["notes"][0])

    def test_flip(self):
        done = self._edit([{"op": "flip", "direction": "horizontal"}])
        with Image.open(done["path"]) as out:
            self.assertTrue(_near(out.getpixel((390, 10)), BLUE))
        done = self._edit([{"op": "flip", "direction": "vertical"}])
        with Image.open(done["path"]) as out:
            self.assertTrue(_near(out.getpixel((10, 190)), BLUE))

    def test_crop_and_a_crop_outside_writes_nothing(self):
        done = self._edit([{"op": "crop", "left": 0, "top": 0, "right": 50, "bottom": 50}])
        with Image.open(done["path"]) as out:
            self.assertEqual(out.size, (50, 50))
            self.assertTrue(_near(out.getpixel((25, 25)), BLUE))
        before = sorted(os.listdir(self.dir))
        with self.assertRaises(image_edit.EditError) as cm:
            self._edit([{"op": "crop", "left": 0, "top": 0, "right": 500, "bottom": 10}])
        self.assertIn("400x200", str(cm.exception))
        self.assertEqual(sorted(os.listdir(self.dir)), before)

    def test_crop_numbers_follow_the_previous_step(self):
        # After a 90-degree turn the image is 200x400: a crop 300 high fits.
        done = self._edit([{"op": "rotate", "degrees": 90},
                           {"op": "crop", "left": 0, "top": 0, "right": 200, "bottom": 300}])
        self.assertEqual(done["size"], (200, 300))

    def test_resize_keeps_proportions_with_one_side(self):
        self.assertEqual(self._edit([{"op": "resize", "width": 100}])["size"], (100, 50))
        self.assertEqual(self._edit([{"op": "resize", "height": 100}])["size"], (200, 100))
        self.assertEqual(self._edit([{"op": "resize", "width": 30, "height": 70}])["size"],
                         (30, 70))

    def test_enhancements_grayscale_blur_autocontrast_run(self):
        done = self._edit([{"op": "brightness", "factor": 1.5}, {"op": "contrast", "factor": 0.8},
                           {"op": "saturation", "factor": 0}, {"op": "sharpness", "factor": 2},
                           {"op": "blur", "radius": 2}, {"op": "auto_contrast"},
                           {"op": "grayscale"}])
        self.assertEqual(len(done["notes"]), 7)
        with Image.open(done["path"]) as out:
            self.assertEqual(out.mode, "L")

    def test_transparent_image_keeps_alpha_through_enhance(self):
        src = os.path.join(self.dir, "alpha.png")
        Image.new("RGBA", (40, 40), (10, 200, 10, 0)).save(src)
        done = image_edit.edit_file(src, [{"op": "brightness", "factor": 1.2},
                                          {"op": "rotate", "degrees": 45}])
        with Image.open(done["path"]) as out:
            self.assertEqual(out.mode, "RGBA")
            self.assertEqual(out.getpixel((0, 0))[3], 0)


class ParseTests(unittest.TestCase):
    def test_bad_steps_are_sentences(self):
        cases = [
            ([], "non-empty"),
            ("rotate", "non-empty"),
            ([{"op": "spin"}], "unknown op"),
            ([{"op": "rotate"}], "'degrees' is required"),
            ([{"op": "rotate", "degrees": "a lot"}], "must be a number"),
            ([{"op": "flip", "direction": "sideways"}], "direction"),
            ([{"op": "crop", "left": 10, "top": 0, "right": 5, "bottom": 9}], "left < right"),
            ([{"op": "crop", "left": 0.5, "top": 0, "right": 5, "bottom": 9}], "whole number"),
            ([{"op": "resize"}], "give 'width'"),
            ([{"op": "resize", "width": 0}], "1 to"),
            ([{"op": "brightness", "factor": 11}], "0 to 10"),
            ([{"op": "blur", "radius": 0}], "0.1 to 100"),
            ([{"op": "grayscale"}] * (image_edit.MAX_OPERATIONS + 1), "at most"),
            (["rotate"], "must be an object"),
        ]
        for ops, words in cases:
            with self.subTest(ops=str(ops)[:60]):
                with self.assertRaises(image_edit.EditError) as cm:
                    image_edit.parse_operations(ops)
                self.assertIn(words, str(cm.exception))

    def test_op_names_are_case_insensitive(self):
        self.assertEqual(image_edit.parse_operations([{"op": "GrayScale"}]), [{"op": "grayscale"}])


@unittest.skipIf(Image is None, "Pillow not installed")
class SavingTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = self.tmp.name
        self.src = _marked(os.path.join(self.dir, "photo.png"))
        with open(self.src, "rb") as fh:
            self.original = fh.read()

    def tearDown(self):
        self.tmp.cleanup()

    def _source_unchanged(self):
        with open(self.src, "rb") as fh:
            self.assertEqual(fh.read(), self.original)

    def test_default_name_is_beside_the_source_and_numbered(self):
        ops = [{"op": "grayscale"}]
        first = image_edit.edit_file(self.src, ops)
        second = image_edit.edit_file(self.src, ops)
        self.assertEqual(os.path.basename(first["path"]), "photo_edited.png")
        self.assertEqual(os.path.basename(second["path"]), "photo_edited_2.png")
        self.assertFalse(first["replaced"])
        self._source_unchanged()

    def test_taken_save_path_refused_unless_overwrite(self):
        target = os.path.join(self.dir, "taken.png")
        _marked(target, size=(10, 10))
        with self.assertRaises(image_edit.EditError) as cm:
            image_edit.edit_file(self.src, [{"op": "grayscale"}], save_path=target)
        self.assertIn("already exists", str(cm.exception))
        done = image_edit.edit_file(self.src, [{"op": "grayscale"}], save_path=target,
                                    overwrite=True)
        self.assertTrue(done["replaced"])
        with Image.open(target) as out:
            self.assertEqual(out.size, (400, 200))

    def test_overwrite_without_save_path_replaces_the_source_and_leaves_no_temp(self):
        done = image_edit.edit_file(self.src, [{"op": "rotate", "degrees": 90}], overwrite=True)
        self.assertEqual(os.path.normcase(done["path"]), os.path.normcase(os.path.abspath(self.src)))
        with Image.open(self.src) as out:
            self.assertEqual(out.size, (200, 400))
        self.assertEqual(sorted(os.listdir(self.dir)), ["photo.png"])

    def test_save_path_extension_decides_the_format_and_none_means_the_sources(self):
        done = image_edit.edit_file(self.src, [{"op": "grayscale"}],
                                    save_path=os.path.join(self.dir, "out.jpg"))
        self.assertEqual(done["format"], "JPEG")
        done = image_edit.edit_file(self.src, [{"op": "grayscale"}],
                                    save_path=os.path.join(self.dir, "bare"))
        self.assertTrue(done["path"].endswith("bare.png"))
        with self.assertRaises(image_edit.EditError):
            image_edit.edit_file(self.src, [{"op": "grayscale"}],
                                 save_path=os.path.join(self.dir, "out.xyz"))
        with self.assertRaises(image_edit.EditError):
            image_edit.edit_file(self.src, [{"op": "grayscale"}],
                                 save_path=os.path.join(self.dir, "no_such_dir", "x.png"))

    def test_transparent_to_jpeg_lies_on_white(self):
        src = os.path.join(self.dir, "clear.png")
        Image.new("RGBA", (20, 20), (0, 0, 0, 0)).save(src)
        done = image_edit.edit_file(src, [{"op": "flip", "direction": "vertical"}],
                                    save_path=os.path.join(self.dir, "clear.jpg"))
        with Image.open(done["path"]) as out:
            self.assertTrue(_near(out.getpixel((10, 10)), (255, 255, 255), tol=5))

    def _phone_photo(self, name="phone.jpg"):
        from PIL import ImageCms
        src = os.path.join(self.dir, name)
        im = Image.new("RGB", (400, 200), RED)
        im.paste(BLUE, (0, 0, 50, 50))
        exif = Image.Exif()
        exif[0x0112] = 6            # "rotate 90 CW to display"
        exif[0x010F] = "TestCam"    # Make
        sub = exif.get_ifd(0x8769)
        sub[0x9003] = "2026:12:11 09:00:00"   # DateTimeOriginal
        sub[0xA002], sub[0xA003] = 400, 200   # PixelXDimension / PixelYDimension
        icc = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes()
        im.save(src, format="JPEG", exif=exif.tobytes(), icc_profile=icc)
        return src, icc

    def test_exif_orientation_applied_and_the_rest_kept(self):
        src, icc = self._phone_photo()
        done = image_edit.edit_file(src, [{"op": "crop", "left": 0, "top": 0,
                                           "right": 100, "bottom": 100}])
        self.assertEqual(done["size"], (100, 100))
        self.assertIn("EXIF orientation", done["notes"][0])
        with Image.open(done["path"]) as out:
            exif = out.getexif()
            self.assertIn(exif.get(0x0112, 1), (None, 1))       # not turned twice
            self.assertEqual(exif.get(0x010F), "TestCam")
            sub = exif.get_ifd(0x8769)
            self.assertEqual(sub.get(0x9003), "2026:12:11 09:00:00")
            self.assertNotIn(0xA002, sub)                       # stale after the crop
            self.assertNotIn(0xA003, sub)
            self.assertEqual(out.info.get("icc_profile"), icc)  # the colours stay right

    def test_a_grey_result_drops_the_colour_profile_and_bmp_drops_all(self):
        src, _ = self._phone_photo()
        done = image_edit.edit_file(src, [{"op": "grayscale"}])
        with Image.open(done["path"]) as out:
            self.assertEqual(out.mode, "L")
            self.assertNotIn("icc_profile", out.info)
            self.assertEqual(out.getexif().get(0x010F), "TestCam")
        done = image_edit.edit_file(src, [{"op": "flip", "direction": "vertical"}],
                                    save_path=os.path.join(self.dir, "flat.bmp"))
        with Image.open(done["path"]) as out:
            self.assertEqual(out.size, (200, 400))

    def test_no_exif_no_profile_is_fine(self):
        done = image_edit.edit_file(self.src, [{"op": "grayscale"}])
        with Image.open(done["path"]) as out:
            self.assertEqual(len(out.getexif()), 0)

    def test_multi_frame_refused(self):
        src = os.path.join(self.dir, "anim.gif")
        # Distinct colours: Pillow merges identical frames into one.
        frames = [Image.new("RGB", (10, 10), c) for c in (RED, BLUE, (0, 200, 0))]
        frames[0].save(src, save_all=True, append_images=frames[1:])
        with self.assertRaises(image_edit.EditError) as cm:
            image_edit.edit_file(src, [{"op": "grayscale"}])
        self.assertIn("3 frames", str(cm.exception))

    def test_missing_folder_and_unreadable(self):
        for path, words in ((os.path.join(self.dir, "no.png"), "not found"),
                            (self.dir, "is a folder"), ("", "no path")):
            with self.assertRaises(image_edit.EditError) as cm:
                image_edit.edit_file(path, [{"op": "grayscale"}])
            self.assertIn(words, str(cm.exception))
        bad = os.path.join(self.dir, "bad.png")
        with open(bad, "w") as fh:
            fh.write("not an image")
        with self.assertRaises(image_edit.EditError) as cm:
            image_edit.edit_file(bad, [{"op": "grayscale"}])
        self.assertIn("could not read", str(cm.exception))


@unittest.skipIf(Image is None, "Pillow not installed")
class ToolTests(unittest.TestCase):
    """DesktopMixin.do_edit_image: the result as view_image returns a file."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.src = _marked(os.path.join(self.tmp.name, "wide.png"))

    def tearDown(self):
        self.tmp.cleanup()

    def test_result_is_a_file_image_with_the_marker_first(self):
        result = _host().do_edit_image({"path": self.src,
                                        "operations": [{"op": "rotate", "degrees": 90}]})
        self.assertIsInstance(result, list)
        text = result[0]["text"]
        self.assertTrue(text.startswith(FILE_IMAGE_MARKER))
        self.assertEqual(is_camera_result(result), "file")
        self.assertIn("200x400", text)
        self.assertIn("from a 400x200 source", text)
        self.assertIn("source file is unchanged", text)
        # The translators read a SCREENSHOT's size with this very regex.
        self.assertIsNone(_SCREENSHOT_DIMS_RE.search(text))
        self.assertIsNone(re.search(r"\(\d+x\d+", text))
        self.assertEqual(result[1]["type"], "image")

    def test_error_is_a_sentence_and_says_nothing_written(self):
        result = _host().do_edit_image({"path": self.src, "operations": [{"op": "spin"}]})
        self.assertTrue(result.startswith("edit_image error:"))
        self.assertIn("Nothing was written", result)
        self.assertIn("edit_image error:", _host().do_edit_image("not a dict"))

    def test_coordinate_state_untouched(self):
        host = _host()
        sentinel = object()
        attrs = ("_screenshot_scale", "_screenshot_offset", "_screenshot_dims",
                 "_display_states", "_display_full_states", "_display_images",
                 "_display_full_images", "_last_screenshot_bytes")
        for a in attrs:
            setattr(host, a, sentinel)
        host.do_edit_image({"path": self.src, "operations": [{"op": "grayscale"}]})
        for a in attrs:
            self.assertIs(getattr(host, a), sentinel, a)

    def test_desktop_gate(self):
        class _Flag:
            def get(self):
                return False

        class _Block:
            name = "edit_image"
            input = {"path": "x", "operations": [{"op": "grayscale"}]}

        host = object.__new__(type("H", (StreamingMixin, DesktopMixin), {}))
        host.desktop_enabled = _Flag()
        host._blocked_tools = set()
        result = host._execute_tool(_Block())
        self.assertIn("Desktop checkbox", result)


if __name__ == "__main__":
    unittest.main()

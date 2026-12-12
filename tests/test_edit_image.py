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
    from PIL import Image, features
except ImportError:          # pragma: no cover - the venv has Pillow
    Image = features = None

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
        with open(os.path.join(os.path.dirname(__file__), "..", "SelfBot.py"),
                  encoding="utf-8") as fh:
            selfbot = fh.read()
        self.assertIn('"view_image", "edit_image"):', selfbot)
        self.assertIn("return self.do_edit_image(inp)", selfbot)

    def test_rotate_description_says_what_the_corners_are(self):
        # 2026-12-12: it read "corners transparent, or white in a JPEG", and an
        # opaque picture's corners are white in every format (CornerTests).
        item = self._schema()["input_schema"]["properties"]["operations"]["items"]
        text = item["properties"]["degrees"]["description"]
        self.assertNotIn("corners transparent, or white in a JPEG", text)
        self.assertIn("white for an opaque picture", text)
        self.assertIn("alpha channel", text)
        self.assertIn("TIFF or GIF", text)      # a GIF result holds them too, since that day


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


@unittest.skipIf(Image is None, "Pillow not installed")
class CornerTests(unittest.TestCase):
    """The new corners of a rotation off the right angles (2026-12-12). Two
    faults were found by measuring them: a CMYK picture's came out BLACK (the
    fill was RGB's white, which is full ink in CMYK), and the schema said
    "corners transparent, or white in a JPEG" where an opaque picture's are
    white in every format. Pinned here: what the corner of the SAVED file is."""

    TURN = [{"op": "rotate", "degrees": 30}]

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = self.tmp.name

    def tearDown(self):
        self.tmp.cleanup()

    def _source(self, name, im, **kw):
        path = os.path.join(self.dir, name)
        im.save(path, **kw)
        return path

    def _corner(self, src, target=""):
        """Rotate `src` by 30 degrees (into `target` when given) and say what
        the result's top-left corner is: (mode, "white" / "transparent" / the
        pixel as RGBA)."""
        done = image_edit.edit_file(
            src, self.TURN, save_path=os.path.join(self.dir, target) if target else "")
        with Image.open(done["path"]) as out:
            mode = out.mode
            r, g, b, a = out.convert("RGBA").getpixel((0, 0))
        if a == 0:
            return mode, "transparent"
        return mode, "white" if min(r, g, b) >= 245 else (r, g, b, a)

    def test_cmyk_corners_are_white_not_black(self):
        ink = (0, 255, 255, 0)                              # red, counted in ink
        steps = image_edit.parse_operations(self.TURN)
        out, _ = image_edit.apply_operations(Image.new("CMYK", (200, 100), ink), steps)
        self.assertEqual(out.mode, "CMYK")
        self.assertEqual(out.getpixel((0, 0)), (0, 0, 0, 0))    # no ink: white paper
        self.assertEqual(out.getpixel((out.size[0] // 2, out.size[1] // 2)), ink)
        tif = self._source("print.tif", Image.new("CMYK", (200, 100), ink))
        jpg = self._source("print.jpg", Image.new("CMYK", (200, 100), ink))
        self.assertEqual(self._corner(tif), ("CMYK", "white"))
        with Image.open(os.path.join(self.dir, "print_edited.tif")) as kept:
            self.assertEqual(kept.getpixel((0, 0)), (0, 0, 0, 0))   # exact: no compression
        self.assertEqual(self._corner(jpg), ("CMYK", "white"))
        self.assertEqual(self._corner(jpg, "print.png"), ("RGB", "white"))

    def test_lab_and_ycbcr_corners_are_white_in_their_own_colour_model(self):
        # 2026-12-12: RGB's white is orange in LAB and pink in YCbCr; both
        # models' white is full lightness with the two colour axes at rest.
        steps = image_edit.parse_operations(self.TURN)
        for mode in ("LAB", "YCbCr"):
            with self.subTest(mode=mode):
                out, _ = image_edit.apply_operations(
                    Image.new(mode, (200, 100), (80, 128, 128)), steps)
                self.assertEqual(out.mode, mode)
                self.assertEqual(out.getpixel((0, 0)), (255, 128, 128))
                self.assertTrue(_near(out.convert("RGB").getpixel((0, 0)), (255, 255, 255), tol=3))

    def test_a_lab_tiff_gets_white_corners(self):
        src = self._source("lab.tif", Image.new("LAB", (200, 100), (80, 128, 128)))
        done = image_edit.edit_file(src, self.TURN)
        with Image.open(done["path"]) as out:
            self.assertEqual(out.mode, "LAB")
            self.assertTrue(_near(out.convert("RGB").getpixel((0, 0)), (255, 255, 255), tol=3))

    def test_a_ycbcr_tiff_gets_white_corners_where_pillow_reads_one(self):
        src = self._source("ycc.tif", Image.new("YCbCr", (200, 100), (80, 128, 128)))
        try:
            with Image.open(src) as probe:
                probe.load()
                mode = probe.mode
        except OSError as e:
            self.skipTest(f"this Pillow does not read back a YCbCr TIFF it wrote ({e})")
        if mode != "YCbCr":
            self.skipTest(f"this Pillow opens a YCbCr TIFF as {mode}")
        done = image_edit.edit_file(src, self.TURN)
        with Image.open(done["path"]) as out:
            self.assertTrue(_near(out.convert("RGB").getpixel((0, 0)), (255, 255, 255), tol=3))

    def test_an_opaque_picture_gets_white_corners_in_every_format(self):
        rgb = Image.new("RGB", (200, 100), RED)
        cases = [("photo.png", rgb), ("photo.jpg", rgb), ("photo.bmp", rgb), ("photo.tif", rgb),
                 ("grey.png", Image.new("L", (200, 100), 80)),
                 ("bit.png", Image.new("1", (200, 100), 0))]
        if features.check("webp"):
            cases.append(("photo.webp", rgb))
        for name, im in cases:
            with self.subTest(name=name):
                self.assertEqual(self._corner(self._source(name, im))[1], "white")
        # What the old wording got wrong: a photo saved as PNG is not transparent there.
        self.assertEqual(self._corner(os.path.join(self.dir, "photo.jpg"), "photo_as.png"),
                         ("RGB", "white"))

    def test_an_alpha_channel_gets_transparent_corners_where_the_format_holds_them(self):
        clear = Image.new("RGBA", (200, 100), RED + (255,))
        src = self._source("logo.png", clear)
        self.assertEqual(self._corner(src), ("RGBA", "transparent"))
        self.assertEqual(self._corner(self._source("logo.tif", clear)), ("RGBA", "transparent"))
        grey = self._source("greya.png", Image.new("LA", (200, 100), (80, 255)))
        self.assertEqual(self._corner(grey), ("LA", "transparent"))
        if features.check("webp"):
            self.assertEqual(self._corner(src, "logo.webp"), ("RGBA", "transparent"))
        # A GIF holds them in its one clear palette entry (GifTransparencyTests).
        self.assertEqual(self._corner(src, "logo.gif"), ("P", "transparent"))
        # JPEG and BMP hold no such corners: they come out white.
        for target in ("flat.jpg", "flat.bmp"):
            with self.subTest(target=target):
                self.assertEqual(self._corner(src, target)[1], "white")

    def test_a_palette_picture_may_get_transparent_corners(self):
        # Rotated while it is still a palette image it becomes RGBA, so its
        # corners are transparent, as PNG and as GIF...
        pal = Image.new("RGB", (200, 100), RED).quantize(8)
        png = self._source("art.png", pal)
        self.assertEqual(self._corner(png), ("RGBA", "transparent"))
        self.assertEqual(self._corner(self._source("art.gif", pal)), ("P", "transparent"))
        # ...and a step that made it RGB first leaves the corners white: the
        # schema's "may".
        done = image_edit.edit_file(png, [{"op": "resize", "width": 100}] + self.TURN)
        with Image.open(done["path"]) as out:
            self.assertEqual(out.mode, "RGB")
            self.assertTrue(_near(out.getpixel((0, 0)), (255, 255, 255), tol=5))


@unittest.skipIf(Image is None, "Pillow not installed")
class GifTransparencyTests(unittest.TestCase):
    """A result saved as GIF keeps its transparency (2026-12-12). It went
    through a bare quantize(), which drops the alpha: a GIF with a transparent
    colour came back solid after any step that had made it RGBA (a turn off
    the right angles, a resize, an enhancement, text), and so did a PNG with
    an alpha channel saved as .gif. Now one palette entry, appended after the
    picture's own colours, is the clear one, for every pixel less than half
    opaque."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = self.tmp.name
        # Red, its bottom-right 50x40 pixels in the GIF's transparent colour.
        im = Image.new("RGB", (200, 100), RED)
        im.paste(BLUE, (150, 60, 200, 100))
        im = im.quantize(8)
        self.src = os.path.join(self.dir, "logo.gif")
        im.save(self.src, transparency=im.getpixel((190, 90)))

    def tearDown(self):
        self.tmp.cleanup()

    @staticmethod
    def _clear(path):
        """How many of the file's pixels are fully transparent."""
        with Image.open(path) as im:
            return im.convert("RGBA").getchannel("A").tobytes().count(0)

    def _png(self, name, size, blocks):
        """A red RGBA PNG with the given (box, colour) blocks pasted in."""
        im = Image.new("RGBA", size, RED + (255,))
        for box, colour in blocks:
            im.paste(colour, box)
        path = os.path.join(self.dir, name)
        im.save(path)
        return path

    def test_steps_that_make_it_rgba_keep_every_clear_pixel(self):
        self.assertEqual(self._clear(self.src), 2000)
        for name, ops in (("brightness", [{"op": "brightness", "factor": 1.2}]),
                          ("text", [{"op": "text", "text": "Hi", "position": "top-left"}])):
            with self.subTest(step=name):
                done = image_edit.edit_file(self.src, ops)
                self.assertEqual(done["format"], "GIF")
                self.assertEqual(self._clear(done["path"]), 2000)

    def test_a_resize_and_a_turn_keep_the_clear_patch(self):
        done = image_edit.edit_file(self.src, [{"op": "resize", "width": 100}])
        self.assertTrue(450 <= self._clear(done["path"]) <= 550, self._clear(done["path"]))
        done = image_edit.edit_file(self.src, [{"op": "rotate", "degrees": 30}])
        with Image.open(done["path"]) as out:
            rgba = out.convert("RGBA")
            self.assertEqual(rgba.getpixel((0, 0))[3], 0)          # a new corner
            self.assertEqual(rgba.getpixel((162, 157))[3], 0)      # the patch's middle, turned
            self.assertTrue(_near(rgba.getpixel((112, 94)), RED, tol=5))   # the picture
        # The four corners (about 22,100 pixels) and the patch (about 2,000).
        self.assertTrue(23500 <= self._clear(done["path"]) <= 25000, self._clear(done["path"]))

    def test_steps_that_leave_it_a_palette_picture_keep_them_as_before(self):
        for ops in ([{"op": "flip", "direction": "horizontal"}], [{"op": "rotate", "degrees": 90}],
                    [{"op": "crop", "left": 100, "top": 0, "right": 200, "bottom": 100}]):
            with self.subTest(op=ops[0]["op"]):
                self.assertEqual(self._clear(image_edit.edit_file(self.src, ops)["path"]), 2000)

    def test_a_png_with_an_alpha_channel_saved_as_gif(self):
        src = self._png("clear.png", (200, 100), [((0, 0, 40, 30), (0, 0, 0, 0))])
        done = image_edit.edit_file(src, [{"op": "flip", "direction": "horizontal"}],
                                    save_path=os.path.join(self.dir, "clear.gif"))
        self.assertEqual(self._clear(done["path"]), 1200)
        with Image.open(done["path"]) as out:
            self.assertEqual(out.convert("RGBA").getpixel((190, 10))[3], 0)   # flipped across
            self.assertEqual(out.convert("RGBA").getpixel((5, 90)), RED + (255,))

    def test_less_than_half_opaque_is_clear_and_the_rest_solid(self):
        src = self._png("soft.png", (40, 10), [((0, 0, 10, 10), BLUE + (127,)),
                                               ((10, 0, 20, 10), BLUE + (128,))])
        done = image_edit.edit_file(src, [{"op": "flip", "direction": "vertical"}],
                                    save_path=os.path.join(self.dir, "soft.gif"))
        with Image.open(done["path"]) as out:
            rgba = out.convert("RGBA")
            self.assertEqual(rgba.getpixel((5, 5))[3], 0)                  # alpha 127
            self.assertEqual(rgba.getpixel((15, 5)), BLUE + (255,))        # alpha 128
        self.assertEqual(self._clear(done["path"]), 100)

    def test_a_solid_picture_saved_as_gif_has_no_clear_entry(self):
        solid = [_marked(os.path.join(self.dir, "wide.png")),
                 self._png("solid.png", (20, 20), [])]            # an alpha channel, all solid
        for src in solid:
            with self.subTest(src=os.path.basename(src)):
                done = image_edit.edit_file(
                    src, [{"op": "brightness", "factor": 1.1}],
                    save_path=os.path.splitext(src)[0] + ".gif")
                with Image.open(done["path"]) as out:
                    self.assertNotIn("transparency", out.info)
                self.assertEqual(self._clear(done["path"]), 0)

    def test_a_large_picture_keeps_its_clear_entry_inside_the_colour_table(self):
        # Pillow's GIF writer tidies the palette of a small picture only. On a
        # large one of few colours, an index beyond the picture's own colours
        # would lie outside the file's colour table.
        src = self._png("big.png", (800, 600), [((0, 0, 200, 150), (0, 0, 0, 0))])
        done = image_edit.edit_file(src, [{"op": "flip", "direction": "vertical"}],
                                    save_path=os.path.join(self.dir, "big.gif"))
        self.assertEqual(self._clear(done["path"]), 30000)
        with open(done["path"], "rb") as fh:
            data = fh.read()
        entries = 2 ** ((data[10] & 7) + 1)             # the global colour table
        control = data.find(b"\x21\xf9\x04")            # the graphic control extension
        self.assertTrue(data[control + 3] & 1)          # it names a transparent index...
        self.assertLess(data[control + 6], entries)     # ...that is in the table


@unittest.skipIf(Image is None, "Pillow not installed")
class OnWhiteTests(unittest.TestCase):
    """A picture with clear pixels, saved in a format that has no transparency,
    lies on white (2026-12-12). A JPEG did so only for a picture with an alpha
    channel or a palette; a BMP never did, and showed the colour that lay
    under the clear pixels. Both now do it for every way a picture can be
    clear: an alpha channel, or a transparent colour (palette, grey, RGB)."""

    BLOCK = (160, 70, 200, 100)             # bottom-right, 40 x 30

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = self.tmp.name

    def tearDown(self):
        self.tmp.cleanup()

    def _clear_pictures(self):
        """(label, path): five PNGs, each with the block clear in its own way."""
        rgba = Image.new("RGBA", (200, 100), RED + (255,))
        rgba.paste((0, 0, 255, 0), self.BLOCK)
        pal = Image.new("RGB", (200, 100), RED)
        pal.paste(BLUE, self.BLOCK)
        pal = pal.quantize(8)
        grey = Image.new("L", (200, 100), 80)
        grey.paste(30, self.BLOCK)
        keyed = Image.new("RGB", (200, 100), RED)
        keyed.paste(BLUE, self.BLOCK)
        made = [("an alpha channel", rgba, {}),
                ("grey with alpha", rgba.convert("LA"), {}),
                ("a palette colour", pal, {"transparency": pal.getpixel((180, 90))}),
                ("a grey level", grey, {"transparency": 30}),
                ("an RGB colour", keyed, {"transparency": BLUE})]
        out = []
        for n, (label, im, how) in enumerate(made):
            path = os.path.join(self.dir, f"clear{n}.png")
            im.save(path, **how)
            out.append((label, path))
        return out

    def test_clear_pixels_lie_on_white_in_a_bmp_and_in_a_jpeg(self):
        for label, src in self._clear_pictures():
            for ext in ("bmp", "jpg"):
                with self.subTest(clear_by=label, saved_as=ext):
                    done = image_edit.edit_file(
                        src, [{"op": "flip", "direction": "horizontal"}],
                        save_path=os.path.splitext(src)[0] + "." + ext)
                    with Image.open(done["path"]) as out:
                        rgb = out.convert("RGB")
                    # The block, flipped across to the bottom-left: white...
                    self.assertTrue(_near(rgb.getpixel((20, 85)), (255, 255, 255), tol=12),
                                    rgb.getpixel((20, 85)))
                    # ...and the picture itself is not.
                    self.assertFalse(_near(rgb.getpixel((180, 20)), (255, 255, 255), tol=60))

    def test_a_solid_picture_is_saved_as_it_always_was(self):
        solid = {"pal": Image.new("RGB", (40, 20), RED).quantize(8),
                 "grey": Image.new("L", (40, 20), 80), "rgb": Image.new("RGB", (40, 20), RED)}
        for (name, im), ext, mode in ((("pal", solid["pal"]), "bmp", "P"),
                                      (("grey", solid["grey"]), "bmp", "L"),
                                      (("grey", solid["grey"]), "jpg", "L"),
                                      (("rgb", solid["rgb"]), "bmp", "RGB")):
            with self.subTest(picture=name, saved_as=ext):
                src = os.path.join(self.dir, f"{name}.png")
                im.save(src)
                done = image_edit.edit_file(src, [{"op": "flip", "direction": "vertical"}],
                                            save_path=os.path.join(self.dir, f"{name}_out.{ext}"))
                with Image.open(done["path"]) as out:
                    self.assertEqual(out.mode, mode)


@unittest.skipIf(Image is None, "Pillow not installed")
class DeepGreyTests(unittest.TestCase):
    """16- and 32-bit grey pictures turn by any angle (2026-12-12). Off the
    right angles they were refused with Pillow's own sentence, the fill being
    an RGB triple. A fill that fits is not enough for 16 bits: Pillow's
    bicubic turn garbles such pixels (20000 came back 65322), so a 32-bit
    copy is turned and brought back."""

    def setUp(self):
        # A grey TIFF is MAPPED by Pillow, which on Windows keeps the file
        # locked while a failing test's traceback holds the image: without
        # this a failure here would add a clean-up error of its own.
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.dir = self.tmp.name

    def tearDown(self):
        self.tmp.cleanup()

    def _deep(self, name, mode, times=1, light=None, dot=False):
        """A grey picture of 20000 (0.25 as a float) with a lighter 50x50
        square top-left: 60000 (0.75), or `light`; a 2x2 `dot` in its place
        if asked. `times` multiplies both values, which takes a 32-bit
        picture BEYOND its kind's white. Built in a 32-bit mode and converted:
        paste() of a number into a 16-bit picture writes another number."""
        base, lighter = (0.25, 0.75) if mode == "F" else (20000, 60000)
        if light is not None:
            lighter = light
        im = Image.new("F" if mode == "F" else "I", (200, 100), base * times)
        im.paste(lighter * times, (10, 10, 12, 12) if dot else (0, 0, 50, 50))
        if mode not in ("F", "I"):
            im = im.convert(mode)
        path = os.path.join(self.dir, name)
        im.save(path)
        return path

    def _turned(self, src):
        done = image_edit.edit_file(src, [{"op": "rotate", "degrees": 30}])
        with Image.open(done["path"]) as out:
            return out.mode, out.size, out.getpixel((112, 94)), out.getpixel((0, 0))

    def test_a_16_bit_picture_turns_with_its_pixels_right_and_white_corners(self):
        for name, mode in (("scan.png", "I;16"), ("scan.tif", "I;16"), ("scan_be.tif", "I;16B")):
            with self.subTest(name=name):
                src = self._deep(name, mode)
                with Image.open(src) as opened:
                    self.assertEqual(opened.mode, mode)
                # The middle of the picture, to the digit; the corner, 16-bit white.
                self.assertEqual(self._turned(src), (mode, (224, 188), 20000, 65535))

    def test_a_32_bit_picture_turns_and_its_corners_take_the_white_of_its_kind(self):
        # 65535 for whole numbers, 1.0 for fractions (the user's word,
        # 2026-12-12). Until then: the lightest value the picture held.
        for name, mode, middle, white in (("depth.tif", "I", 20000, 65535),
                                          ("field.tif", "F", 0.25, 1.0)):
            with self.subTest(name=name):
                src = self._deep(name, mode)
                self.assertEqual(self._turned(src), (mode, (224, 188), middle, white))

    def test_a_right_angle_is_the_exact_transpose_it_was(self):
        for name, mode, value in (("scan.png", "I;16", 60000), ("field.tif", "F", 0.75)):
            with self.subTest(name=name):
                done = image_edit.edit_file(self._deep(name, mode),
                                            [{"op": "rotate", "degrees": 90}])
                with Image.open(done["path"]) as out:
                    self.assertEqual((out.mode, out.size), (mode, (100, 200)))
                    self.assertEqual(out.getpixel((90, 10)), value)   # the square, top-right

    # --- the steps and formats that need 8 bits (2026-12-12, later) -----------
    # Pillow CLIPS a deep grey picture on its way to 8 bits: every value over
    # 255 becomes white. Each of these turned the picture white (black, for a
    # float under 1); the picture is now SCALED, its white becoming 255.

    @staticmethod
    def _values(path):
        """(mode, the flat middle, the lighter square's place) of a saved file,
        the two values as 8-bit grey unless the file is deep grey itself."""
        with Image.open(path) as out:
            w, h = out.size
            deep = out.mode in ("L", "I", "F") or out.mode.startswith("I;16")
            grey = out if deep else out.convert("L")
            return out.mode, grey.getpixel((w // 2, h // 2)), grey.getpixel((10, 10))

    def test_a_step_that_needs_8_bits_scales_the_picture_and_says_so(self):
        # The same numbers look the same in 16 and in 32 bits; a quarter and
        # three quarters of a float picture's white are 63 and 191.
        pictures = (("scan.png", "I;16", 77, 233), ("scan_be.tif", "I;16B", 77, 233),
                    ("depth.tif", "I", 77, 233), ("field.tif", "F", 63, 191))
        steps = ({"op": "brightness", "factor": 1}, {"op": "contrast", "factor": 1},
                 {"op": "sharpness", "factor": 1}, {"op": "blur", "radius": 0.5},
                 {"op": "text", "text": "x", "position": "bottom-right"})
        for name, mode, middle, square in pictures:
            src = self._deep(name, mode)
            for step in steps:
                with self.subTest(picture=name, step=step["op"]):
                    done = image_edit.edit_file(src, [step])
                    got = self._values(done["path"])
                    self.assertEqual(got[0], "L")
                    self.assertAlmostEqual(got[1], middle, delta=1)
                    self.assertAlmostEqual(got[2], square, delta=2)
                    self.assertIn("made 8-bit", done["notes"][0])

    def test_auto_contrast_stretches_what_was_scaled(self):
        done = image_edit.edit_file(self._deep("scan.png", "I;16"), [{"op": "auto_contrast"}])
        mode, middle, square = self._values(done["path"])               # was white all over
        self.assertEqual((mode, middle), ("L", 0))
        self.assertGreaterEqual(square, 254)

    def test_grayscale_and_saturation_leave_a_grey_picture_and_its_depth_alone(self):
        src = self._deep("scan.png", "I;16")
        for step in ({"op": "grayscale"}, {"op": "saturation", "factor": 0.5}):
            with self.subTest(op=step["op"]):
                done = image_edit.edit_file(src, [step])
                self.assertEqual(self._values(done["path"]), ("I;16", 20000, 60000))
                self.assertIn("nothing to do", done["notes"][0])

    def test_a_deep_picture_saved_in_an_8_bit_format_is_scaled(self):
        flip = [{"op": "flip", "direction": "vertical"}]        # leaves the middle where it is
        src = self._deep("scan.png", "I;16")
        targets = ["scan.jpg", "scan.bmp", "scan.gif"]
        if features.check("webp"):
            targets.append("scan.webp")
        for target in targets:
            with self.subTest(target=target):
                done = image_edit.edit_file(src, flip, save_path=os.path.join(self.dir, target))
                self.assertAlmostEqual(self._values(done["path"])[1], 77, delta=3)
        done = image_edit.edit_file(self._deep("depth.tif", "I"), flip,
                                    save_path=os.path.join(self.dir, "depth.jpg"))
        self.assertAlmostEqual(self._values(done["path"])[1], 77, delta=3)

    def test_a_32_bit_whole_number_picture_is_saved_as_a_16_bit_png(self):
        # Pillow 13 refuses mode I as PNG; 12.1.1 wrote 16 bits, as here.
        done = image_edit.edit_file(self._deep("depth.tif", "I"),
                                    [{"op": "flip", "direction": "horizontal"}],
                                    save_path=os.path.join(self.dir, "depth.png"))
        with Image.open(done["path"]) as out:
            self.assertEqual((out.mode, out.getpixel((100, 50)), out.getpixel((190, 10))),
                             ("I;16", 20000, 60000))

    def test_beyond_its_kinds_white_a_32_bit_pictures_white_is_its_lightest_value(self):
        # Whole numbers over 65535 and fractions over 1 have no other white
        # (cut off at their kind's, the picture would be a white sheet). It is
        # read ONCE: a turn rings past the lightest value, and read again
        # after it, "white" would have moved and the whole picture gone darker.
        for name, mode in (("depth.tif", "I"), ("field.tif", "F")):
            with self.subTest(name=name):
                src = self._deep(name, mode, times=10)          # 200000 / 600000, 2.5 / 7.5
                done = image_edit.edit_file(src, [{"op": "rotate", "degrees": 30},
                                                  {"op": "brightness", "factor": 1}])
                with Image.open(done["path"]) as out:
                    self.assertEqual((out.mode, out.getpixel((0, 0))), ("L", 255))
                    self.assertAlmostEqual(out.getpixel((112, 94)), 85, delta=1)
                done = image_edit.edit_file(src, [{"op": "rotate", "degrees": 30}],
                                            save_path=os.path.join(self.dir, name + ".jpg"))
                with Image.open(done["path"]) as out:
                    self.assertGreaterEqual(out.getpixel((0, 0)), 250)
                    self.assertAlmostEqual(out.getpixel((112, 94)), 85, delta=3)

    # --- the three things left that day, mended later the same day -----------

    STEPS_THAT_RING = ({"op": "rotate", "degrees": 30}, {"op": "resize", "width": 300},
                       {"op": "resize", "width": 150})

    def test_a_turn_and_a_resize_keep_a_32_bit_picture_within_its_kind(self):
        # Both ring past the lightest value. A picture that REACHES its kind's
        # white would be saved lying beyond it, where the white is the
        # lightest value again and can move: the overshoot is cut off.
        for name, mode, white in (("depth.tif", "I", 65535), ("field.tif", "F", 1.0)):
            src = self._deep(name, mode, light=white)
            for step in self.STEPS_THAT_RING:
                with self.subTest(name=name, step=step):
                    done = image_edit.edit_file(src, [step])
                    with Image.open(done["path"]) as out:
                        self.assertEqual((out.mode, out.getextrema()[1]), (mode, white))

    def test_beyond_its_kind_a_turn_and_a_resize_leave_nothing_lighter_than_the_lightest(self):
        # A 32-bit file KEPT the overshoot (66512 for 60000, when every such
        # picture's white was its lightest value): read from that file, white
        # had moved.
        for name, mode, lightest in (("depth.tif", "I", 600000), ("field.tif", "F", 7.5)):
            src = self._deep(name, mode, times=10)
            for step in self.STEPS_THAT_RING:
                with self.subTest(name=name, step=step):
                    done = image_edit.edit_file(src, [step])
                    with Image.open(done["path"]) as out:
                        self.assertEqual((out.mode, out.getextrema()[1]), (mode, lightest))

    def _two_ways(self, src, steps, at):
        """The grey at `at` after `steps` and a step that needs 8 bits in ONE
        call, and after a SECOND call on what `steps` alone saved as TIFF."""
        look = [{"op": "brightness", "factor": 1}]
        stem = os.path.splitext(src)[0]
        one = image_edit.edit_file(src, steps + look, save_path=stem + "_one.png")
        kept = image_edit.edit_file(src, steps, save_path=stem + "_kept.tif")
        two = image_edit.edit_file(kept["path"], look, save_path=stem + "_two.png")
        with Image.open(one["path"]) as first, Image.open(two["path"]) as second:
            return first.getpixel(at), second.getpixel(at)

    CROP_THE_LIGHTER_PART_AWAY = [{"op": "crop", "left": 100, "top": 0, "right": 200,
                                   "bottom": 100}]

    def test_a_crop_a_shrink_a_turn_and_a_resize_cannot_move_a_32_bit_pictures_white(self):
        # The user's word, 2026-12-12. While the white was the lightest value
        # the FILE held, a crop that left the lightest part out made the
        # result a white sheet for whoever read it next (254 where the call
        # that cropped it gave 85), and the shrink of a small light detail
        # lightened it (184). The white of the picture's KIND cannot move.
        cases = (("crop", self.CROP_THE_LIGHTER_PART_AWAY, (50, 50)),
                 ("shrink", [{"op": "resize", "width": 50}], (40, 20)),
                 ("turn", [{"op": "rotate", "degrees": 30}], (112, 94)),
                 ("resize", [{"op": "resize", "width": 300}], (150, 75)))
        for name, mode, grey in (("depth.tif", "I", 77), ("field.tif", "F", 63)):
            for label, steps, at in cases:
                with self.subTest(picture=name, step=label):
                    src = self._deep(f"{label}_{name}", mode, dot=(label == "shrink"))
                    self.assertEqual(self._two_ways(src, steps, at), (grey, grey))

    def test_beyond_its_kind_a_crop_can_still_move_a_32_bit_pictures_white(self):
        # NOT mended, and pinned so that a change here is a decision: such a
        # picture's white is the lightest value its file holds, and with the
        # part beyond its kind cropped away the result is a picture OF its
        # kind. Nothing but the white written into the file would hold it.
        for name, mode, first, second in (("depth.tif", "I", 25, 77), ("field.tif", "F", 21, 63)):
            with self.subTest(picture=name):
                src = self._deep(name, mode, light=(200000 if mode == "I" else 3.0))
                self.assertEqual(self._two_ways(src, self.CROP_THE_LIGHTER_PART_AWAY, (50, 50)),
                                 (first, second))

    def test_the_same_numbers_look_the_same_in_16_and_in_32_bits(self):
        look = [{"op": "brightness", "factor": 1}]
        seen = [self._values(image_edit.edit_file(self._deep(name, mode), look)["path"])
                for name, mode in (("scan.png", "I;16"), ("depth.tif", "I"))]
        self.assertEqual(seen, [("L", 77, 233), ("L", 77, 233)])

    @staticmethod
    def _levels(path):
        with Image.open(path) as out:
            data = out.convert("L").tobytes()
        return len(set(data)), min(data), max(data)

    def test_small_numbers_are_dark_and_auto_contrast_stretches_them_at_full_depth(self):
        # A picture that uses a small part of its kind's range is shown dark,
        # as a 16-bit one always was. Auto contrast is the way to see it, and
        # it stretched the picture AFTER making it 8-bit: 13 grey levels of a
        # ramp of 256 values (1000 to 4060). It stretches the deep numbers.
        for name, mode in (("ramp32.tif", "I"), ("ramp16.png", "I;16"), ("ramp16be.tif", "I;16B")):
            with self.subTest(picture=name):
                ramp = Image.new("I", (256, 20))
                ramp.putdata([1000 + x * 12 for _ in range(20) for x in range(256)])
                src = os.path.join(self.dir, name)
                (ramp if mode == "I" else ramp.convert(mode)).save(src)
                dark = image_edit.edit_file(src, [{"op": "brightness", "factor": 1}],
                                            save_path=src + ".dark.png")
                self.assertEqual(self._levels(dark["path"]), (13, 3, 15))
                done = image_edit.edit_file(src, [{"op": "auto_contrast"}],
                                            save_path=src + ".auto.png")
                self.assertEqual(self._levels(done["path"]), (256, 0, 255))
                self.assertIn("made 8-bit", done["notes"][0])
        # A mask of 0 and 1 is black as it stands, and black and white after it.
        mask = Image.new("I", (40, 20), 0)
        mask.paste(1, (0, 0, 20, 20))
        src = os.path.join(self.dir, "mask.tif")
        mask.save(src)
        done = image_edit.edit_file(src, [{"op": "auto_contrast"}], save_path=src + ".png")
        self.assertEqual(self._levels(done["path"]), (2, 0, 255))

    def test_a_picture_of_32_bit_fractions_is_saved_as_a_16_bit_png_scaled(self):
        # Pillow refuses "mode F as PNG": such a picture could not be saved as
        # PNG at all. A PNG holds no fractions, so its white becomes 65535:
        # 1.0 of a picture of fractions up to 1, the lightest value of one
        # that goes beyond.
        for times, quarter, three_quarters in ((1, 16384, 49151), (10, 21845, 65535)):
            with self.subTest(times=times):
                done = image_edit.edit_file(self._deep(f"field{times}.tif", "F", times=times),
                                            [{"op": "flip", "direction": "horizontal"}],
                                            save_path=os.path.join(self.dir, f"field{times}.png"))
                with Image.open(done["path"]) as out:
                    self.assertEqual((out.mode, out.getpixel((100, 50)),
                                      out.getpixel((190, 10))),
                                     ("I;16", quarter, three_quarters))
        # Nothing above zero in it: black.
        dark = os.path.join(self.dir, "dark.tif")
        Image.new("F", (20, 10), -1.5).save(dark)
        done = image_edit.edit_file(dark, [{"op": "flip", "direction": "horizontal"}],
                                    save_path=os.path.join(self.dir, "dark.png"))
        with Image.open(done["path"]) as out:
            self.assertEqual((out.mode, out.getextrema()), ("I;16", (0, 0)))


@unittest.skipIf(Image is None, "Pillow not installed")
class ReplaceTiffTests(unittest.TestCase):
    """`overwrite` on an uncompressed grey TIFF (2026-12-12). Pillow MAPS such
    a file into memory and keeps it mapped while the opened image's NAME is
    bound, closed or not; edit_file still held that name when it moved the
    result over the source, and on Windows a mapped file cannot be replaced:
    "Access is denied"."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.dir = self.tmp.name

    def tearDown(self):
        self.tmp.cleanup()

    @staticmethod
    def _what(path):
        with Image.open(path) as im:          # a name of its own, gone at the return
            return im.mode, im.size

    def test_overwrite_replaces_an_8_bit_and_a_16_bit_grey_tiff(self):
        for name, im in (("grey8.tif", Image.new("L", (60, 40), 80)),
                         ("grey16.tif", Image.new("I", (60, 40), 20000).convert("I;16"))):
            with self.subTest(name=name):
                path = os.path.join(self.dir, name)
                im.save(path)
                done = image_edit.edit_file(path, [{"op": "rotate", "degrees": 90}],
                                            overwrite=True)
                self.assertTrue(done["replaced"])
                self.assertEqual(self._what(path), (im.mode, (40, 60)))
        self.assertEqual(sorted(os.listdir(self.dir)), ["grey16.tif", "grey8.tif"])


@unittest.skipIf(Image is None, "Pillow not installed")
class LabTests(unittest.TestCase):
    """A LAB picture beyond its corners (2026-12-12). The module asked
    `"A" in im.mode` for an alpha channel, which is true of "LAB": grayscale
    raised, an adjustment and text gave the picture an alpha channel, and a
    PNG result raised ("cannot write mode LAB as PNG")."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = self.tmp.name
        self.src = os.path.join(self.dir, "lab.tif")
        Image.new("LAB", (200, 100), (80, 128, 128)).save(self.src)

    def tearDown(self):
        self.tmp.cleanup()

    @staticmethod
    def _what(path):
        with Image.open(path) as out:
            return out.mode, out.convert("RGB").getpixel((100, 50))

    def test_grayscale_makes_it_grey(self):
        mode, grey = self._what(image_edit.edit_file(self.src, [{"op": "grayscale"}])["path"])
        self.assertEqual(mode, "L")
        self.assertTrue(_near(grey, (74, 74, 74), tol=3), grey)

    def test_an_adjustment_and_text_give_it_no_alpha_channel(self):
        for step in ({"op": "brightness", "factor": 1},
                     {"op": "text", "text": "x", "position": "bottom-right"}):
            with self.subTest(op=step["op"]):
                mode, grey = self._what(image_edit.edit_file(self.src, [step])["path"])
                self.assertEqual(mode, "RGB")
                self.assertTrue(_near(grey, (74, 74, 74), tol=3), grey)

    def test_it_can_be_saved_as_png_and_as_webp(self):
        targets = ["lab.png"] + (["lab.webp"] if features.check("webp") else [])
        for target in targets:
            with self.subTest(target=target):
                done = image_edit.edit_file(self.src, [{"op": "flip", "direction": "vertical"}],
                                            save_path=os.path.join(self.dir, target))
                mode, grey = self._what(done["path"])
                self.assertEqual(mode, "RGB")
                self.assertTrue(_near(grey, (74, 74, 74), tol=3), grey)


@unittest.skipIf(Image is None, "Pillow not installed")
class KeyedTransparencyTests(unittest.TestCase):
    """A grey or RGB PNG whose transparency is a transparent COLOUR, not an
    alpha channel (2026-12-12). A step that changes the pixels lost that
    colour (after brightness or text nothing was clear), and one that
    resamples them smeared it (a resize, a turn, a blur). The picture now
    gets a real alpha channel before such a step."""

    BLOCK = (160, 70, 200, 100)             # 1,200 pixels, bottom-right

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = self.tmp.name
        grey = Image.new("L", (200, 100), 80)
        grey.paste(30, self.BLOCK)
        grey.save(os.path.join(self.dir, "grey.png"), transparency=30)
        rgb = Image.new("RGB", (200, 100), RED)
        rgb.paste(BLUE, self.BLOCK)
        rgb.save(os.path.join(self.dir, "rgb.png"), transparency=BLUE)

    def tearDown(self):
        self.tmp.cleanup()

    def _edit(self, name, step):
        """(the result's mode, its fully clear pixels, its top-left alpha, its
        pixels less than half opaque: the clear block with its soft edge)."""
        done = image_edit.edit_file(os.path.join(self.dir, name), [step])
        with Image.open(done["path"]) as out:
            alpha = out.convert("RGBA").getchannel("A")
            data = alpha.tobytes()
            return (out.mode, data.count(0), alpha.getpixel((0, 0)),
                    sum(1 for value in data if value < 128))

    def test_a_step_that_changes_the_pixels_keeps_every_clear_pixel(self):
        for name in ("grey.png", "rgb.png"):
            for step in ({"op": "brightness", "factor": 1.2}, {"op": "auto_contrast"},
                         {"op": "text", "text": "Hi", "position": "top-left"}):
                with self.subTest(picture=name, step=step["op"]):
                    mode, clear, _, _ = self._edit(name, step)
                    self.assertIn(mode, ("LA", "RGBA"))
                    self.assertEqual(clear, 1200)

    def test_a_resize_a_turn_and_a_blur_keep_the_clear_block_whole(self):
        # With an alpha channel the block keeps its AREA, its edge going soft;
        # as a colour it shrank and left a fringe of the colour itself.
        for name in ("grey.png", "rgb.png"):
            with self.subTest(picture=name, step="resize"):
                mode, _, _, block = self._edit(name, {"op": "resize", "width": 100})
                self.assertIn(mode, ("LA", "RGBA"))
                self.assertEqual(block, 300)                            # a quarter of 1,200
            with self.subTest(picture=name, step="rotate"):
                mode, clear, corner, _ = self._edit(name, {"op": "rotate", "degrees": 30})
                self.assertEqual(corner, 0)                             # a new corner, clear too
                self.assertGreater(clear, 22100 + 1000)                 # the corners and the block
            with self.subTest(picture=name, step="blur"):
                mode, _, _, block = self._edit(name, {"op": "blur", "radius": 2})
                self.assertIn(mode, ("LA", "RGBA"))
                self.assertTrue(1150 <= block <= 1250, block)

    def test_a_step_that_leaves_the_pixels_alone_keeps_the_colour_itself(self):
        for name, mode in (("grey.png", "L"), ("rgb.png", "RGB")):
            for step in ({"op": "flip", "direction": "horizontal"},
                         {"op": "rotate", "degrees": 90}):
                with self.subTest(picture=name, step=step["op"]):
                    self.assertEqual(self._edit(name, step)[:2], (mode, 1200))

    # A TIFF and a WebP hold transparency as an alpha channel only, and Pillow's
    # GIF writer raised on an RGB picture's transparent colour. Saved with no
    # step that had given it an alpha channel, the picture came out SOLID as
    # TIFF (the RGB one as WebP too), and the RGB one could not be a GIF.

    @staticmethod
    def _clear(path):
        with Image.open(path) as out:
            return out.convert("RGBA").getchannel("A").tobytes().count(0)

    def test_saved_as_tiff_webp_or_gif_with_no_such_step_it_stays_clear(self):
        flip = [{"op": "flip", "direction": "vertical"}]
        targets = ["tif", "gif"] + (["webp"] if features.check("webp") else [])
        for name in ("grey.png", "rgb.png"):
            for ext in targets:
                with self.subTest(picture=name, saved_as=ext):
                    done = image_edit.edit_file(
                        os.path.join(self.dir, name), flip,
                        save_path=os.path.join(self.dir, f"{name}.{ext}"))
                    self.assertEqual(self._clear(done["path"]), 1200)

    def test_a_palette_pictures_clear_entry_is_an_alpha_channel_in_a_tiff(self):
        flip = [{"op": "flip", "direction": "vertical"}]
        pal = Image.new("RGB", (200, 100), RED)
        pal.paste(BLUE, self.BLOCK)
        pal = pal.quantize(8)
        src = os.path.join(self.dir, "pal.gif")
        pal.save(src, transparency=pal.getpixel((180, 90)))
        done = image_edit.edit_file(src, flip, save_path=os.path.join(self.dir, "pal.tif"))
        self.assertEqual(self._clear(done["path"]), 1200)
        # A solid one is the palette TIFF it always was.
        solid = os.path.join(self.dir, "solid.gif")
        pal.save(solid)
        done = image_edit.edit_file(solid, flip, save_path=os.path.join(self.dir, "solid.tif"))
        with Image.open(done["path"]) as out:
            mode = out.mode
        self.assertEqual(mode, "P")


@unittest.skipIf(Image is None, "Pillow not installed")
class DeepKeyTests(unittest.TestCase):
    """A 16-BIT grey PNG whose transparency is a transparent grey LEVEL
    (2026-12-12). The level is in 16-bit terms, and Pillow has no 16-bit grey
    with an alpha channel: scaled to 8 bits, the picture kept the level in its
    info, where it matched nothing. No pixel was clear after a step that needs
    8 bits, nor in a GIF or a WebP; a JPEG and a BMP showed the level's grey;
    a resize and a turn smeared the clear block. The picture now becomes 8-bit
    grey with an alpha channel wherever its pixels are changed or resampled,
    and in the 8-bit formats."""

    BLOCK = (160, 70, 200, 100)             # 1,200 pixels, bottom-right
    LEVEL = 50000

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)  # a grey TIFF: mapped
        self.dir = self.tmp.name
        im = Image.new("I", (200, 100), 20000)      # built in 32 bits: see DeepGreyTests
        im.paste(60000, (0, 0, 50, 50))
        im.paste(self.LEVEL, self.BLOCK)
        self.src = os.path.join(self.dir, "scan.png")
        im.convert("I;16").save(self.src, transparency=self.LEVEL)

    def tearDown(self):
        self.tmp.cleanup()

    def _edit(self, step, save_as=None):
        """(the result's mode, its fully clear pixels, its top-left alpha, its
        pixels less than half opaque, the step's note)."""
        save_path = os.path.join(self.dir, save_as) if save_as else ""
        done = image_edit.edit_file(self.src, [step], save_path=save_path)
        with Image.open(done["path"]) as out:
            alpha = out.convert("RGBA").getchannel("A")
            data = alpha.tobytes()
            return (out.mode, data.count(0), alpha.getpixel((0, 0)),
                    sum(1 for value in data if value < 128), done["notes"][0])

    def test_the_picture_is_16_bit_and_clear_by_its_level(self):
        with Image.open(self.src) as opened:
            self.assertEqual((opened.mode, opened.info.get("transparency")),
                             ("I;16", self.LEVEL))

    def test_a_step_that_needs_8_bits_keeps_every_clear_pixel(self):
        for step in ({"op": "brightness", "factor": 1.2}, {"op": "contrast", "factor": 1.1},
                     {"op": "sharpness", "factor": 2}, {"op": "auto_contrast"},
                     {"op": "text", "text": "Hi", "position": "top-right"}):
            with self.subTest(step=step["op"]):
                mode, clear, _, _, note = self._edit(step)
                self.assertIn(mode, ("LA", "RGBA"))
                self.assertEqual(clear, 1200)
                self.assertIn("made 8-bit", note)

    def test_a_resize_a_turn_and_a_blur_keep_the_clear_block_whole(self):
        # 16 bits have no alpha channel to resample: kept as a level, the block
        # shrank to its middle (1,000 of 1,200 pixels after a turn).
        mode, _, _, block, note = self._edit({"op": "resize", "width": 100})
        self.assertEqual((mode, block), ("LA", 300))                    # a quarter of 1,200
        self.assertIn("made 8-bit", note)
        mode, clear, corner, _, note = self._edit({"op": "rotate", "degrees": 30})
        self.assertEqual((mode, corner), ("LA", 0))                     # a new corner, clear too
        self.assertGreater(clear, 22100 + 1000)                         # the corners and the block
        self.assertIn("made 8-bit", note)
        mode, _, _, block, _ = self._edit({"op": "blur", "radius": 2})
        self.assertIn(mode, ("LA", "RGBA"))
        self.assertTrue(1150 <= block <= 1250, block)

    def test_an_8_bit_format_lays_it_on_white_or_keeps_it_clear(self):
        flip = {"op": "flip", "direction": "horizontal"}        # the block goes bottom-left
        for ext in ("jpg", "bmp"):
            with self.subTest(saved_as=ext):
                done = image_edit.edit_file(self.src, [flip],
                                            save_path=os.path.join(self.dir, "scan." + ext))
                with Image.open(done["path"]) as out:
                    grey = out.convert("L")
                self.assertGreaterEqual(grey.getpixel((20, 85)), 250)           # was 194
                self.assertAlmostEqual(grey.getpixel((100, 50)), 77, delta=3)   # 20000 of 65535
        for ext in ["gif"] + (["webp"] if features.check("webp") else []):
            with self.subTest(saved_as=ext):
                self.assertEqual(self._edit(flip, "scan." + ext)[1], 1200)

    def test_a_step_that_leaves_the_pixels_alone_keeps_16_bits_and_the_level(self):
        for step, block in (({"op": "flip", "direction": "horizontal"}, (0, 70, 40, 100)),
                            ({"op": "rotate", "degrees": 90}, (0, 160, 30, 200)),
                            ({"op": "crop", "left": 100, "top": 50, "right": 200, "bottom": 100},
                             (60, 20, 100, 50))):
            with self.subTest(step=step["op"]):
                done = image_edit.edit_file(self.src, [step])
                with Image.open(done["path"]) as out:
                    self.assertEqual((out.mode, out.info.get("transparency")),
                                     ("I;16", self.LEVEL))
                    self.assertEqual(out.crop(block).getextrema(), (self.LEVEL, self.LEVEL))

    def test_a_tiff_keeps_the_16_bits_and_has_no_place_for_the_level(self):
        # Not mended, and not a fault of the tool's: a TIFF has no transparent
        # grey level, and Pillow no 16-bit grey with an alpha channel.
        done = image_edit.edit_file(self.src, [{"op": "flip", "direction": "horizontal"}],
                                    save_path=os.path.join(self.dir, "scan.tif"))
        with Image.open(done["path"]) as out:
            self.assertEqual((out.mode, out.info.get("transparency")), ("I;16", None))
            self.assertEqual(out.getpixel((20, 85)), self.LEVEL)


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

    def test_the_preview_of_a_16_bit_picture_is_the_picture_not_a_white_sheet(self):
        # 2026-12-12: the file was right and the picture shown of it was blank:
        # the preview's conversion clipped every value over 255 to white.
        import base64
        import io
        deep = os.path.join(self.tmp.name, "scan.png")
        Image.new("I", (200, 100), 20000).convert("I;16").save(deep)
        result = _host().do_edit_image({"path": deep, "operations": [
            {"op": "rotate", "degrees": 30}]})
        shown = Image.open(io.BytesIO(base64.standard_b64decode(result[1]["source"]["data"])))
        shown.load()
        self.assertAlmostEqual(shown.convert("L").getpixel((112, 94)), 77, delta=1)
        self.assertEqual(shown.convert("L").getpixel((0, 0)), 255)
        # A step that makes it 8-bit says so, in words that are no screenshot's size.
        result = _host().do_edit_image({"path": deep, "operations": [
            {"op": "brightness", "factor": 1.1}]})
        text = result[0]["text"]
        self.assertIn("made 8-bit", text)
        self.assertIsNone(_SCREENSHOT_DIMS_RE.search(text))
        self.assertIsNone(re.search(r"\(\d+x\d+", text))

    def _preview_of(self, values, operations):
        """The preview do_edit_image returns for a 32-bit TIFF of `values`
        (the picture, its lighter square top-left), as 8-bit grey."""
        import base64
        import io
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)   # a mapped grey TIFF
        self.addCleanup(tmp.cleanup)
        deep = Image.new("I", (200, 100), values[0])
        deep.paste(values[1], (0, 0, 50, 50))
        src = os.path.join(tmp.name, "depth.tif")
        deep.save(src)
        result = _host().do_edit_image({"path": src, "operations": operations})
        shown = Image.open(io.BytesIO(base64.standard_b64decode(result[1]["source"]["data"])))
        shown.load()
        return shown.convert("L")

    def test_the_preview_of_a_turned_32_bit_picture_is_as_light_as_the_picture(self):
        # 2026-12-12: the turn rang past the picture's lightest value and the
        # file kept it, so the preview, which reads its white from the file,
        # was darker than the picture: 76 and 230 for 85 and 255. (A picture
        # beyond its kind's white, whose white is still its lightest value.)
        shown = self._preview_of((200000, 600000), [{"op": "rotate", "degrees": 30}])
        self.assertAlmostEqual(shown.getpixel((112, 94)), 85, delta=1)
        self.assertEqual(shown.getpixel((0, 0)), 255)

    def test_the_preview_of_a_crop_is_the_picture_not_a_white_sheet(self):
        # 2026-12-12, the user's word: with the lighter part cropped away the
        # preview was white throughout (254), its white being the lightest
        # value the cropped FILE held. The white of its kind does not move.
        shown = self._preview_of((20000, 60000), [
            {"op": "crop", "left": 100, "top": 0, "right": 200, "bottom": 100}])
        self.assertEqual(shown.getextrema(), (77, 77))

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


@unittest.skipIf(Image is None, "Pillow not installed")
class TextTests(unittest.TestCase):
    """The text step (2026-12-11, the same day, at the user's request)."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = self.tmp.name
        self.src = os.path.join(self.dir, "black.png")
        Image.new("RGB", (600, 400), (0, 0, 0)).save(self.src)

    def tearDown(self):
        self.tmp.cleanup()

    def _ink(self, ops, src=None):
        """(the drawn picture, the box of everything that is not black)."""
        done = image_edit.edit_file(src or self.src, ops)
        out = Image.open(done["path"])
        self.addCleanup(out.close)
        return done, out, out.convert("L").point(lambda v: 255 if v > 20 else 0).getbbox()

    def test_positions_land_in_their_part_of_the_picture(self):
        expect = {"top-left": lambda b: b[0] < 60 and b[1] < 60,
                  "top-right": lambda b: b[2] > 540 and b[1] < 60,
                  "bottom-left": lambda b: b[0] < 60 and b[3] > 340,
                  "bottom-right": lambda b: b[2] > 540 and b[3] > 340,
                  "center": lambda b: abs((b[0] + b[2]) / 2 - 300) < 6
                  and abs((b[1] + b[3]) / 2 - 200) < 6}
        for position, ok in expect.items():
            with self.subTest(position=position):
                _, _, box = self._ink([{"op": "text", "text": "Hello", "position": position,
                                        "outline": "none"}])
                self.assertTrue(ok(box), box)

    def test_margin_sets_the_distance_from_the_edge(self):
        _, _, box = self._ink([{"op": "text", "text": "Hello", "position": "top-left",
                                "margin": 100, "outline": "none"}])
        self.assertTrue(98 <= box[0] <= 104 and 98 <= box[1] <= 104, box)

    def test_x_y_is_the_top_left_of_the_visible_text(self):
        _, _, box = self._ink([{"op": "text", "text": "Hello", "x": 250, "y": 150,
                                "outline": "none"}])
        # The font's side bearing puts the ink a few pixels inside the box.
        self.assertTrue(0 <= box[0] - 250 <= 5 and 0 <= box[1] - 150 <= 3, box)

    def test_default_size_colour_and_outline(self):
        done, out, _ = self._ink([{"op": "text", "text": "HHHH", "position": "center"}])
        self.assertIn("size 27", done["notes"][0])          # 400 / 15
        colours = {c for _, c in out.getcolors(1_000_000)}
        self.assertIn((255, 255, 255), colours)             # white letters...
        grey = Image.new("RGB", (600, 400), (128, 128, 128))
        grey_src = os.path.join(self.dir, "grey.png")
        grey.save(grey_src)
        done, out, _ = self._ink([{"op": "text", "text": "HHHH", "position": "center"}],
                                 src=grey_src)
        colours = {c for _, c in out.getcolors(1_000_000)}
        self.assertIn((0, 0, 0), colours)                   # ...with a black edge

    def test_transparent_colour_blends(self):
        _, out, box = self._ink([{"op": "text", "text": "IIII", "position": "center",
                                  "size": 120, "color": "#ffffff80", "outline": "none"}])
        brightest = max(v for _, v in out.convert("L").getcolors(1_000_000))
        self.assertTrue(110 <= brightest <= 145, brightest)  # half of white over black

    def test_background_box(self):
        _, out, box = self._ink([{"op": "text", "text": "Hi", "position": "top-left",
                                  "background": "red", "outline": "none", "size": 40}])
        self.assertEqual(out.getpixel((box[0] + 1, box[1] + 1)), (255, 0, 0))

    def test_multiline_centred_box_is_whole_pixels(self):
        done, _, _ = self._ink([{"op": "text", "text": "one\nthree three",
                                 "position": "center"}])
        self.assertNotIn(".0x", done["notes"][0])

    def test_modes_are_kept(self):
        grey_src = os.path.join(self.dir, "l.png")
        Image.new("L", (100, 100), 0).save(grey_src)
        done = image_edit.edit_file(grey_src, [{"op": "text", "text": "A", "x": 10, "y": 10,
                                                "color": "red"}])
        with Image.open(done["path"]) as out:
            self.assertEqual(out.mode, "L")
        alpha_src = os.path.join(self.dir, "a.png")
        Image.new("RGBA", (100, 100), (0, 0, 0, 0)).save(alpha_src)
        done = image_edit.edit_file(alpha_src, [{"op": "text", "text": "A", "x": 10,
                                                 "y": 10}])
        with Image.open(done["path"]) as out:
            self.assertEqual(out.mode, "RGBA")
            self.assertEqual(out.getpixel((95, 95))[3], 0)   # untouched stays clear

    def test_wholly_outside_refused_partly_outside_noted(self):
        before = sorted(os.listdir(self.dir))
        with self.assertRaises(image_edit.EditError) as cm:
            image_edit.edit_file(self.src, [{"op": "text", "text": "gone", "x": 900, "y": 10}])
        self.assertIn("wholly outside", str(cm.exception))
        self.assertEqual(sorted(os.listdir(self.dir)), before)
        done, _, _ = self._ink([{"op": "text", "text": "cut off here", "x": 560, "y": 10}])
        self.assertIn("PARTLY OUTSIDE", done["notes"][0])

    def test_text_follows_the_previous_step(self):
        # After a 90-degree turn the picture is 400x600: y=500 is inside it.
        done = image_edit.edit_file(self.src, [{"op": "rotate", "degrees": 90},
                                               {"op": "text", "text": "low", "x": 10,
                                                "y": 500}])
        self.assertEqual(done["size"], (400, 600))
        self.assertNotIn("OUTSIDE", done["notes"][1])

    def test_a_system_font_by_name(self):
        try:
            image_edit.load_font("arial", 20)
        except image_edit.EditError:
            self.skipTest("no Arial on this machine")
        done, _, _ = self._ink([{"op": "text", "text": "Arial", "position": "center",
                                 "font": "arial"}])
        self.assertIn("text 'Arial'", done["notes"][0])

    def test_bad_text_steps_are_sentences_and_write_nothing(self):
        cases = [
            ({"op": "text", "position": "top"}, "'text' must be"),
            ({"op": "text", "text": "  ", "position": "top"}, "'text' must be"),
            ({"op": "text", "text": "a"}, "give 'position'"),
            ({"op": "text", "text": "a", "position": "top", "x": 1, "y": 1}, "not both"),
            ({"op": "text", "text": "a", "x": 1}, "'y' is required"),
            ({"op": "text", "text": "a", "position": "upper"}, "unknown position"),
            ({"op": "text", "text": "a", "position": "top", "color": "blurple"}, "not a colour"),
            ({"op": "text", "text": "a", "position": "top", "font": "NoSuchFont_xyz"},
             "was not found"),
            ({"op": "text", "text": "a", "position": "top", "size": 3}, "'size' must be"),
            ({"op": "text", "text": "a", "position": "top", "outline_width": 500},
             "'outline_width'"),
            ({"op": "text", "text": "a", "position": "top", "margin": -1}, "negative"),
            ({"op": "text", "text": "a" * (image_edit.MAX_TEXT_CHARS + 1), "position": "top"},
             "at most"),
        ]
        before = sorted(os.listdir(self.dir))
        for step, words in cases:
            with self.subTest(step=str(step)[:70]):
                with self.assertRaises(image_edit.EditError) as cm:
                    image_edit.edit_file(self.src, [step])
                self.assertIn(words, str(cm.exception))
        self.assertEqual(sorted(os.listdir(self.dir)), before)

    def test_a_caption_never_echoes_a_screenshot_size(self):
        from myagent.helpers import _SCREENSHOT_DIMS_RE
        result = _host().do_edit_image({"path": self.src, "operations": [
            {"op": "text", "text": "(1920x1080)", "position": "center"}]})
        self.assertIsNone(_SCREENSHOT_DIMS_RE.search(result[0]["text"]))
        self.assertIn("[1920x1080]", result[0]["text"])

    def test_position_spellings(self):
        for spelling in ("Bottom_Right", "centre", "middle"):
            step = image_edit.parse_operations([{"op": "text", "text": "a",
                                                 "position": spelling}])[0]
            self.assertIn(step["position"], image_edit.TEXT_POSITIONS)

    def test_schema_has_the_text_fields(self):
        tool = next(t for t in C.DESKTOP_TOOLS if t["name"] == "edit_image")
        props = tool["input_schema"]["properties"]["operations"]["items"]["properties"]
        for key in ("text", "position", "x", "y", "margin", "size", "color", "outline",
                    "outline_width", "background", "font"):
            self.assertIn(key, props)
        self.assertEqual(set(props["position"]["enum"]), set(image_edit.TEXT_POSITIONS))
        self.assertIn("text", tool["description"])


if __name__ == "__main__":
    unittest.main()

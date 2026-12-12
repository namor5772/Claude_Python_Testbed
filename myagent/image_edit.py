"""Edit an image FILE: the pure half of the Desktop tool `edit_image` (2026-12-11).

Asked for on 2026-12-11, after the user found Paint 3D has no API: rather than
drive an image editor through screenshots and clicks, the agent changes the
file itself, with Pillow, in one call. `desktop_mixin.do_edit_image` is the
thin tool around this module; everything here is free of Tk, pyautogui and the
app's state, so the tests drive it on temporary files.

The rules this module keeps:
- The source is NEVER overwritten unless `overwrite` is true. Without a
  `save_path` the result goes beside the source as `<stem>_edited<ext>`
  (`_edited_2`, `_3`, ... when taken); a given `save_path` that exists is
  refused unless `overwrite` is true. A new file is created exclusively ("xb"),
  so one appearing meanwhile is not overwritten either; a replaced file is
  written to a temporary name and moved over it, so a failed save leaves the
  original whole.
- EXIF orientation is applied FIRST (a phone photo's "up" lives in EXIF). The
  rest of the EXIF (camera, date taken, GPS) is written back WITHOUT the
  orientation tag — a viewer would turn the already-turned pixels again — and
  without the stored pixel dimensions, stale after a crop or resize. The colour
  profile (a phone's Display P3) is kept while the picture stays in its colour
  family; a grey result of a colour photo drops it (an RGB profile on grey
  pixels is invalid). Formats that cannot hold them (BMP, GIF) drop both.
- A rotation by a multiple of 90 degrees is an exact transpose and the canvas
  turns with the picture (a 4000x3000 photo becomes 3000x4000 — the clipping
  the user met in Paint 3D cannot happen); any other angle grows the canvas to
  hold the whole picture and fills the new corners: transparent where the
  picture has an alpha channel (or is still a palette image at that step),
  white otherwise — white in the picture's own colour model (`_fill_for`).
- Transparency is kept where the result's format has it: PNG, WebP and TIFF
  whole, a GIF as its one clear palette entry (every pixel less than half
  opaque, `_gif_with_clear`). A TIFF and a WebP hold it as an alpha channel
  only, so a picture clear by a transparent colour or palette entry gets one
  on its way into them (`_with_alpha_channel`). A JPEG and a BMP have none:
  the picture is laid on white (`_on_white`), however it was clear.
- 16- and 32-bit grey pictures keep their depth where a step or a format can
  hold it: a turn by any angle (a 16-bit one through a 32-bit copy, since
  Pillow's own bicubic turn garbles 16-bit pixels), a flip, a crop, a resize;
  grayscale and saturation, which have nothing to do on a grey picture; a
  TIFF, and 16 bits of it as PNG (32-bit fractions SCALED into them, their
  white becoming 65535: `_grey16`). A step that needs 8-bit pixels (the other
  adjustments, blur, auto contrast, text) and an 8-bit format get the
  picture SCALED, its white becoming 255 (`grey8`), and the step's note says
  so: Pillow's own conversion clips it to a white sheet. Auto contrast
  stretches the picture's own numbers, before they are 8-bit. A 32-bit
  picture's white is that of its KIND (`white_of`): 1.0 for fractions,
  65535 for whole numbers - no property of what a file holds, so a crop, a
  shrink or a turn cannot move it. A turn and a resize, which ring past it,
  are cut off at it (`_cut_at_white`), which keeps the picture within its
  kind. Only a picture whose values go BEYOND its kind's white has the
  lightest value it holds for a white, read once when the file is opened.
- A grey or RGB picture that is clear by a transparent COLOUR gets an alpha
  channel before a step that changes or resamples its pixels
  (`_alpha_for_key`): the colour would be lost by the one and smeared by the
  other. A 16-bit grey picture clear by a transparent grey LEVEL has no
  16-bit alpha channel to get (Pillow knows none): such a step makes it
  8-bit grey with alpha (`grey8`), its note saying so, and so do the 8-bit
  formats. A flip, a crop, a right angle and a PNG keep its 16 bits and its
  level; a TIFF keeps the 16 bits and has no place for the level.
- Every operation is checked before the file is opened, and the whole list
  before anything is written: a bad step means no file at all.
- Crop and resize numbers are pixels of the image AS IT STANDS at that step,
  at FULL size — not of a downscaled preview the model may have been shown.
- Text (added the same day, at the user's request) is drawn on a transparent
  layer laid over the picture, so a colour with transparency blends; it is
  placed by a named position (set in by a margin) or by x / y, the top-left
  of the text's visible box. The default font is Pillow's own scalable one,
  the same on every machine; `font` names a system font file or a path, and
  a missing one refuses the edit before the file is opened. Text wholly
  outside the picture is refused; text partly outside is drawn and the note
  says it is cut off.
"""

import math
import os
import tempfile

from myagent.constants import IMAGE_EDIT_OPERATIONS

#: The operations, in the order the schema lists them: the very tuple the
#: schema's enum is built from, so the guard and the schema cannot drift apart.
OPERATIONS = IMAGE_EDIT_OPERATIONS

#: Extensions the result can be saved as, and the Pillow format of each.
SAVE_FORMATS = {".jpg": "JPEG", ".jpeg": "JPEG", ".png": "PNG", ".bmp": "BMP",
                ".gif": "GIF", ".webp": "WEBP", ".tif": "TIFF", ".tiff": "TIFF"}

#: A source above this many bytes is refused before decoding (view_image's figure).
MAX_SOURCE_BYTES = 100 * 1024 * 1024
#: The longest edge a resize may produce, and the most steps one call may take.
MAX_EDGE = 20_000
MAX_OPERATIONS = 30
JPEG_QUALITY = 92          # camera_capture's saved-file quality
#: brightness / contrast / saturation / sharpness: 1 = unchanged.
FACTOR_RANGE = (0.0, 10.0)
BLUR_RANGE = (0.1, 100.0)
#: text: the most characters, the font size range in pixels, the outline range.
MAX_TEXT_CHARS = 1000
TEXT_SIZE_RANGE = (4, 2000)
OUTLINE_RANGE = (0, 200)
#: Where a text step can be placed without coordinates: (horizontal, vertical).
TEXT_POSITIONS = {
    "top-left": ("left", "top"), "top": ("center", "top"),
    "top-right": ("right", "top"), "left": ("left", "middle"),
    "center": ("center", "middle"), "right": ("right", "middle"),
    "bottom-left": ("left", "bottom"), "bottom": ("center", "bottom"),
    "bottom-right": ("right", "bottom"),
}


class EditError(ValueError):
    """A sentence for the model: what was wrong, nothing written."""


def _number(step, key, index):
    value = step.get(key)
    if value is None or value == "":
        raise EditError(f"step {index} ({step.get('op')}): '{key}' is required.")
    if isinstance(value, bool):
        raise EditError(f"step {index} ({step.get('op')}): '{key}' must be a number.")
    try:
        return float(value)
    except (TypeError, ValueError):
        raise EditError(f"step {index} ({step.get('op')}): '{key}' must be a number, "
                        f"not {value!r}.") from None


def _whole(step, key, index, required=True):
    if not required and step.get(key) in (None, ""):
        return None
    value = _number(step, key, index)
    if value != int(value):
        raise EditError(f"step {index} ({step.get('op')}): '{key}' must be a whole "
                        f"number of pixels, not {value:g}.")
    return int(value)


def parse_operations(operations):
    """The model's list of steps, checked and normalised: a list of dicts with
    `op` and only the numbers that op uses. Raises EditError with a sentence."""
    if not isinstance(operations, list) or not operations:
        raise EditError("'operations' must be a non-empty list of steps, e.g. "
                        "[{\"op\": \"rotate\", \"degrees\": 90}].")
    if len(operations) > MAX_OPERATIONS:
        raise EditError(f"at most {MAX_OPERATIONS} steps in one call ({len(operations)} given).")
    steps = []
    for index, step in enumerate(operations, 1):
        if not isinstance(step, dict):
            raise EditError(f"step {index} must be an object with an 'op', not {step!r}.")
        op = str(step.get("op") or "").strip().lower()
        if op not in OPERATIONS:
            raise EditError(f"step {index}: unknown op {step.get('op')!r} — one of "
                            f"{', '.join(OPERATIONS)}.")
        step = dict(step, op=op)
        if op == "rotate":
            degrees = _number(step, "degrees", index)
            steps.append({"op": op, "degrees": degrees})
        elif op == "flip":
            direction = str(step.get("direction") or "").strip().lower()
            if direction not in ("horizontal", "vertical"):
                raise EditError(f"step {index} (flip): 'direction' must be 'horizontal' "
                                "(mirror left-right) or 'vertical' (upside down).")
            steps.append({"op": op, "direction": direction})
        elif op == "crop":
            box = [_whole(step, k, index) for k in ("left", "top", "right", "bottom")]
            if box[0] < 0 or box[1] < 0 or box[2] <= box[0] or box[3] <= box[1]:
                raise EditError(f"step {index} (crop): need 0 <= left < right and "
                                f"0 <= top < bottom (got {box}).")
            steps.append({"op": op, "box": tuple(box)})
        elif op == "resize":
            width = _whole(step, "width", index, required=False)
            height = _whole(step, "height", index, required=False)
            if width is None and height is None:
                raise EditError(f"step {index} (resize): give 'width', 'height' or both "
                                "(one alone keeps the proportions).")
            for name, value in (("width", width), ("height", height)):
                if value is not None and not 1 <= value <= MAX_EDGE:
                    raise EditError(f"step {index} (resize): '{name}' must be 1 to "
                                    f"{MAX_EDGE:,} pixels (got {value}).")
            steps.append({"op": op, "width": width, "height": height})
        elif op in ("brightness", "contrast", "saturation", "sharpness"):
            factor = _number(step, "factor", index)
            low, high = FACTOR_RANGE
            if not low <= factor <= high:
                raise EditError(f"step {index} ({op}): 'factor' must be {low:g} to {high:g} "
                                f"(1 = unchanged; got {factor:g}).")
            steps.append({"op": op, "factor": factor})
        elif op == "blur":
            radius = _number(step, "radius", index)
            low, high = BLUR_RANGE
            if not low <= radius <= high:
                raise EditError(f"step {index} (blur): 'radius' must be {low:g} to {high:g} "
                                f"pixels (got {radius:g}).")
            steps.append({"op": op, "radius": radius})
        elif op == "text":
            steps.append(_parse_text(step, index))
        else:                                   # grayscale, auto_contrast
            steps.append({"op": op})
    return steps


def _colour(step, key, index, default=None):
    """An RGBA tuple from a colour name or hex (#rgb, #rrggbb, #rrggbbaa);
    None for an absent key with no default, or for "none"."""
    from PIL import ImageColor
    raw = step.get(key)
    if raw in (None, ""):
        raw = default
    if raw is None or str(raw).strip().lower() in ("none", "transparent"):
        return None
    try:
        rgb = ImageColor.getrgb(str(raw).strip())
    except (ValueError, AttributeError):
        raise EditError(f"step {index} (text): '{key}' {raw!r} is not a colour - use a "
                        "name (white, black, yellow, ...) or hex (#ff8800, #ff880080 with "
                        "transparency).") from None
    return tuple(rgb) + ((255,) if len(rgb) == 3 else ())


def load_font(spec, size):
    """Pillow's own scalable font (the same on every machine) when `spec` is
    empty, else a font file: a full path, or a file name Pillow finds in the
    system's font folders (arial, arialbd.ttf, segoeui.ttf; on a Mac e.g.
    Helvetica.ttc). Raises EditError."""
    from PIL import ImageFont
    if not spec:
        return ImageFont.load_default(size=size)
    tries = [spec] if "." in os.path.basename(spec) else [spec, spec + ".ttf", spec + ".otf",
                                                            spec + ".ttc"]
    for name in tries:
        try:
            return ImageFont.truetype(os.path.expanduser(name), size)
        except OSError:
            continue
    raise EditError(f"font {spec!r} was not found - give a font file's full path or "
                    "a file name from the system's font folder (e.g. arial, arialbd, "
                    "segoeui), or leave 'font' out for the built-in font.")


def _parse_text(step, index):
    text = step.get("text")
    if not isinstance(text, str) or not text.strip():
        raise EditError(f"step {index} (text): 'text' must be the words to draw "
                        "(\\n starts a new line).")
    text = text.replace("\r\n", "\n")
    if len(text) > MAX_TEXT_CHARS:
        raise EditError(f"step {index} (text): at most {MAX_TEXT_CHARS} characters "
                        f"({len(text)} given).")
    position = str(step.get("position") or "").strip().lower().replace("_", "-")
    position = {"centre": "center", "middle": "center"}.get(position, position)
    has_xy = step.get("x") not in (None, "") or step.get("y") not in (None, "")
    if position and has_xy:
        raise EditError(f"step {index} (text): give 'position' or 'x' and 'y', not both.")
    x = y = None
    if has_xy:
        x, y = _whole(step, "x", index), _whole(step, "y", index)
    elif not position:
        raise EditError(f"step {index} (text): give 'position' (one of "
                        f"{', '.join(TEXT_POSITIONS)}) or 'x' and 'y'.")
    elif position not in TEXT_POSITIONS:
        raise EditError(f"step {index} (text): unknown position {step.get('position')!r} "
                        f"- one of {', '.join(TEXT_POSITIONS)}.")
    size = _whole(step, "size", index, required=False)
    low, high = TEXT_SIZE_RANGE
    if size is not None and not low <= size <= high:
        raise EditError(f"step {index} (text): 'size' must be {low} to {high} pixels "
                        f"(got {size}).")
    margin = _whole(step, "margin", index, required=False)
    if margin is not None and margin < 0:
        raise EditError(f"step {index} (text): 'margin' cannot be negative.")
    outline_width = _whole(step, "outline_width", index, required=False)
    low, high = OUTLINE_RANGE
    if outline_width is not None and not low <= outline_width <= high:
        raise EditError(f"step {index} (text): 'outline_width' must be {low} to {high} "
                        f"pixels (got {outline_width}).")
    font = str(step.get("font") or "").strip()
    if font:
        load_font(font, 12)         # a missing font refuses the edit before anything is opened
    return {"op": "text", "text": text, "position": position or None, "x": x, "y": y,
            "size": size, "margin": margin,
            "color": _colour(step, "color", index, "white"),
            "outline": _colour(step, "outline", index, "black"),
            "outline_width": outline_width,
            "background": _colour(step, "background", index),
            "font": font}


def _fill_for(im, white=None):
    """The colour a non-right-angle rotation fills the new corners with:
    transparent where the image can hold it, white otherwise — white in the
    image's OWN colour model, all found by measuring on 2026-12-12:
    - CMYK counts ink, so its white is no ink at all; RGB's white there is
      full cyan, magenta and yellow, which Pillow pads with full black (a
      rotated CMYK picture had black corners).
    - LAB and YCbCr: full lightness with the two colour axes at rest. RGB's
      white is orange in the one and pink in the other.
    - Deep grey (16 and 32 bits): its white, see white_of. All of these
      refused an RGB triple, so such a picture could be turned by right
      angles only."""
    if _has_alpha(im):
        return (255, 255, 255, 0) if im.mode == "RGBA" else (255, 0)
    if im.mode == "L":
        return 255
    if im.mode == "1":
        return 1
    if im.mode == "CMYK":
        return (0, 0, 0, 0)
    if im.mode in ("LAB", "YCbCr"):
        return (255, 128, 128)
    if is_deep_grey(im):
        return white_of(im) if white is None else white
    return (255, 255, 255)


def _has_alpha(im):
    """Whether the picture has an alpha channel. NOT `"A" in im.mode`, which
    stood here until 2026-12-12 and is true of "LAB": a LAB picture's
    grayscale raised and its adjustments gave it an alpha channel."""
    return im.mode in ("RGBA", "LA", "PA")


def is_deep_grey(im):
    """A grey picture of more than 8 bits: 16-bit (I;16, in either byte
    order) or 32-bit (I whole numbers, F floats) - a scan, a depth map."""
    return im.mode in ("I", "F") or im.mode.startswith("I;16")


#: The white of a 32-bit grey picture's KIND: fractions run from 0 to 1, and
#: whole numbers are taken for 16-bit numbers in a wider box.
WHITE_OF_KIND = {"F": 1.0, "I": 65535}


def white_of(im):
    """The value that is white in a deep grey picture: 65535 in 16 bits.

    A 32-bit picture has the white of its KIND wherever its values fit one
    (WHITE_OF_KIND): 1.0 for fractions that go no higher than 1, and 65535
    for whole numbers that go no higher than that, so the same numbers look
    the same in 16 and in 32 bits. That white is no property of what a file
    holds, so a crop, a shrink or a turn cannot move it (the user's word,
    2026-12-12: "Yes" to changing the rule).

    Until then EVERY 32-bit picture's white was the lightest value it held,
    and the white moved with the file: with the lightest part cropped away,
    the result's preview and every later call on it showed a white sheet
    (254 where the call that cropped it gave 85). That rule remains for a
    picture whose values go BEYOND its kind's white (a float picture of 0 to
    300, whole numbers in the millions): it has no other white, and clipped
    at 1.0 or at 65535 it would be the white sheet again (MY decision,
    unreviewed). For such a picture the white is still read ONCE, when the
    file is opened, and carried through the steps - a turn or a resize rings
    past it - and a crop that leaves its lightest part out still moves it.

    So: the white of its kind, or the lightest value where that is lighter."""
    if im.mode.startswith("I;16"):
        return 65535
    return max(WHITE_OF_KIND[im.mode], im.getextrema()[1])


def _key_of(im):
    """A deep grey picture's transparent grey LEVEL (a 16-bit PNG's tRNS), a
    number in the picture's own terms, or None."""
    key = im.info.get("transparency")
    if is_deep_grey(im) and isinstance(key, int) and not isinstance(key, bool):
        return key
    return None


def grey8(im, white=None, stretch=False):
    """A deep grey picture as an 8-bit one, SCALED: its white becomes 255.
    2026-12-12: Pillow's own conversion CLIPS, every value over 255 turning
    white, so a 16-bit picture came out a white sheet from each step that
    needs 8 bits, from each 8-bit format, and in the preview the model is
    sent. 16 bits go through a 32-bit copy, as in a turn; a value past the
    white (a turn's ringing) is cut off at it.

    `stretch` is auto contrast's way: the picture's darkest value becomes 0
    and its lightest 255, whatever its white - worked out on the deep
    numbers, BEFORE they are 8-bit. Stretched afterwards, a picture that
    uses a small part of its range (a depth map of 1000 to 4060 in 16 or 32
    bits) came out in 13 grey levels: it had been squeezed into 13 of the
    256 first (2026-12-12). A flat picture has nothing to stretch and is
    scaled by its white.

    A picture clear by a transparent grey LEVEL comes back with an alpha
    channel, mode LA, clear where its pixels were that level (later that
    day). The level is in 16-bit terms: carried on in the 8-bit picture's
    info it matched nothing — no pixel was clear after a step that needs 8
    bits, nor in a GIF or a WebP, and a JPEG and a BMP showed the level's
    grey where they lay the picture on white — and a PNG written with it
    names ANOTHER grey as transparent, the level's low byte (the preview
    did: 50000 became grey 80). So it never travels on."""
    from PIL import Image, ImageMath

    if white is None:
        white = white_of(im)
    key = _key_of(im)
    wide = im.convert("I") if im.mode.startswith("I;16") else im
    darkest, lightest = wide.getextrema() if stretch else (0, 0)
    if lightest > darkest:
        # Half is added because the fraction is cut off, not rounded.
        step = 255.0 / (lightest - darkest)
        out = wide.point(lambda value: value * step + (0.5 - darkest * step)).convert("L")
    elif white <= 0:
        out = Image.new("L", im.size, 0)
    else:
        out = wide.point(lambda value: value * (255.0 / white)).convert("L")
    out.info.pop("transparency", None)
    if key is not None:
        solid = ImageMath.lambda_eval(
            lambda args: args["notequal"](args["im"], key) * 255, im=wide)
        out.putalpha(solid.convert("L"))
    return out


def _grey16(im, white=None):
    """A picture of 32-bit FRACTIONS as a 16-bit one, SCALED: its white
    becomes 65535. For a PNG, which holds whole numbers of at most 16 bits:
    Pillow refuses the fractions ("cannot write mode F as PNG"), so such a
    picture could not be saved as PNG at all (left on 2026-12-12, mended
    later that day). A whole-number picture keeps its numbers there and is
    not scaled; fractions have none a PNG could keep. Half is added before
    the fraction is cut off, which rounds, and the way is by 32 bits: taken
    straight to 16, Pillow gives 255 throughout."""
    from PIL import Image

    if white is None:
        white = white_of(im)
    if white <= 0:
        return Image.new("I;16", im.size, 0)
    scaled = im.point(lambda value: value * (65535.0 / white) + 0.5)
    return scaled.convert("I").convert("I;16")


def _cut_at_white(im, white):
    """A 32-bit grey picture with nothing lighter than its white, after a
    step that rings past it (a turn off the right angles, a resize). An 8-
    or a 16-bit picture is cut off at its white by its own type; a 32-bit
    one kept the overshoot and SAVED it (60000 became 66512 in a turned
    TIFF), and, its white being the lightest value it holds, the file's
    preview and every later call on it read a lighter white and showed the
    picture darker: 76 and 230 where the call that turned it gave 85 and 255
    (2026-12-12). What the step made DARKER than the picture was is left, as
    it is in any picture.

    Since the white became that of the picture's KIND (white_of) the cut has
    a second task: it keeps a picture WITHIN its kind. A picture that
    reaches 65535, or 1.0, rings well past it in a turn; saved so, the file
    would lie beyond its kind's range, where the white is the lightest value
    again and can move."""
    if white is None or im.mode not in ("I", "F"):
        return im
    from PIL import ImageMath

    top = int(white) if im.mode == "I" else float(white)
    held = ImageMath.lambda_eval(lambda args: args["min"](args["im"], top), im=im)
    held.info = dict(im.info)
    return held


def _alpha_for_key(im):
    """A grey or RGB picture whose transparency is a transparent COLOUR (a
    PNG's tRNS) with an alpha channel in its place. For a step that changes
    or resamples the pixels: the colour was lost by the one (nothing was
    clear after brightness or text) and smeared by the other (a resize, a
    turn, a blur). 2026-12-12."""
    if im.mode in ("L", "RGB") and "transparency" in im.info:
        return im.convert("LA" if im.mode == "L" else "RGBA")
    return im


def _with_alpha_channel(im):
    """A picture clear by a transparent colour or palette entry, with an
    alpha channel in its place: for a TIFF and a WebP, which hold no other
    kind of transparency. Saved with no step that had given it one (a flip,
    a crop, a right angle), a GIF or a PNG clear that way came out SOLID as
    TIFF, and an RGB one as WebP (2026-12-12)."""
    if im.mode == "P" and "transparency" in im.info:
        return im.convert("RGBA")
    return _alpha_for_key(im)


def _made_8_bit(im):
    """The words a step's note ends with when it had to make a deep grey
    picture 8-bit. No "(WxH" in them: a screenshot's size to the translators."""
    return f" (the {'16' if im.mode.startswith('I;16') else '32'}-bit picture made 8-bit for it)"


#: The steps that work on 8-bit pixels only.
_NEED_8_BITS = ("brightness", "contrast", "saturation", "sharpness", "blur", "auto_contrast")


def apply_operations(im, steps, white=None):
    """Apply checked steps to a Pillow image. Returns (image, notes): one
    short line per step saying what it did. Raises EditError for a step the
    image cannot take (a crop outside it). `white` is a deep grey picture's
    white (white_of), read from the picture here when it is not given."""
    from PIL import Image, ImageEnhance, ImageFilter, ImageOps

    if white is None and is_deep_grey(im):
        white = white_of(im)
    notes = []
    for index, step in enumerate(steps, 1):
        op = step["op"]
        made_8_bit = ""
        if op in _NEED_8_BITS:
            if is_deep_grey(im):
                if op == "saturation":      # no colour to change, and no depth to lose
                    notes.append("saturation: a grey picture has no colour, nothing to do")
                    continue
                made_8_bit = _made_8_bit(im)
                im = grey8(im, white, stretch=(op == "auto_contrast"))
            im = _alpha_for_key(im)
            if im.mode not in ("RGB", "RGBA", "L"):
                im = im.convert("RGBA" if _has_alpha(im) or "transparency" in im.info
                                else "RGB")
        if op == "rotate":
            # The schema's degrees are CLOCKWISE (Paint's "rotate right" is
            # +90); Pillow's angles and ROTATE_* are anticlockwise.
            anticlockwise = (-step["degrees"]) % 360
            right = {90: Image.Transpose.ROTATE_90, 180: Image.Transpose.ROTATE_180,
                     270: Image.Transpose.ROTATE_270}
            if anticlockwise == 0:
                notes.append("rotate by a whole turn: nothing to do")
                continue
            if anticlockwise in right:
                im = im.transpose(right[anticlockwise])
            else:
                if im.mode == "P":
                    im = im.convert("RGBA")
                if _key_of(im) is not None:
                    # A transparent grey LEVEL would be smeared by the turn
                    # (1,000 of 1,200 pixels stayed clear) and 16 bits have
                    # no alpha channel: 8-bit grey with alpha, as for a step
                    # that needs 8 bits.
                    made_8_bit = _made_8_bit(im)
                    im = grey8(im, white)
                im = _alpha_for_key(im)
                fill = _fill_for(im, white)
                if im.mode.startswith("I;16"):
                    # Pillow's bicubic turn garbles 16-bit pixels (a picture
                    # of 20000 came back 65322 in its middle, 2026-12-12): a
                    # 32-bit copy is turned and brought back, which clips to
                    # 16 bits. Back to the SAME mode, never through plain
                    # I;16: a big-endian picture came out 255 that way.
                    deep = im.mode
                    im = im.convert("I").rotate(anticlockwise, resample=Image.BICUBIC,
                                                expand=True, fillcolor=fill).convert(deep)
                else:
                    im = _cut_at_white(im.rotate(anticlockwise, resample=Image.BICUBIC,
                                                 expand=True, fillcolor=fill), white)
            way = "clockwise" if step["degrees"] > 0 else "anticlockwise"
            notes.append(f"rotated {abs(step['degrees']):g} degrees {way} "
                         f"-> {im.size[0]}x{im.size[1]}{made_8_bit}")
        elif op == "flip":
            if step["direction"] == "horizontal":
                im = ImageOps.mirror(im)
                notes.append("flipped horizontally (mirror left-right)")
            else:
                im = ImageOps.flip(im)
                notes.append("flipped vertically (upside down)")
        elif op == "crop":
            left, top, right, bottom = step["box"]
            w, h = im.size
            if right > w or bottom > h:
                raise EditError(f"step {index} (crop): the box {list(step['box'])} reaches "
                                f"outside the image, which is {w}x{h} pixels at that step "
                                "(full size, not a preview's).")
            im = im.crop((left, top, right, bottom))
            notes.append(f"cropped to {right - left}x{bottom - top} "
                         f"from ({left}, {top})")
        elif op == "resize":
            w, h = im.size
            width, height = step["width"], step["height"]
            if width is None:
                width = max(1, round(w * height / h))
            elif height is None:
                height = max(1, round(h * width / w))
            if max(width, height) > MAX_EDGE:
                raise EditError(f"step {index} (resize): {width}x{height} is over the "
                                f"{MAX_EDGE:,}-pixel limit.")
            if im.mode == "P":
                im = im.convert("RGBA" if "transparency" in im.info else "RGB")
            if _key_of(im) is not None:     # as in a turn: the level would be smeared
                made_8_bit = _made_8_bit(im)
                im = grey8(im, white)
            im = _alpha_for_key(im)
            im = _cut_at_white(im.resize((width, height), Image.LANCZOS), white)
            notes.append(f"resized {w}x{h} -> {width}x{height}{made_8_bit}")
        elif op == "grayscale":
            if is_deep_grey(im):            # grey already: its depth is left alone
                notes.append("grayscale: the picture is grey already, nothing to do")
                continue
            if im.mode == "LAB":            # Pillow has no way from LAB to grey but by RGB
                im = im.convert("RGB")
            im = im.convert("LA" if _has_alpha(im) else "L")
            notes.append("converted to grayscale")
        elif op in ("brightness", "contrast", "saturation", "sharpness"):
            enhancer = {"brightness": ImageEnhance.Brightness,
                        "contrast": ImageEnhance.Contrast,
                        "saturation": ImageEnhance.Color,
                        "sharpness": ImageEnhance.Sharpness}[op]
            if im.mode == "RGBA":                  # enhance the colour, keep the alpha
                alpha = im.getchannel("A")
                im = enhancer(im.convert("RGB")).enhance(step["factor"])
                im.putalpha(alpha)
            else:
                im = enhancer(im).enhance(step["factor"])
            notes.append(f"{op} x{step['factor']:g}{made_8_bit}")
        elif op == "blur":
            im = im.filter(ImageFilter.GaussianBlur(step["radius"]))
            notes.append(f"blurred, radius {step['radius']:g}{made_8_bit}")
        elif op == "text":
            im, note = draw_text(im, step, index, white)
            notes.append(note)
        elif op == "auto_contrast":
            if im.mode == "RGBA":
                alpha = im.getchannel("A")
                im = ImageOps.autocontrast(im.convert("RGB"))
                im.putalpha(alpha)
            else:
                im = ImageOps.autocontrast(im)
            notes.append(f"auto contrast{made_8_bit}")
    return im, notes


def draw_text(im, step, index, white=None):
    """Draw a checked text step on `im`. Returns (image, note). The text is
    drawn on a transparent layer laid over the picture, so a colour with
    transparency blends; the picture keeps its mode (a grey picture gets
    grey text). A deep grey picture is made 8-bit for it, scaled (grey8,
    `white` its white), and one clear by a transparent colour gets an alpha
    channel (_alpha_for_key)."""
    from PIL import Image, ImageDraw
    made_8_bit = ""
    if is_deep_grey(im):
        made_8_bit = _made_8_bit(im)
        im = grey8(im, white)
    im = _alpha_for_key(im)
    w, h = im.size
    short = min(w, h)
    size = step["size"] or max(12, round(short / 15))
    font = load_font(step["font"], size)
    outline = step["outline"]
    stroke = 0 if outline is None else (step["outline_width"]
                                        if step["outline_width"] is not None
                                        else max(1, round(size / 18)))
    horizontal, vertical = TEXT_POSITIONS.get(step["position"] or "", ("left", "top"))
    layer = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(layer)
    kw = {"font": font, "stroke_width": stroke, "align": horizontal}
    # Centred lines give a fractional box: whole pixels, rounded outwards.
    bx0, by0, bx1, by1 = draw.multiline_textbbox((0, 0), step["text"], **kw)
    bx0, by0, bx1, by1 = math.floor(bx0), math.floor(by0), math.ceil(bx1), math.ceil(by1)
    tw, th = bx1 - bx0, by1 - by0
    pad = max(2, round(size / 4)) if step["background"] else 0
    if step["position"]:
        margin = step["margin"] if step["margin"] is not None else round(short * 0.03)
        edge = margin + pad
        left = {"left": edge, "center": (w - tw) // 2, "right": w - edge - tw}[horizontal]
        top = {"top": edge, "middle": (h - th) // 2, "bottom": h - edge - th}[vertical]
    else:
        left, top = step["x"], step["y"]
    box = (left - pad, top - pad, left + tw + pad, top + th + pad)
    if box[2] <= 0 or box[3] <= 0 or box[0] >= w or box[1] >= h:
        raise EditError(f"step {index} (text): the text ({tw}x{th} pixels at size {size}) "
                        f"would lie wholly outside the image, which is {w}x{h} pixels at "
                        "that step.")
    if step["background"]:
        draw.rectangle(box, fill=step["background"])
    draw.multiline_text((left - bx0, top - by0), step["text"], fill=step["color"],
                        stroke_fill=outline, **kw)
    mode = im.mode
    out = Image.alpha_composite(im.convert("RGBA"), layer)
    if mode in ("RGB", "L", "LA"):
        out = out.convert(mode)
    elif mode != "RGBA":
        out = out.convert("RGBA" if _has_alpha(im) or "transparency" in im.info else "RGB")
    # The note is echoed into the tool result, where "(WxH)" is a screenshot's
    # size to the translators' regex: brackets, not parentheses, in the echo.
    shown = step["text"].replace("\n", " / ").replace("(", "[").replace(")", "]")
    if len(shown) > 40:
        shown = shown[:37] + "..."
    where = step["position"] or f"x={left}, y={top}"
    note = f"text {shown!r} at {where}, size {size}, box {tw}x{th}"
    if box[0] < 0 or box[1] < 0 or box[2] > w or box[3] > h:
        note += " - PARTLY OUTSIDE the picture, cut off"
    return out, note + made_8_bit


def _free_name(path):
    """`<stem>_edited<ext>` beside `path`, numbered when taken."""
    folder, name = os.path.split(path)
    stem, ext = os.path.splitext(name)
    candidate = os.path.join(folder, f"{stem}_edited{ext}")
    n = 2
    while os.path.exists(candidate):
        candidate = os.path.join(folder, f"{stem}_edited_{n}{ext}")
        n += 1
    return candidate


def output_path(source, save_path, overwrite):
    """Where the result goes, and whether that replaces an existing file:
    (path, replaces). Raises EditError for a target that is refused."""
    if save_path:
        target = os.path.abspath(save_path)
        root, ext = os.path.splitext(target)
        if not ext:
            target = root + os.path.splitext(source)[1]
        if os.path.isdir(target):
            raise EditError(f"save_path {target} is a folder; give a file name.")
        if os.path.exists(target):
            if not overwrite:
                raise EditError(f"{target} already exists; pass overwrite true to replace "
                                "it, or give another save_path.")
            return target, True
        folder = os.path.dirname(target)
        if folder and not os.path.isdir(folder):
            raise EditError(f"the folder {folder} does not exist.")
        return target, False
    if overwrite:
        return os.path.abspath(source), True
    return _free_name(os.path.abspath(source)), False


def save_format(target):
    ext = os.path.splitext(target)[1].lower()
    fmt = SAVE_FORMATS.get(ext)
    if not fmt:
        raise EditError(f"cannot save as {ext or 'a file without an extension'} — use one "
                        f"of {', '.join(sorted(SAVE_FORMATS))}.")
    return fmt


#: A GIF has no partial transparency: ONE palette entry is clear and the rest
#: are solid. A pixel less opaque than this becomes the clear entry.
GIF_CLEAR_BELOW = 128


def _gif_with_clear(im):
    """A picture with an alpha channel as the palette image a GIF holds, its
    transparency kept: up to 255 colours for the picture and one more entry,
    the clear one, for every pixel less than half opaque. 2026-12-12: the
    bare quantize() that stood here dropped the alpha, so a GIF with a
    transparent colour came back SOLID after any step that had made it RGBA
    (a turn off the right angles, a resize, an enhancement, text), and a PNG
    with an alpha channel saved as .gif lost it too.

    The clear entry is APPENDED after the picture's own colours, not put at a
    fixed 255: Pillow's GIF writer tidies the palette of a small picture only,
    and on a large one of few colours an index past them would lie outside the
    file's colour table (measured that day, 800x600 in two colours)."""
    rgba = im.convert("RGBA")
    clear = rgba.getchannel("A").point(lambda a: 255 if a < GIF_CLEAR_BELOW else 0)
    out = rgba.convert("RGB").quantize(colors=255)
    if clear.getbbox():                         # nothing clear: an ordinary solid GIF
        palette = out.getpalette()
        index = len(palette) // 3
        out.putpalette(palette + [255, 255, 255])
        out.paste(index, mask=clear)
        out.info["transparency"] = index
    return out


def _may_be_clear(im):
    """Whether the picture can have clear pixels: an alpha channel, or a
    transparent colour (a palette entry, a grey level, an RGB colour) named
    in its info."""
    return _has_alpha(im) or "transparency" in im.info


def _on_white(im):
    """The picture laid on white, for a format with no transparency: a clear
    pixel would otherwise show whatever colour lay under it."""
    from PIL import Image

    rgba = im.convert("RGBA")
    back = Image.new("RGB", rgba.size, (255, 255, 255))
    back.paste(rgba, mask=rgba.getchannel("A"))
    return back


def _ready_for(im, fmt, white=None):
    """The image in a mode the format can store. JPEG and BMP have no
    transparency: a picture that can have clear pixels is laid on white, not
    on black nor on the colour under them (2026-12-12: a BMP showed that
    colour, and so did a JPEG of a grey or RGB picture with a transparent
    colour). A GIF has one clear palette entry: _gif_with_clear.

    A deep grey picture keeps its depth as TIFF, and 16 bits of it as PNG (a
    32-bit whole-number one is cut off at 65535 there, as Pillow 12.1.1 did;
    Pillow 13 refuses mode I as PNG; 32-bit fractions are scaled, _grey16).
    The 8-bit formats get it SCALED, `white` being its white (grey8):
    Pillow's own conversion clips it to a white sheet. What grey8 returns is
    an 8-bit picture like any other, with an alpha channel if the deep one
    had a transparent level, and goes on through the rules below.

    A TIFF and a WebP hold transparency as an alpha channel only: a picture
    clear by a colour or a palette entry gets one (_with_alpha_channel)."""
    if is_deep_grey(im):
        if fmt == "PNG" and im.mode == "I":
            return im.convert("I;16")
        if fmt == "PNG" and im.mode == "F":
            return _grey16(im, white)
        if fmt not in ("JPEG", "BMP", "GIF", "WEBP"):
            return im
        im = grey8(im, white)
    if fmt in ("TIFF", "WEBP"):
        im = _with_alpha_channel(im)
    if fmt == "JPEG":
        if _may_be_clear(im):
            return _on_white(im)
        if im.mode not in ("RGB", "L", "CMYK"):
            return im.convert("RGB")
    elif fmt == "BMP":
        if _may_be_clear(im):
            return _on_white(im)
        if im.mode not in ("RGB", "L", "1", "P"):
            return im.convert("RGB")
    elif fmt == "GIF" and im.mode not in ("P", "L", "1"):
        # An RGB picture's transparent COLOUR first: Pillow's GIF writer
        # raised on it ("unsupported operand type(s) for &: 'tuple' and
        # 'int'"), so such a picture could not be saved as GIF (2026-12-12).
        im = _alpha_for_key(im)
        return _gif_with_clear(im) if _has_alpha(im) else im.convert("RGB").quantize()
    elif im.mode in ("CMYK", "LAB", "YCbCr") and fmt in ("PNG", "WEBP"):
        return im.convert("RGB")        # neither format holds these colour models
    return im


#: Formats that store an EXIF block / an ICC profile when Pillow saves them.
EXIF_FORMATS = ("JPEG", "PNG", "WEBP", "TIFF")
ICC_FORMATS = ("JPEG", "PNG", "WEBP", "TIFF")
#: EXIF tags not written back: orientation (already applied to the pixels),
#: and the Exif IFD's stored width and height (stale after a crop or resize).
_ORIENTATION = 0x0112
_EXIF_IFD = 0x8769
_STALE_EXIF_DIMS = (0xA002, 0xA003)


def _colour_family(mode):
    if mode in ("1", "L", "LA", "I", "F") or mode.startswith("I;16"):
        return "grey"
    if mode == "CMYK":
        return "cmyk"
    return "rgb"


def kept_metadata(source_im):
    """(exif bytes or None, icc bytes or None, the source's colour family) to
    write back — read from the image AFTER exif_transpose, the orientation
    tag removed either way."""
    exif_bytes = None
    try:
        exif = source_im.getexif()
        exif.pop(_ORIENTATION, None)
        try:
            sub = exif.get_ifd(_EXIF_IFD)
            for tag in _STALE_EXIF_DIMS:
                sub.pop(tag, None)
        except Exception:
            pass
        if len(exif):
            exif_bytes = exif.tobytes()
    except Exception:
        exif_bytes = None          # an unreadable block is dropped, not fatal
    return exif_bytes, source_im.info.get("icc_profile"), _colour_family(source_im.mode)


def write_image(im, target, fmt, replaces, metadata=None, white=None):
    """Save `im` to `target`: a new file exclusively, a replaced one through a
    temporary file moved over it. `metadata` is kept_metadata()'s triple,
    `white` a deep grey picture's white. Returns the bytes written."""
    im = _ready_for(im, fmt, white)
    kwargs = {"quality": JPEG_QUALITY} if fmt in ("JPEG", "WEBP") else {}
    if metadata:
        exif_bytes, icc, family = metadata
        if exif_bytes and fmt in EXIF_FORMATS:
            kwargs["exif"] = exif_bytes
        if icc and fmt in ICC_FORMATS and _colour_family(im.mode) == family:
            kwargs["icc_profile"] = icc
    if replaces:
        folder = os.path.dirname(target) or "."
        fd, tmp = tempfile.mkstemp(prefix=".edit_image_", suffix=os.path.splitext(target)[1],
                                   dir=folder)
        try:
            with os.fdopen(fd, "wb") as fh:
                im.save(fh, format=fmt, **kwargs)
            os.replace(tmp, target)
        except BaseException:
            try:
                os.remove(tmp)
            except OSError:
                pass
            raise
    else:
        try:
            with open(target, "xb") as fh:
                im.save(fh, format=fmt, **kwargs)
        except FileExistsError:
            raise EditError(f"{target} appeared while the image was being edited; "
                            "nothing was overwritten.") from None
        except BaseException:
            try:
                os.remove(target)
            except OSError:
                pass
            raise
    return os.path.getsize(target)


def edit_file(source, operations, save_path="", overwrite=False):
    """The whole edit: check, open, apply, save. Returns a dict —
    {"path", "format", "size", "source_size", "bytes", "notes"} — or raises
    EditError with a sentence for the model (nothing written then)."""
    raw = str(source or "").strip()
    if not raw:
        raise EditError("no path given.")
    source = os.path.expanduser(raw)
    if os.path.isdir(source):
        raise EditError(f"{source} is a folder, not an image file.")
    if not os.path.isfile(source):
        raise EditError(f"file not found: {source}")
    if os.path.getsize(source) > MAX_SOURCE_BYTES:
        raise EditError(f"{source} is over {MAX_SOURCE_BYTES // (1024 * 1024)} MB.")
    steps = parse_operations(operations)
    target, replaces = output_path(source, save_path, bool(overwrite))
    fmt = save_format(target)
    try:
        from PIL import Image, ImageOps
    except ImportError:
        raise EditError("Pillow is not installed (pip install pillow).") from None
    try:
        with Image.open(source) as opened:
            if getattr(opened, "n_frames", 1) > 1:
                raise EditError(f"{os.path.basename(source)} has {opened.n_frames} frames "
                                "(an animation or a multi-page file); only single-frame "
                                "images are edited.")
            opened.load()
            src_size = opened.size
            try:
                orientation = opened.getexif().get(0x0112, 1)
            except Exception:
                orientation = 1
            turned = orientation not in (None, 1)
            im = ImageOps.exif_transpose(opened)
            metadata = kept_metadata(im)
    except EditError:
        raise
    except Exception as e:
        raise EditError(f"could not read {source} as an image ({e}).") from None
    # Pillow MAPS an uncompressed grey file into memory and keeps it mapped for
    # as long as the opened image's NAME is bound, closed or not. On Windows a
    # mapped file cannot be replaced: `overwrite` of a grey TIFF failed with
    # "Access is denied" (2026-12-12). `im` is a copy with pixels of its own.
    del opened
    # A deep grey picture's white, read once, before a step can ring past it.
    white = white_of(im) if is_deep_grey(im) else None
    im, notes = apply_operations(im, steps, white)
    # Only what kept_metadata() chose goes back, passed explicitly on save
    # (never the image's own info, which a plugin may write on its own).
    im.info.pop("exif", None)
    im.info.pop("icc_profile", None)
    written = write_image(im, target, fmt, replaces, metadata, white)
    if turned:
        notes.insert(0, "EXIF orientation applied first")
    return {"path": target, "format": fmt, "size": im.size, "source_size": src_size,
            "bytes": written, "notes": notes, "replaced": replaces}

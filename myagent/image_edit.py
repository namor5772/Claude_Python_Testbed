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
  hold the whole picture and fills the corners.
- Every operation is checked before the file is opened, and the whole list
  before anything is written: a bad step means no file at all.
- Crop and resize numbers are pixels of the image AS IT STANDS at that step,
  at FULL size — not of a downscaled preview the model may have been shown.
"""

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
        else:                                   # grayscale, auto_contrast
            steps.append({"op": op})
    return steps


def _fill_for(im):
    """The colour a non-right-angle rotation fills the new corners with:
    transparent where the image can hold it, white otherwise."""
    if im.mode in ("RGBA", "LA", "PA"):
        return (255, 255, 255, 0) if im.mode == "RGBA" else (255, 0)
    if im.mode == "L":
        return 255
    if im.mode == "1":
        return 1
    return (255, 255, 255)


def apply_operations(im, steps):
    """Apply checked steps to a Pillow image. Returns (image, notes): one
    short line per step saying what it did. Raises EditError for a step the
    image cannot take (a crop outside it)."""
    from PIL import Image, ImageEnhance, ImageFilter, ImageOps

    notes = []
    for index, step in enumerate(steps, 1):
        op = step["op"]
        if op in ("brightness", "contrast", "saturation", "sharpness", "blur",
                  "auto_contrast") and im.mode not in ("RGB", "RGBA", "L"):
            im = im.convert("RGBA" if "A" in im.mode or "transparency" in im.info else "RGB")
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
                im = im.rotate(anticlockwise, resample=Image.BICUBIC, expand=True,
                               fillcolor=_fill_for(im))
            way = "clockwise" if step["degrees"] > 0 else "anticlockwise"
            notes.append(f"rotated {abs(step['degrees']):g} degrees {way} "
                         f"-> {im.size[0]}x{im.size[1]}")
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
            im = im.resize((width, height), Image.LANCZOS)
            notes.append(f"resized {w}x{h} -> {width}x{height}")
        elif op == "grayscale":
            im = im.convert("LA" if "A" in im.mode else "L")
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
            notes.append(f"{op} x{step['factor']:g}")
        elif op == "blur":
            im = im.filter(ImageFilter.GaussianBlur(step["radius"]))
            notes.append(f"blurred, radius {step['radius']:g}")
        elif op == "auto_contrast":
            if im.mode == "RGBA":
                alpha = im.getchannel("A")
                im = ImageOps.autocontrast(im.convert("RGB"))
                im.putalpha(alpha)
            else:
                im = ImageOps.autocontrast(im)
            notes.append("auto contrast")
    return im, notes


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


def _ready_for(im, fmt):
    """The image in a mode the format can store. JPEG has no transparency:
    a transparent picture is laid on white, not on black."""
    from PIL import Image

    if fmt == "JPEG":
        if im.mode in ("RGBA", "LA", "PA") or (im.mode == "P" and "transparency" in im.info):
            rgba = im.convert("RGBA")
            back = Image.new("RGB", rgba.size, (255, 255, 255))
            back.paste(rgba, mask=rgba.getchannel("A"))
            return back
        if im.mode not in ("RGB", "L", "CMYK"):
            return im.convert("RGB")
    elif fmt == "BMP" and im.mode not in ("RGB", "L", "1", "P"):
        return im.convert("RGB")
    elif fmt == "GIF" and im.mode not in ("P", "L", "1"):
        return im.convert("RGBA").quantize() if "A" in im.mode else im.convert("RGB").quantize()
    elif im.mode == "CMYK" and fmt in ("PNG", "WEBP"):
        return im.convert("RGB")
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
    if mode in ("1", "L", "LA", "I", "I;16", "F"):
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


def write_image(im, target, fmt, replaces, metadata=None):
    """Save `im` to `target`: a new file exclusively, a replaced one through a
    temporary file moved over it. `metadata` is kept_metadata()'s triple.
    Returns the bytes written."""
    im = _ready_for(im, fmt)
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
    im, notes = apply_operations(im, steps)
    # Only what kept_metadata() chose goes back, passed explicitly on save
    # (never the image's own info, which a plugin may write on its own).
    im.info.pop("exif", None)
    im.info.pop("icc_profile", None)
    written = write_image(im, target, fmt, replaces, metadata)
    if turned:
        notes.insert(0, "EXIF orientation applied first")
    return {"path": target, "format": fmt, "size": im.size, "source_size": src_size,
            "bytes": written, "notes": notes, "replaced": replaces}

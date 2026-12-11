# `edit_image` — an image file edited in one call (2026-12-11)

## Why

The user asked whether Paint 3D can rotate an image (it can, behind a selection, and a 90-degree
turn of a non-square picture clips it unless the canvas is resized by hand), then whether an AI
could drive Paint 3D. Paint 3D has no API, no scripting and no command line; the only way in is
screenshots and clicks (or the accessibility tree), slow and fragile, and Microsoft has
discontinued the app. An edit made on the FILE is exact. The user asked for such a tool, fully
integrated, and for an argued decision on where it belongs.

## Where it belongs — the Desktop group (argued by me; the user confirmed it the same day: "leave it in Desktop")

Considered: a new group with its own checkbox, the always-on File tools, the Desktop group.

- The reasons Physical got a box of its own (2026-09-21) were consent (a camera sees the room),
  a photo being no click surface, and a new dependency. None holds here: a file write carries
  the trust of the always-on `write_file`, and Pillow is already used by screenshots and
  `view_image`.
- `view_image` is in Desktop by the user's own placement (2026-10-13: "the Desktop group, not a
  new one"). Editing an image without being able to look at one is half a workflow; the two sit
  together behind one box.
- A new box would be an eleventh toggle in MyAgent's editor and SelfBot's toolbar (ten already
  pushed the editor's default width from 900 to 960), with its key in every saved entry, the
  applied snapshot, `manage_instructions`, SelfBot's prompt bundle and a count-pinned scan — and
  every existing instruction would start with it off.
- The File tools are on in every run of every instruction and provider; a nested schema there
  is paid for by runs that never touch an image.

If the user wants a box of its own after all, the tool moves as one unit: the schema, the
dispatch tuple and `test_surface.py`'s list.

## What it does

`edit_image(path, operations, save_path?, overwrite?)` — the steps run in order, each an object
with an `op`: `rotate` (`degrees`, CLOCKWISE), `flip` (`direction` horizontal / vertical),
`crop` (`left` `top` `right` `bottom`), `resize` (`width` and / or `height`; one alone keeps the
proportions), `grayscale`, `brightness` / `contrast` / `saturation` / `sharpness` (`factor`, 1 =
unchanged), `blur` (`radius`), `auto_contrast`. The result comes back as `view_image` returns a
file — the picture, resized to the provider's limit, and its full size — so the model can check
its own work.

The rules (all in `myagent/image_edit.py`, pure; `desktop_mixin.do_edit_image` is the tool):

- **The source is kept.** No `save_path`: `<stem>_edited<ext>` beside it, `_edited_2`, `_3`, …
  when taken. A taken `save_path` is refused. `overwrite: true` replaces a file (the source, or
  the `save_path`), through a temporary file moved over it, so a failed save leaves it whole. A
  new file is created exclusively (`"xb"`).
- **Nothing is written on a bad step**: every step is checked before the file is opened, and a
  step the image cannot take (a crop reaching outside it) refuses the whole edit.
- **Clockwise degrees.** Paint's "rotate right" is +90; Pillow's angles are anticlockwise, and the
  module converts. A multiple of 90 is an exact transpose that turns the canvas with the picture,
  which is the clipping Paint 3D causes. Any other angle grows the canvas to hold the whole
  picture; its new corners are white for an opaque picture and transparent where the picture
  has an alpha channel (corrected 2026-12-12 — this line said "corners transparent, or white in
  a JPEG": the section on the rotation's corners, below).
- **Full-size pixels.** Crop and resize numbers refer to the image as it stands at that step, at
  full size, not to the downscaled preview the model may have seen (1568 px long edge on
  Anthropic). The description says so and every result states both sizes.
- **EXIF orientation** is applied first. The rest of the EXIF (camera, date taken, GPS) is
  written back without the orientation tag (a viewer would turn the picture a second time) and
  without the stored pixel width and height (stale after a crop). The colour profile (a phone's
  Display P3) is kept while the result stays in its colour family; a grey result of a colour
  photo drops it, because an RGB profile on grey pixels is invalid. BMP and GIF keep neither.
  (The first commit of the day dropped the whole EXIF block and the profile; a review asked what
  a JPEG round trip loses, and a wide-gamut photo would have shifted colour.)
- A transparent picture saved as JPEG lies on white, and one saved as GIF keeps its
  transparency in one clear palette entry (since 2026-12-12, below); a multi-frame file (an
  animated GIF, a multi-page TIFF) is refused; the format follows the extension (`.jpg .jpeg
  .png .bmp .gif .webp .tif .tiff`; none = the source's).
- **Not a click surface**: the result's text opens with `FILE_IMAGE_MARKER` (the edit's summary
  follows the preview's own text) and holds no parenthesised size (pinned against the
  translators' own `_SCREENSHOT_DIMS_RE`), and the screenshot
  pipeline's state is never touched.
- No confirmation (as `write_file`); not parallel-safe (it writes).

Wiring: the schema in `constants.DESKTOP_TOOLS` after `view_image`, its op enum built from
`constants.IMAGE_EDIT_OPERATIONS` (the tuple the module's guard uses); `edit_image` in the Desktop
tuple of `_execute_tool` in MyAgent and in SelfBot, with a branch beside `view_image`'s. The MCP
server needed no change: its catalogue is `_get_tools()`, now 105 tools.

## The text step (later the same day)

Asked for once the user had read the list of what the tool can do; I had left text out at first because fonts differ between machines. Pillow 12 carries a scalable font of its own (Aileron), so the default looks the same on Windows and on the Mac, and `font` reaches a system font when one is wanted.

- **text** — a caption, label, date or watermark drawn on the picture: placed by a named position (nine: corners, edges, centre; set in by `margin`) or by `x` / `y`; `size` (default 1/15 of the shorter side), `color` (names or hex, `#ffffff80` half transparent; default white), `outline` (default a black edge, `none` for none) and `outline_width`, an optional `background` box, `font` (a system font file by name — `arial`, `arialbd`, `segoeui` — or a path; default Pillow's own scalable font, the same on every machine), `\n` for more lines.
- Drawn on a transparent layer laid over the picture: a transparent colour blends, a grey picture stays grey (with grey text), a transparent picture keeps its clear parts.
- `x` / `y` are the top-left of the text's box, in full-size pixels at that step; the letters' ink starts a few pixels inside it (the font's side bearing).
- Checked before the file is opened: the text (1 to 1,000 characters), position or x / y (not both), the colours, the font (a name that does not load refuses the edit), the size (4 to 2,000), the outline width, the margin.
- Text wholly outside the picture is refused; partly outside is drawn, cut off, and the note says `PARTLY OUTSIDE`.
- The note echoes the caption with its parentheses as brackets: a caption `(1920x1080)` would otherwise read as a screenshot's size to the translators.
- The default font covers Latin letters; another script needs a font named (e.g. `segoeui` on Windows). Emoji are not drawn in colour.

Verified: 15 tests (`TextTests`: the positions, the margin, x / y, the defaults, transparency, the band, whole-pixel boxes, modes kept, outside refused or noted, a step after a rotation, a system font, twelve refusals that write nothing, the echoed caption, the schema), a look at a rendered sample of every option, and a live `claude-haiku-5-5` run that turned a plain request (a yellow caption on a dark see-through band, a small white watermark top-right) into one call that drew exactly that — US$0.0009, checked by eye.

## Verified (Windows, 2026-12-11)

- `tests/test_edit_image.py` (44 tests with the text step), a real dispatch through SelfBot in
  `tests/test_selfbot_tool_parity.py`, `tests/test_surface.py`'s Desktop list,
  `tests/test_view_image.py` (the pair at the list's end); the whole suite, 142 modules / 3,257
  tests with the text step, OK; ruff: the 44 baseline findings, none new.
- A real headless run through a scratch share: `claude-haiku-5-5` (thinking off), asked to turn a
  landscape JPEG to portrait and make it grey, keeping the original, called `edit_image` once
  with both steps. It read the preview and correctly reported a 400x800 result with the marker
  square now in the top-right corner (the pixels agree). Two calls, US$0.0024; the original was
  untouched.
- The same run on `gpt-5.6-luna` (reasoning low; US$0.0030) and `gemini-3.8-flash` (thinking low;
  US$0.0113): both accepted the nested schema, made the same edit and read the preview, which
  those providers carry in a follow-up message, correctly. Gemini looked at the original with
  `view_image` first.
- The MCP server's catalogue lists `edit_image` (105 tools).

## The robot's twin (the same day)

At the user's request the tool was ported to the `robot` repository (commits `7845bed`, `2bb5a29` there): `robot/image_edit.py` with the same steps and rules, offered where Pillow is installed (on the Pi it comes with the YOLOE requirements). It is BLIND by the user's decision (the Pi shows no pictures): it answers in words only and sends no picture back. The Pi has no fonts, so `font` there takes a file path. A fault found in either `image_edit.py` is likely in the other.

## The rotation's new corners: two faults (2026-12-12)

The user asked what the tool does. Rather than repeat this write-up I measured a rotation by 30
degrees in every image mode and saved format, and two things were not as written here. The user
asked for both to be fixed.

- **A CMYK picture's new corners were BLACK.** `_fill_for` gave every mode it does not name
  RGB's white, `(255, 255, 255)`. CMYK counts ink: Pillow reads that as full cyan, magenta and
  yellow and pads it with full black. CMYK's white is no ink, `(0, 0, 0, 0)`, now a case of its
  own. It reached a print-ready CMYK JPEG or TIFF turned by an angle that is not a multiple of
  90, whatever the result was saved as.
- **The schema promised corners an opaque picture does not get.** `degrees` said "corners
  transparent, or white in a JPEG", and so did this write-up. The fill follows the picture's
  MODE at that step, not the format it is saved in: a photo turned 30 degrees and saved as PNG
  has white corners. The behaviour is as it was; the description now says what a saved file
  holds — "The new corners are white for an opaque picture (a photo); for one with an alpha
  channel they are transparent if the result is saved as PNG, WebP, TIFF or GIF, and white
  otherwise. A GIF or 8-bit PNG may get transparent corners too." (GIF joined that list later
  the same day, when a GIF result began to keep its transparency: the next section.)

Measured on saved files (Pillow 12.1.1), the picture being what it is AT the rotate step —
the table as it stands after the GIF fix of the next section, every cell measured again;
until then GIF stood in the right-hand column:

| The picture | Saved as PNG, WebP, TIFF or GIF | Saved as JPEG or BMP |
|---|---|---|
| Opaque — RGB, grey, 1-bit, CMYK | white | white |
| With an alpha channel — RGBA, grey with alpha | transparent | white |
| Still a palette image (a GIF, an 8-bit PNG) | transparent | white |
| A palette image an earlier step made RGB or grey | white | white |

The description's "may" is the two palette rows. A palette image is made RGBA for the turn, so
its corners are transparent, unless an earlier step converted it first: an opaque one becomes
RGB at a resize, an enhancement, a blur, an auto contrast or a text step (a flip and a crop
leave it a palette image), and `grayscale` makes any palette image plain grey.

Found by the same measuring and LEFT — not asked for:

- YCbCr and LAB pictures (a rare TIFF) get coloured corners, pink and orange, from the same RGB
  triple (seen on pictures made in memory); `(255, 128, 128)` is white in both.
- 16- and 32-bit grey pictures (modes I;16, I and F — a scan, a depth map) are refused off the
  right angles with Pillow's own sentence ("color must be int or single-element tuple"; for F,
  "must be real number, not tuple"), nothing written. A fill that fits would not be enough:
  Pillow's bicubic rotation returned 65322 at the centre of an I;16 picture that was 20000
  throughout, so the refusal is the safer of the two.
- A transparent GIF saved as GIF lost ALL its transparency, not only the corners', after a
  step that makes it RGBA: a rotation off the right angles, a resize, an enhancement or a text
  step (2,000 clear pixels before, none after; a flip, a crop and a 90-degree turn kept them,
  and so did saving the result as PNG). The GIF save dropped the alpha it was handed. FIXED
  later the same day at the user's word: the next section.
- CORRECTED later the same day: this list first said that `grayscale` drops a palette
  picture's transparent colour. It does not. Counted on saved files, all 2,000 clear pixels
  are there as PNG, GIF and WebP (in the PNG and the GIF with no alpha channel, as a
  transparent grey level or palette entry; the WebP comes out RGBA). They are gone as TIFF
  and, as in any JPEG, as JPEG; BMP was not measured. The first note had read the mode and a
  white corner and had not counted the clear pixels; the count was made when the robot's twin
  was measured.
- The robot's twin held both faults (`_corner_fill` in `robot/image_edit.py`, the `degrees`
  line of `robot/tools.py`, `docs/claude/pictures.md`). Left at first, because that
  repository's model-facing text is shown to its owner before it is changed; fixed there later
  the same day at the user's word (robot commit `c8a035a`), its `degrees` line in the words
  the user had been shown. Measured in that repository's own venv before the change (Pillow
  13.0.0): the same results as here.

Verified: `tests/test_edit_image.py`, 49 tests. The five new ones are `CornerTests` (a CMYK
picture in memory, as a TIFF whose corner is exactly no ink, as a JPEG, and saved as PNG; an
opaque picture as PNG, JPEG, BMP, TIFF and WebP, grey and 1-bit too; an alpha channel kept in
PNG / WebP / TIFF and laid on white in JPEG / BMP / GIF; the palette "may") and the
description's wording; the two for the faults failed before the fix. The whole suite, 142
modules / 3,262 tests, OK; ruff at its 44.

## A GIF result keeps its transparency (2026-12-12, later the same day)

Found by the measuring above and fixed at the user's word ("fix the transparent GIF issue in
both repos").

- **The fault.** A result saved as GIF went through a bare `quantize()`, which drops the
  alpha. So a GIF with a transparent colour came back SOLID after any step that had made it
  RGBA — a turn off the right angles, a resize, an enhancement, a blur, text — and a PNG with
  an alpha channel saved as `.gif` lost its transparency too. The steps that leave a GIF a
  palette image (a flip, a crop, a 90-degree turn) were never affected.
- **The fix** (`_gif_with_clear`, the GIF branch of `_ready_for`). A GIF has no partial
  transparency: one palette entry is clear, the rest are solid. The picture gets up to 255
  colours and one more entry, the clear one, for every pixel less than half opaque
  (`GIF_CLEAR_BELOW`, 128). A picture with nothing clear is written as before, with no clear
  entry.
- **Why the clear entry is appended, not a fixed 255.** The fixed index was tried first and
  was wrong on a large picture: Pillow's GIF writer tidies the palette of a small picture
  only, and at 800x600 in two colours the file's colour table had 4 entries while its
  transparent index said 255. Pillow read that back; a stricter reader need not. Appended
  after the picture's own colours, the index is inside the table at every size tried (200x100,
  800x600, 1600x1200).
- **Pillow's own way was tried too** (the RGBA picture handed to its GIF writer): it keeps the
  fully clear pixels and leaves a half-clear one solid, with no rule to state.
- **What follows from it.** The new corners of a turn are transparent in a GIF result too,
  for a picture with an alpha channel and for one that is still a palette image at that step:
  an opaque GIF turned by 30 degrees and saved as GIF now has clear corners where it had white
  ones. The schema's `degrees` names GIF beside PNG, WebP and TIFF, its other words unchanged.

Measured on saved files after the fix (Pillow 12.1.1), a GIF of 2,000 clear pixels saved as
GIF again: a flip, a crop and a 90-degree turn 2,000, as before; brightness, auto contrast,
text and grayscale 2,000; a blur of radius 2 1,997; a resize to half the size 500; a turn by
30 degrees 24,111, the four corners and the patch. A PNG whose alpha channel holds 1,200
clear pixels, saved as `.gif`: 1,200.

Found by that measuring and LEFT, not asked for: a picture with clear pixels saved as BMP
shows the colour that lay under them (a BMP has no transparency and, unlike a JPEG, the
picture is not laid on white). The new corners of a turn are white there only because the
colour under them is white.

Verified: `tests/test_edit_image.py`, 56 tests. The seven new ones are `GifTransparencyTests`
(every clear pixel kept after brightness and text; the patch after a resize and a turn by 30
degrees; the steps that leave a GIF a palette picture, as before; a PNG with an alpha channel
saved as `.gif`; the cut at half opaque; a solid picture written with no clear entry; a large
picture of few colours, its clear entry inside the file's colour table), and the two corner
tests that had pinned a GIF's corners white now pin them clear. Eight tests failed before the
fix: five of the seven, the two corner tests and the description's. The whole suite, 142
modules / 3,269 tests, OK; ruff at its 44.

The robot's twin was given the same fix the same hour (robot commit `d85b548`: its
`_gif_keeping_clear`, written afresh there), and measured in that repository's own venv after
the change (Pillow 13.0.0): the same figure in every cell above.

## Open

- macOS unrun (nothing platform-specific is expected: Pillow only).
- SelfBot has not been run with it live; its dispatch is tested on a real file through its own
  `_execute_tool`.
- xAI, Moonshot and Ollama unrun (the text-only families among them cannot see the preview; the
  edit itself does not depend on it).
- Known, left: on the hoisting providers the hint above the preview names its tool as
  `view_image` (`camera_aware_hint` knows the kind "file", not which tool made it). Harmless:
  the hint's point, "a file, not the screen", is right.
- An MCP server that is already running keeps the catalogue and the descriptions it started
  with — the 2026-12-12 wording of `degrees` included — until Claude Code reconnects it (`/mcp`)
  or restarts it.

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
- A transparent picture saved as JPEG or BMP lies on white (a BMP since 2026-12-12, below),
  and one saved as GIF keeps its transparency in one clear palette entry (since that day,
  below); a multi-frame file (an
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
  triple (seen on pictures made in memory); `(255, 128, 128)` is white in both. FIXED later
  the same day: "The three things that had been left", below.
- 16- and 32-bit grey pictures (modes I;16, I and F — a scan, a depth map) are refused off the
  right angles with Pillow's own sentence ("color must be int or single-element tuple"; for F,
  "must be real number, not tuple"), nothing written. A fill that fits would not be enough:
  Pillow's bicubic rotation returned 65322 at the centre of an I;16 picture that was 20000
  throughout, so the refusal is the safer of the two. FIXED later the same day, by turning a
  32-bit copy: "The three things that had been left", below.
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
colour under them is white. FIXED later the same day: "The three things that had been left",
below.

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

## The three things that had been left (2026-12-12, later still)

The user, on reading the list of what was found and left: "do the suggested fixes in both
repos". Each was measured again first, on files, in both repositories' venvs.

- **Clear pixels in a BMP lie on white.** A BMP has no transparency, and the picture was not
  laid on white as a JPEG is: the colour under the clear pixels showed (blue, in the test
  picture). The measuring also showed the JPEG's own rule had two holes: a grey or RGB picture
  whose transparency is a transparent COLOUR, not an alpha channel, kept that colour in a JPEG
  too. One test now serves both formats — `_may_be_clear`: an alpha channel, or a
  `transparency` in the picture's info — and one helper lays the picture on white
  (`_on_white`). A solid palette picture is still a palette BMP, a solid grey one still grey.
  A JPEG of a grey picture with a transparent grey level is RGB now, as one with an alpha
  channel always was.
- **LAB and YCbCr corners are white.** White in both models is full lightness with the two
  colour axes at rest, `(255, 128, 128)`; RGB's `(255, 255, 255)` there is orange and pink. A
  LAB TIFF goes through the whole tool. A YCbCr TIFF does only where Pillow opens one as
  YCbCr: Pillow 13.0.0 (the robot's) does, Pillow 12.1.1 (this repository's) opens the YCbCr
  TIFF it has itself written as RGB and then cannot read it, which the tool reports as a file
  it could not read. A JPEG opens as RGB in both.
- **16- and 32-bit grey pictures turn by any angle.** The refusal came from the fill, an RGB
  triple. For 16 bits a fill that fits is not enough, as noted above: Pillow's bicubic turn
  garbles the pixels. A 32-bit copy is turned and brought back, which clips to 16 bits — back
  to the SAME mode, because a detour through plain `I;16` turned a big-endian picture
  (`I;16B`, a TIFF written on such a machine) to 255. Its corners are 16-bit white, 65535. The
  32-bit modes, I and F, have no white of their own: the corners take the picture's own
  lightest value. That is MY decision, unreviewed; my reason is that the largest number such
  a format holds would dwarf the picture's own values. (SUPERSEDED later the same day at the
  user's word — the white of the picture's kind, 65535 or 1.0: "A 32-bit picture's white is
  its kind's", below.)

Measured on files after the change: a 16-bit PNG, a 16-bit TIFF and a big-endian 16-bit TIFF
of 20000 throughout, turned by 30 degrees, are 20000 in the middle and 65535 in the corners,
in their own mode; a 32-bit integer and a 32-bit float TIFF keep their middle (20000, 0.25)
and have their lightest value (60000, 0.75) in the corners. The five clear pictures (an alpha
channel, grey with alpha, a palette colour, a grey level, an RGB colour) are white where they
were clear, as BMP and as JPEG.

Found by this measuring and LEFT — none of it was asked for, and the first is the largest
thing this tool does wrong. (All four FIXED later the same day at the user's word: the next
section.)

- **A 16- or 32-bit grey picture is turned WHITE by every step that makes it 8-bit**:
  `grayscale`, the four enhancements, `blur`, `auto_contrast` and `text` — and by saving it as
  JPEG, BMP, WebP or GIF. (A float picture between 0 and 1 turns black.) Pillow clips where it
  should scale: 20000 of 65535 becomes 255. Only the steps that keep the mode — a flip, a
  crop, a resize, a turn — and a TIFF result (a PNG too, for 16 bits) keep the picture. **The
  preview the model is sent is white as well**, `view_image`'s of such a file included: the
  file is right and the picture shown of it is blank.
- **`overwrite` of an uncompressed grey TIFF fails on Windows** ("Access is denied", nothing
  replaced, the temporary file removed): measured for 8-bit and 16-bit grey; an RGB and a
  float TIFF were replaced. Pillow maps such a file into memory and keeps it mapped while the
  NAME of the opened image is bound, closed or not; `edit_file` still holds that name when it
  moves the result over the source. Dropping the name before the move releases the file
  (tried in a probe, not in the tool).
- LAB has more faults than its corners: `grayscale` raises, a PNG result raises ("cannot
  write mode LAB as PNG"), and an enhancement gives the picture an alpha channel, because
  `"A" in im.mode` is true of "LAB".
- A grey PNG's transparent grey level is dropped by an enhancement (measured for brightness:
  the result has no clear pixels); and Pillow 13 refuses to write a 32-bit integer picture as
  PNG, where 12.1.1 wrote 16 bits.

Verified: `tests/test_edit_image.py`, 64 tests, eight of them new — `OnWhiteTests` (the five
ways of being clear, as BMP and as JPEG; a solid picture saved as it always was),
`DeepGreyTests` (the three 16-bit files; the two 32-bit ones; a right angle as it was) and
three in `CornerTests` (LAB and YCbCr in memory, a LAB TIFF, a YCbCr TIFF, skipped where
Pillow does not read one back). Five tests failed before the change. The whole suite, 142
modules / 3,277 tests, OK (12 skipped, the YCbCr TIFF among them); ruff at its 44.

The robot's twin was given the same three fixes (robot commit `a91e4d3`), measured in its
own venv first. There the YCbCr TIFF does reach the tool (Pillow 13.0.0), and its corners are
white. On the Pi, `overwrite` of a 16-bit TIFF replaced the file: that fault is Windows'.

## What that last measuring found, fixed (2026-12-12, the day's last)

The user, on the list above: "fix the found and left items in both repos".

- **A deep grey picture is scaled to 8 bits, never clipped.** Pillow's own conversion of a 16-
  or 32-bit grey picture to 8 bits cuts every value over 255 off at white. `grey8` scales
  instead, the picture's white becoming 255 (16 bits through a 32-bit copy, in both byte
  orders). It serves three places:
  - the steps that work on 8-bit pixels — brightness, contrast, sharpness, blur, auto contrast
    and text — which make the picture 8-bit grey and say so in their note: "brightness x1.1
    (the 16-bit picture made 8-bit for it)";
  - the 8-bit formats: JPEG, BMP, GIF and WebP;
  - the PREVIEW (`do_view_image`): `view_image` of a 16-bit scan, and `edit_image`'s picture
    of one, show the picture and not a white sheet.

  `grayscale` and `saturation` have nothing to do on a grey picture and leave it, and its
  depth, alone ("grayscale: the picture is grey already, nothing to do"). TIFF keeps the
  depth and PNG keeps 16 bits; a 32-bit whole-number picture is written as a 16-bit PNG, cut
  off at 65535, which Pillow 12.1.1 did by itself and Pillow 13 refuses to do.
- **A 32-bit picture's white is read once.** It has none of its own, so it is the lightest
  value the picture holds (the decision of the section above) — WHEN IT IS OPENED. A turn or a
  resize rings past that value (60000 became 71177); read again after one, the white would
  have moved and the whole picture gone darker. `edit_file` reads it and hands it to the steps
  and to the save. MY decision, unreviewed. (SUPERSEDED later the same day for a picture
  within its kind's white; still so for one beyond it: "A 32-bit picture's white is its
  kind's", below.)
- **`overwrite` of a grey TIFF works on Windows.** `edit_file` drops the opened image's name
  before the steps, which releases Pillow's mapping of the file.
- **LAB.** `"A" in im.mode`, the module's test for an alpha channel in four places, is true of
  "LAB"; `_has_alpha` names the three modes that have one. `grayscale` goes by way of RGB
  (Pillow has no other way from LAB to grey), an adjustment and text make the picture RGB with
  no alpha channel, and a PNG or WebP result is made RGB, a YCbCr picture's too.
- **A transparent COLOUR survives.** A grey or RGB PNG can be clear by a colour (its tRNS)
  with no alpha channel. The item on the list was brightness dropping it. Measured, text and
  auto contrast dropped it too, and a resize, a turn off the right angles and a blur smeared
  it — so I WIDENED the fix to all of them: before any step that changes or resamples the
  pixels the picture gets a real alpha channel (`_alpha_for_key`), and the result is grey
  with alpha, or RGBA. A flip, a crop and a right angle keep the colour as it was.

Measured on files after the change (Pillow 12.1.1). A 16-bit PNG of 20000 with a square of
60000 is 77 and 233 after brightness, contrast and sharpness at 1, a blur and text, and as
JPEG, BMP, GIF and WebP; a 32-bit picture of 20000 and 60000 (or 0.25 and 0.75) is 85 and
255. Turned by 30 degrees and then brightened, or saved as JPEG, a 32-bit picture's corners
are 255 and its middle 85. The tool's preview of a turned 16-bit PNG is 77 in the middle and
255 in the corners, where it was 255 throughout. The two PNGs clear by a colour keep all
1,200 clear pixels through brightness, auto contrast and text, keep the block's area through
a resize (300 pixels less than half opaque) and a blur, and get clear corners from a turn. A
LAB TIFF is grey 74 after `grayscale`, RGB after brightness and text, and RGB as PNG.

A probe after the commit, on pictures larger than the preview's cap, found the preview of a
32-bit one a little dark (78 for 85): `do_view_image` resized first and scaled afterwards, and
the resize had rung past the picture's lightest value. It now scales BEFORE it resizes (a
second commit the same hour); 16 bits, whose white is fixed, were right either way, in both
byte orders.

LEFT, measured, none of it on a list. (All three FIXED later the same day at the user's
word: "The three things left, fixed", below.)

- A 32-bit FLOAT picture cannot be saved as PNG (Pillow's "cannot write mode F as PNG", as
  always); TIFF holds it.
- A 32-bit picture's white is read once per CALL. A file that a turn or a resize has run
  through holds the overshoot, so the preview of that file, and any later call on it, reads a
  lighter white from it: `edit_image`'s preview of a 32-bit TIFF turned by 30 degrees is 74
  in the middle and 223 in the corners, where the same result saved as JPEG is 85 and 255.
- A 16-BIT grey PNG whose transparency is a transparent grey level loses it in a step that
  needs 8 bits: the level stays in 16-bit terms on the 8-bit picture and matches nothing. A
  flip keeps it.

Verified: `tests/test_edit_image.py`, 78 tests, 14 of them new — six in `DeepGreyTests`,
`ReplaceTiffTests`, three in `LabTests`, three in `KeyedTransparencyTests` and the preview in
`ToolTests` — and two new in `tests/test_view_image.py` (a 16-bit picture shown scaled; a
16-bit and a 32-bit picture over the cap). Thirteen tests failed before the change, and the
over-cap one before the second commit. The whole suite, 142 modules / 3,293 tests, OK (12
skipped); ruff at its 44.

The robot's twin was given the same fixes (robot commit `94d8734`), with comments of its own.
It has no preview to mend: its `edit_image` answers in words, and its `view_image` sends a
file's own bytes. On the Pi the tool gave the figures above on made-up pictures: 77 and 233
for a 16-bit PNG after brightness and as JPEG, 85 and 255 for a 32-bit picture turned and
saved as JPEG, all 1,200 clear pixels of a PNG clear by a colour after brightness, grey 74
for a LAB TIFF.

## The three things left, fixed (2026-12-12, after that)

(Three figures in this section moved later the same day, when a 32-bit picture's white
became that of its kind — the last section: a float picture of 0.25 and 0.75 saved as PNG
is 16384 and 49151, a turned 32-bit picture holds 65535 or 1.0 at most, and what was 85 and
255 is 77 and 233.)

The user, on the list above: "fix the remaining left items in both repos".

- **A picture of 32-bit fractions can be saved as PNG.** A PNG holds whole numbers of at most
  16 bits, so the picture is scaled, its white becoming 65535 (`_grey16`): 0.25 and 0.75 are
  21845 and 65535 in the file. Half is added before Pillow cuts the fraction off, which
  rounds; the way is by 32 bits, because straight to 16 Pillow gives 255 throughout. A
  picture with nothing above zero is black. A 32-bit WHOLE-NUMBER picture keeps its numbers
  there, as before, and is not scaled. MY decision, unreviewed: the fractions are scaled by
  the picture's white, as they are for the 8-bit formats.
- **A turn and a resize leave nothing lighter than a 32-bit picture's white**
  (`_cut_at_white`). Both ring past it, and the FILE kept the overshoot: a picture of 20000
  and 60000 held 66512 after a turn by 30 degrees and 69410 after a resize to one and a half
  times its size. Its white being the lightest value it holds, the preview of that file and
  every later call on it read a lighter white and showed the picture darker (76 and 230 for
  85 and 255). An 8- or a 16-bit picture is cut off at its white by its own type; a 32-bit
  one now is too, with `ImageMath`'s `min` — `Image.point` takes only a straight line in
  those modes, and `ImageChops` only 8 bits. What a step makes DARKER than the picture was is
  left, as in any picture (MY decision, unreviewed).
- **A 16-bit grey PNG's transparent grey level survives.** The level is a 16-bit number, and
  Pillow has no 16-bit grey with an alpha channel. `grey8` now finds the level's pixels
  BEFORE it scales and returns 8-bit grey with an alpha channel (mode LA), clear where they
  were; the level itself never travels on.

The item on the list was "a step that needs 8 bits". Measured, the same level was lost or
garbled in more places, and I WIDENED the fix to all of them:

- the 8-bit formats: a JPEG and a BMP showed the level's grey (194) where they lay a picture
  on white; a GIF and a WebP were solid;
- the PREVIEW: the level, carried on in the 8-bit picture's info, was written into the
  preview's PNG, where it names ANOTHER grey as transparent — its low byte, 50000 becoming
  grey 80 — while the pixels that were clear were shown solid;
- a resize and a turn off the right angles, which smeared the clear block (1,924 of 2,700
  pixels still clear after the one, 1,000 of 1,200 after the other). These two steps now make
  such a picture 8-bit too and say so in their note ("resized 200x100 -> 100x50 (the 16-bit
  picture made 8-bit for it)"), because nothing else keeps the clear part whole. **This
  reverses, for this one kind of picture, the rule that a resize and a turn keep the depth**:
  the clear part before the depth. MY decision, unreviewed — and with `overwrite` it replaces
  a 16-bit original with an 8-bit one.

A flip, a crop, a right angle and a PNG result keep the 16 bits and the level. A TIFF keeps
the 16 bits and has no place for the level (left: a TIFF has no transparent grey level, and
Pillow no 16-bit grey with alpha).

Found beside them by the same measuring, and fixed with them (not on the list either):

- **A picture clear by a transparent colour or palette entry was SOLID as TIFF** — a grey
  PNG, an RGB PNG, a GIF — **and the RGB one as WebP**, when no step had given it an alpha
  channel (a flip, a crop, a right angle). Both formats hold transparency as an alpha channel
  only, so the picture gets one on its way into them (`_with_alpha_channel`): a grey one is
  saved as grey with alpha, an RGB or a palette one as RGBA. A solid palette picture is the
  palette TIFF it always was.
- **An RGB PNG with a transparent colour could not be saved as GIF**: Pillow's GIF writer
  raised on it ("unsupported operand type(s) for &: 'tuple' and 'int'"), nothing written. It
  gets its alpha channel first and goes through `_gif_with_clear` like any other.

Measured on files after the change (Pillow 12.1.1, and 13.0.0 in the robot's venv with the
same figures). A float TIFF of 0.25 and 0.75 saved as PNG is 16-bit, 21845 and 65535. A
32-bit TIFF of 20000 and 60000 turned by 30 degrees holds 60000 at most, its preview is 85
in the middle and 255 in the corners, and a second call on it gives 85 and 255 as the first
did; resized to 300, 150 and 100 pixels wide it holds 60000 at most. The 16-bit PNG with a
transparent level keeps all 1,200 clear pixels through brightness, contrast, sharpness, auto
contrast and text, and as GIF and WebP; is white under them as JPEG and BMP; keeps the
block's area through a resize and a blur and gets clear corners from a turn. A grey and an
RGB PNG clear by a colour keep all 1,200 as TIFF, WebP and GIF.

**What this does not end.** (ENDED later the same day at the user's word: the next section.)
The overshoot is gone, but a 32-bit picture's white is still the
lightest value its FILE holds, and a crop or a shrink can move that. Measured afterwards on
a picture of 20000 with a lighter part of 60000 (the same with 0.25 and 0.75): with the
lighter part cropped away, one call that also saves as JPEG gives 85, while the saved TIFF's
own preview, and a second call on it, give 254 — a white sheet; a dot of 2 x 2 pixels shrunk
to a quarter of the size leaves 27645 as the lightest value, and the preview and the second
call give 184 for 85. A crop that keeps part of the lighter square gives 85 both ways. This
follows from the rule itself (the decision of "The three things that had been left"), and
only another rule would end it — one that does not depend on what the file holds, such as
1.0 for fractions that lie within 0 to 1 and 65535 for whole numbers within 16 bits. Not
built: the user's to decide.

Verified: `tests/test_edit_image.py`, 90 tests, 12 of them new — three in `DeepGreyTests`
(nothing lighter than the white after a turn and a resize; a later call on a turned file;
fractions as a 16-bit PNG, and a black one), two in `KeyedTransparencyTests` (TIFF, WebP and
GIF with no pixel-changing step; a palette picture's clear entry as TIFF), the six of
`DeepKeyTests` and the preview of a turned 32-bit picture in `ToolTests` — and one new in
`tests/test_view_image.py` (a 16-bit picture's transparent level shown clear, no `tRNS` in
the preview). Ten of the thirteen failed before the change; the other three pin what is
kept. The whole suite, 142 modules / 3,306 tests, OK (12 skipped); ruff at its 44.

The robot's twin was given the same fixes (robot commit `899b656`), with comments of its own
and no preview to mend. On the Pi its 81 image tests pass with deprecation warnings made
errors, the tool gave the figures above on made-up pictures (a float picture as a 16-bit PNG
of 21845 and 65535; a turned 32-bit picture holding 60000 at most, a second call on it 85
and 255; all 1,200 clear pixels of the 16-bit PNG after brightness and text, white under
them as JPEG and BMP, clear as GIF and WebP; all 1,200 of a grey and an RGB PNG as TIFF,
WebP and GIF), and its whole suite passes, 2,074 tests (robot commit `25710cd`).

## A 32-bit picture's white is its kind's (2026-12-12, the day's last)

The user, asked whether to change the rule so that a crop can no longer move the white:
"Yes".

**The rule.** `white_of` gives a 32-bit grey picture the white of its KIND
(`WHITE_OF_KIND`): 1.0 for fractions that go no higher than 1, and 65535 for whole numbers
that go no higher than that — the 16-bit white, so the same numbers look the same in 16 and
in 32 bits. It is no property of what a file holds, so nothing a step does can move it.
Until now EVERY 32-bit picture's white was the lightest value it held (my decision of "The
three things that had been left", which the user had seen and not overruled); that rule
remains only for a picture whose values go BEYOND its kind's white. In one line: the white of
its kind, or the lightest value where that is lighter.

Every reader of the white goes through `white_of` (the steps, the corner fill of a turn, the
8-bit formats, a float picture's PNG, the preview), so that function is the whole change.
`_cut_at_white` gets a second task: it keeps a picture WITHIN its kind. A picture that
reaches 65535 or 1.0 rings past it in a turn; saved so, the file would lie beyond its kind's
white, where the white is the lightest value again.

Measured on files, before and after (Pillow 12.1.1; 13.0.0 in the robot's venv gives the
same). "One call" also saves as an 8-bit picture; "second call" does that on the result
saved as TIFF.

| A 32-bit picture of 20000 / 60000 (0.25 / 0.75) | before: one call, second call | after |
|---|---|---|
| crop that leaves the lighter part out | 85, 254 — a white sheet | 77, 77 (63, 63) |
| shrink of a 2 x 2 lighter dot to a quarter | 85, 184 | 77, 77 (63, 63) |
| turn by 30 degrees; resize to one and a half | 85, 85 | 77, 77 (63, 63) |
| the tool's own preview of the flat crop | 254 throughout | 77 throughout |

**What follows from the rule, and changes how such pictures look:**

- A picture within its kind is no longer shown against its own lightest value: 20000 and
  60000 are 77 and 233, exactly as in a 16-bit picture (they were 85 and 255); 0.25 and 0.75
  are 63 and 191.
- The new corners of a turn off the right angles are 65535 or 1.0 (they were the picture's
  lightest value).
- A float picture saved as PNG is scaled by 1.0: 0.25 and 0.75 are 16384 and 49151 (they
  were 21845 and 65535).
- **A picture that uses a small part of its kind's range is shown DARK**, as a 16-bit one
  always was: a 32-bit depth map of 1000 and 4000 is 3 and 15 (it was 63 and 255), fractions
  of 0.01 and 0.04 are 2 and 10, and a mask of 0 and 1 is BLACK (it was 0 and 255) — in the
  preview, in the 8-bit formats and after a step that needs 8 bits.

**Auto contrast stretches a deep grey picture at full depth** — not asked for, and done
because the rule would otherwise have broken the tool's own way of making a dark picture
visible. `auto_contrast` made the picture 8-bit first and stretched it afterwards: a ramp of
256 values from 1000 to 4060, squeezed into 13 grey levels by the scaling, stayed 13 levels.
Under the old rule a 32-bit picture escaped that (194 levels, its white being its own
lightest value); a 16-bit one never did. `grey8(…, stretch=True)` now takes the darkest value
to 0 and the lightest to 255 on the deep numbers, before they are 8-bit: 256 levels for that
ramp in 32 bits, in 16 bits and in big-endian 16 bits, and a mask of 0 and 1 comes out black
and white. A flat picture has nothing to stretch and is scaled by its white. The note is the
one it had ("auto contrast (the 16-bit picture made 8-bit for it)").

**What this does not end** — MY decision, unreviewed. A picture whose values go BEYOND its
kind's white (fractions over 1, whole numbers over 65535) has no white but the lightest value
it holds: cut off at 1.0 or at 65535 it would be the white sheet that "deep grey is scaled,
never clipped" removed. For such a picture a crop can still move the white, and can even
carry the picture across the line: 20000 with a part of 200000 is 25 in one call, and with
that part cropped away the result holds nothing over 65535, is a picture OF its kind, and is
77 in a second call (0.25 with a part of 5.0: 12, then 63). A crop that keeps some of the
part gives 25 both ways. No rule read from the pixels can end this — any line drawn through
the values can be crossed by a crop — only a white written INTO the file (a TIFF tag, read
back by `edit_image` and `view_image`). Not built; pinned in a test so that changing it is a
decision.

Verified: `tests/test_edit_image.py`, 95 tests, and `tests/test_view_image.py`, 17 — six
more than before. The test of this task is in `DeepGreyTests`: a crop, a shrink, a turn and
a resize give a second call what the first call gave, in both modes (it took the place of
last round's "a later call on a turned file"). Beside it: a crop still moving the white of a
picture beyond its kind; the same numbers looking the same in 16 and in 32 bits; small
numbers dark and auto contrast at full depth (three kinds of ramp, a mask); the preview of a
flat crop in `ToolTests`; and the same numbers in 16 and in 32 bits through `view_image`.
Last round's "nothing lighter than its white" test, whose premise (the white is 60000) is
gone, became two: a picture AT its kind's white stays within its kind through a turn and a
resize, and a picture beyond it holds nothing lighter than its lightest value. Nine tests
pinned figures the rule moves (85 and 255, the corners, the float PNG) and were changed by
measurement; the three whose point is the read-once white and the overshoot now use a
picture beyond its kind (200000 and 600000), where that still matters, and keep their
figures. Against the code as it was, the new tests fail as measured: a crop (85, 254), a
shrink (85, 184), 13 grey levels from auto contrast on a 16-bit ramp. The whole suite,
142 modules / 3,312 tests, OK (12 skipped); ruff at its 44.

The robot's twin was given the same rule and the same auto contrast (robot commit
`c72840e`), with comments of its own; it has no preview. Seven of its tests had their figures
changed by measurement, and it has four more. On the Pi its 85 image tests pass with
deprecation warnings made errors, the tool gave the figures above on made-up pictures (a
crop, a shrink, a turn and a resize: 77 in one call and 77 in a second; a picture beyond its
kind: 25 and then 77; 1000 and 4000 shown as 3 and 15; 256 grey levels from auto contrast),
and its whole suite passes, 2,078 tests (robot commit `a1bd650`).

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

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
  picture (corners transparent, or white in a JPEG).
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
- A transparent picture saved as JPEG lies on white; a multi-frame file (an animated GIF, a
  multi-page TIFF) is refused; the format follows the extension (`.jpg .jpeg .png .bmp .gif
  .webp .tif .tiff`; none = the source's).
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

## Open

- macOS unrun (nothing platform-specific is expected: Pillow only).
- SelfBot has not been run with it live; its dispatch is tested on a real file through its own
  `_execute_tool`.
- xAI, Moonshot and Ollama unrun (the text-only families among them cannot see the preview; the
  edit itself does not depend on it).
- Known, left: on the hoisting providers the hint above the preview names its tool as
  `view_image` (`camera_aware_hint` knows the kind "file", not which tool made it). Harmless:
  the hint's point, "a file, not the screen", is right.
- This session's MCP server, started before the change, offers the old catalogue until Claude
  Code restarts it.

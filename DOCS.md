# Nibwright documentation

**Draw images and graphic novels from a text file. Everything happens on the command line.**

A drawing is one JSON file (YAML and Python also work). It lists lines, the colours between them, panels, speech
bubbles and lettering. Nibwright turns it into a PNG, a PDF or a CBZ comic book.

```bash
nibwright new page.json --template page   # write a starter page
nibwright render page.json                # draw it: page.png
nibwright render page.json -s 2 -o print.pdf
```

## Table of contents

1. [Installation](#1-installation)
2. [Quick start](#2-quick-start)
3. [Commands](#3-commands)
4. [The file](#4-the-file)
5. [Lines](#5-lines)
6. [Fills](#6-fills)
7. [Colours](#7-colours)
8. [Layers and symbols](#8-layers-and-symbols)
9. [Perspective: camera and solids](#9-perspective-camera-and-solids)
10. [Images and panels](#10-images-and-panels)
11. [Speech bubbles](#11-speech-bubbles)
12. [Text](#12-text)
13. [Guides](#13-guides)
14. [Checking a drawing](#14-checking-a-drawing)
15. [Python](#15-python)
16. [Performance, limits and project layout](#16-performance-limits-and-project-layout)

---

## 1. Installation

You need Python 3.9 or newer and a C++ compiler (`xcode-select --install` on macOS, `sudo apt install g++` on Debian
and Ubuntu). The compiler is used once, to build the drawing core.

```bash
./install.sh               # private environment in ~/.nibwright, command in ~/.local/bin
nibwright doctor           # check everything
```

Or install into an environment of your own with `pip install .`, or run from the folder with
`python3 -m nibwright`. `./install.sh --uninstall` removes it.

`nibwright skill --install` copies the drawing skill to `~/.claude/skills/nibwright`, so agents that support skills
pick it up.

---

## 2. Quick start

```json
{
  "size": [800, 500],
  "background": "#fdf6e9",
  "lines": [
    {"id": "hill", "start": [0, 380], "end": [800, 340], "curve": [[300, 250]], "thickness": 6},
    {"circle": [620, 130, 60], "thickness": 5}
  ],
  "colors": [
    {"at": [400, 450], "fill": "#6fa35c"},
    {"at": [620, 130], "fill": "#ffc94d"}
  ],
  "bubbles": [
    {"text": "What a view!", "position": [250, 110], "tail": [330, 230]}
  ]
}
```

The hill is one curved line. It divides the picture into two sections, and `at` pours a colour into the section under
that point. The bubble sizes itself to its text.

**Coordinates and angles.** `0,0` is the top left corner, x grows to the right, y grows downward. Angles are in degrees
and turn clockwise: `0` = right, `90` = down, `180` = left, `-90` = up.

---

## 3. Commands

`nibwright <command> --help` lists every flag. Any drawing can be `-` to read it from standard input.

| command | what it does |
|---|---|
| `render FILE` | Draw to a file. |
| `watch FILE` | Draw again whenever a file in the folder changes. |
| `view FILE` | Preview a drawing or a picture in the terminal. |
| `validate FILE` (or `check`) | List every error and warning. Exit code 1 if there are errors. `--strict` also fails on warnings, `--fast` skips the colour checks. |
| `inspect FILE` | List the sections the lines create, each with a point to use for `at`. `--image map.png` draws a numbered map, `--layer NAME` picks one layer. |
| `info FILE` | Sizes, counts, and the boxes of panels, bubbles and text. |
| `new FILE -t TEMPLATE` | Write a starter: `blank`, `page`, `portrait`, `characters`, `scene` or `room`. `--list` shows them. |
| `guide face`, `guide figure`, `guide perspective` | Construction coordinates, see [Guides](#13-guides). |
| `fonts [SEARCH]` | List fonts. |
| `docs [TOPIC]` | Print this manual, or one section: `nibwright docs lines`. `nibwright docs scripting` prints the guide to writing a comic script. |
| `skill` | Print the drawing skill for agents. `--install` installs it, together with the script guide. |
| `build`, `doctor` | Compile the core; check the installation. |

Flags of `render` (`watch` takes them too, `view` takes the picture ones):

| flag | meaning |
|---|---|
| `-o, --output` | Output file. The extension picks the format: `.png .jpg .webp .tiff .bmp`, or `.pdf` and `.cbz` for all pages in one file. A `#` in the name becomes the page number. Defaults to `output` in the file, then to the file's own name in the current folder. |
| `-s, --scale` | Redraw larger or smaller. Lines and lettering stay sharp at any scale. |
| `-p, --pages` | `1`, `2-4`, `1,3`. |
| `--crop X,Y,W,H` | Only this part of the page, enlarged. |
| `--grid [STEP]` | Coordinate grid on top, labelled in page coordinates. |
| `--names` | Write the `id` (or number) of every line on it. |
| `--guides` | Also draw layers marked `"guide": true`. |
| `--dpi`, `--quality` | Stored resolution (300), JPEG/WebP/PDF quality (94). |
| `--show`, `--json`, `-q` | Terminal preview, machine-readable result, quiet. |

---

## 4. The file

`size` is the only required key.

| key | meaning |
|---|---|
| `size` | `[width, height]` in pixels, or a preset: `comic` 1988x3075, `manga` 1500x2250, `a4`, `a5`, `letter`, `square`, `landscape`, `strip`, `webtoon`. |
| `background` | A [fill](#6-fills). White by default. Drawings nested inside another are transparent by default. |
| `palette` | Named colours: `{"skin": "#f0c5a0"}`. Use the names anywhere a colour goes. |
| `defaults` | Keys every object of a kind starts with: `{"line": {...}, "color": {...}, "bubble": {...}, "text": {...}, "solid": {...}, "panel": {...}, "shape": {...}}`. |
| `styles` | Named sets of keys. An object picks them up with `"style": "name"` or a list of names. |
| `include` | A file, or list of files, whose `palette`, `defaults`, `styles` and `symbols` are shared. |
| `symbols` | Reusable [layers](#8-layers-and-symbols). |
| `font_size` | Default lettering size. 2.25% of the shorter side if not given. |
| `camera` | See [Perspective](#9-perspective-camera-and-solids). |
| `gap` | Openings between lines up to this many pixels are treated as closed when colouring (4). |
| `layers`, `colors`, `solids`, `layout`, `panels`, `images`, `shapes`, `lines`, `bubbles`, `text` | The picture itself. |
| `pages` | A list of drawings, or paths to drawings, for a book. `size`, `background`, `layout`, `font_size` and `gap` next to it apply to every page. |
| `output` | Default output path. |

An object's own keys win over its styles, and styles win over defaults. Any object can have `"hidden": true`, a `note`,
or keys starting with `_`, which are ignored.

**Drawing order**, bottom to top: background, `layers`, `colors`, `solids`, `panels` and `images`, `shapes`, `lines`, then
`bubbles`, then `text`. Inside a layer the order is the same: colours are always below that layer's lines.

**File formats.** JSON may contain `// comments` and trailing commas. `.yaml` files need PyYAML. A `.py` file is run and
must set a variable called `drawing`; use it only with files you trust.

---

## 5. Lines

```json
{"lines": [
  {"id": "brow", "start": [100, 200], "end": [500, 220], "curve": [[300, 120]],
   "thickness": [2, 14, 4], "fill": "#1b1a24", "ends": "taper"}
]}
```

### Shape

A line has exactly one of these:

| keys | shape |
|---|---|
| `start`, `end`, `curve` | From start to end, passing smoothly **through** each curve point. Without `curve` it is straight. |
| `points` | The same as one list. `"closed": true` makes a loop. |
| `polyline`, `polygon` | Straight segments, open or closed. |
| `rect` | `[x, y, width, height]`, with optional corner `radius`. |
| `circle`, `ellipse` | `[cx, cy, r]`, `[cx, cy, rx, ry]` or `[cx, cy, rx, ry, rotation]`. |
| `arc` | `[cx, cy, r, from, to]` or `[cx, cy, rx, ry, from, to]`, angles in degrees. |
| `ring` | A circle in 3D, see [Perspective](#9-perspective-camera-and-solids). |
| `path` | SVG path data, for example copied from a vector editor. |
| `generate` | Effect lines, see below. |

A curve point is `[x, y]`, or an object: `{"at": [x, y], "angle": 90}` makes the line travel in that direction there, and
`{"at": [x, y], "corner": true}` makes a sharp corner. `start` and `end` accept the same objects. `tension` (1) above 1
pulls curves flatter. `rotate` turns the shape around its own centre. These work on every shape:

| key | meaning |
|---|---|
| `corners` | `true` makes every point a sharp corner: rocks, crystals, folded paper. |
| `bumps` | Turns the outline into a row of bulges or spikes: `{"size": 30, "height": 10, "type": "round"}`. `size` is the length of one bump. `round` makes clouds, curly hair, lace and treetops; `spike` makes fur and grass, and `lean` combs it to one side. `jitter` (0-1) and `seed` vary it. A negative `height` points inward. |
| `open` | On a closed line, leaves the last piece undrawn (or the last few: `"open": 2`). An arm drawn this way grows out of its sleeve without a line across the joint. |
| `repeat`, `scatter` | Copies, see below. |

### Look

| key | meaning |
|---|---|
| `thickness` | A number (3), a pressure profile `[1, 6, 2]` spread evenly along the line, or placed stops `[[0, 1], [0.3, 8], [1, 0]]`. |
| `fill` | Any [fill](#6-fills). Black by default. |
| `blur` | Softens the line, in pixels. |
| `opacity`, `blend` | 0-1, and a [blend mode](#blend-modes). |
| `ends` | See below. |
| `join` | Corners: `round`, `miter` or `bevel`. |
| `dash`, `dash_offset` | `[on, off, ...]` lengths. |
| `wobble` | Hand-drawn unevenness: an amount in pixels, or `{"amount": 2, "scale": 60, "seed": 1}`. End points stay put. |
| `outline` | `{"thickness": 4, "fill": "#000"}` around the line. A thick line with an outline is a quick limb, sleeve, rope or lock of hair. |
| `barrier` | `false` stops the line from dividing colour sections. |
| `repeat` | `{"count": 8, "offset": [20, 0], "rotate": 0, "scale": 1, "about": [x, y]}`. For a grid: `{"count": [4, 3], "offset": [[40, 0], [0, 60]]}`, one offset for each number; three or more work too (panes across, panes up, windows along the wall). In 3D, `{"count": 12, "around": [x, z]}` sets copies in a circle around a vertical axis: cage bars, chairs, railings. `from` and `step` (degrees) make part of a circle. |
| `scatter` | Random copies: `{"count": 60, "box": [x, y, w, h], "scale": [0.5, 1.5], "rotate": [0, 360], "apart": 20, "seed": 1}`. Draw the original around `0,0`. The box can also be two 3D corners `[[x, y, z], [x, y, z]]`. Stars, leaves, rain drops, dust. |

### Thickness 0

A line with `"thickness": 0` is invisible and may not have a fill. It still divides the picture into colour sections, so
it can mark the edge of a shadow or close a shape. With `blur` it becomes a **fade**: the colours on its two sides blend
into each other across that distance, without bleeding past any other line. Both ends must touch other lines, and the
colours must be placed with `at` in the same layer.

```json
{
  "size": [400, 400],
  "lines": [
    {"circle": [200, 200, 140], "thickness": 6},
    {"start": [240, 60], "end": [240, 342], "curve": [[290, 200]], "thickness": 0, "blur": 14}
  ],
  "colors": [
    {"at": [150, 200], "fill": "#f2a65a"},
    {"at": [325, 200], "fill": "#a34a3a"}
  ]
}
```

### Ends

`"ends": "taper"` sets both. `"ends": {"start": "round", "end": {"type": "arrow", "length": 5}}` sets them separately.

| type | options (defaults) |
|---|---|
| `round`, `block`, `flat` | Half circle; square, half a thickness longer; cut off exactly at the point. |
| `taper` | `length` ("35%"), `width` at the tip (0), `curve` (0.8; below 1 stays full for longer) |
| `point` | `length` (1.5), `width` (1) |
| `arrow` | `length` (4), `width` (3.6), `notch` (0.25) |
| `chisel` | `angle` (35), `length` (0.5) |
| `flare` | `length` (1.5), `width` (2.2) |
| `dot`, `ring` | `width` (2.4 and 3.2); a ring also has `inner` (0.6) |
| `diamond`, `bar` | `length`, `width` |
| `fork`, `brush` | `length`, `count` of prongs or bristles, `spread`; a brush also has `seed` |
| `shape` | `points`: your own polygon, x pointing out of the line and 1 unit = its thickness. `scale` |

Lengths and widths are multiples of the thickness, `"40px"`, or `"30%"` of the line's length. Every type also takes
`offset` (move outward), `rotate` and its own `fill`.

```json
{"lines": [
  {"start": [100, 100], "end": [600, 100], "thickness": 12, "ends": {"start": "ring", "end": {"type": "arrow", "length": 5, "fill": "#d63a2f"}}},
  {"start": [100, 200], "end": [600, 200], "thickness": 24, "ends": {"start": "flat", "end": {"type": "brush", "length": 6, "count": 14, "seed": 3}}},
  {"start": [100, 300], "end": [600, 300], "thickness": 16, "ends": {"type": "shape", "points": [[0, -0.5], [2, -1.5], [1, 0], [2, 1.5], [0, 0.5]]}}
]}
```

### Effect lines

```json
{"lines": [
  {"generate": "focus", "center": [800, 700], "inner": [400, 300], "count": 120, "thickness": [14, 0]},
  {"generate": "speed", "box": [0, 1400, 1600, 600], "angle": -5, "count": 60, "length": 500, "thickness": [0, 5, 0], "clear": [800, 1700, 200, 250]}
]}
```

`focus` lines run in from the page edge toward a centre and stop at `inner` (a radius or `[rx, ry]`). `speed` lines are
parallel streaks inside `box`; `clear` keeps an ellipse `[cx, cy, rx, ry]` free. Both take `seed` and `jitter` (0-1).
With `"angle": 100`, thin `speed` lines are rain.

---

## 6. Fills

Lines, colours, backgrounds, bubbles, text and outlines all take the same fills.

**A colour:** `"#d63a2f"`, `"#fa0"`, `"tomato"`, `"rgb(214, 58, 47)"`, `"hsl(5, 68%, 51%)"`, a palette name, or `"none"`.
Add `@` and a number for opacity: `"ink@0.5"`.

**A gradient:**

```json
{"colors": [
  {"rect": [0, 0, 800, 600], "fill": {"type": "linear", "angle": 90, "colors": ["#1b2450", ["#f08a5d", 0.7], "#f9c784"]}},
  {"rect": [800, 0, 800, 600], "fill": {"type": "radial", "center": ["40%", "35%"], "radius": 420, "colors": ["#fff6d8", "#c9572f"]}}
]}
```

| type | keys |
|---|---|
| `linear` | `angle` (90 = top to bottom) across the shape, or explicit `from` and `to` points. |
| `radial` | `center` (points, or percentages of the shape), `radius` (number or `[rx, ry]`), `angle` to turn an ellipse. By default it reaches the shape's edge. |

Both take `colors`, a list where each entry is a colour or `[colour, position 0-1]`, and `spread`: `pad`, `repeat` or
`mirror`. Fade to nothing with `"ink@0"`.

**A pattern:** `halftone` (dots), `hatch`, `crosshatch` and `noise` (clouds, grit).

```json
{"colors": [
  {"all": true, "fill": {"type": "halftone", "color": "#1b1a24", "background": "#ffd873", "size": 14, "angle": 45, "density": [0, 0.6], "direction": 90}}
]}
```

`size` is the spacing (or the size of the noise), `density` the share of ink, 0-1. Two densities ramp across the shape
along `direction`, or outward from `center` over `radius`. `noise` also has `contrast` and `seed`.

### Blend modes

`normal`, `multiply` (shadows), `screen` (light), `overlay`, `soft_light`, `add` (glow), `darken`, `lighten`, `dodge`,
`burn`, and `erase`.

---

## 7. Colours

Each entry of `colors` needs a `fill` and one way to say where it goes:

| key | area |
|---|---|
| `at` | The section under a point, bounded by this layer's lines and the page edge. A list of points fills several sections. |
| `inside` | The shape made by joining named lines end to end: `"inside": ["jaw", "hairline"]`. Two facing lines are joined by straight edges. It cannot leak. |
| a shape | The same shape keys as a line: `points`, `polygon`, `circle`, `path` and so on, always closed. No line is needed. |
| `all` | `true`: the whole layer. |

| option | meaning |
|---|---|
| `opacity`, `blend` | As for lines. |
| `blur` | Soft edges, in pixels. |
| `clip` | The `id` of an earlier colour in this layer (or a list), or a shape. The colour is only visible inside it. This is how a shadow stays on a face. |
| `gap` | Overrides the layer's `gap` for this colour. |
| `repeat`, `style`, `id`, `hidden` | As for lines. |

```json
{
  "size": [600, 600],
  "lines": [{"id": "head", "points": [[300, 80], [450, 260], [300, 520], [150, 260]], "closed": true, "thickness": [4, 8, 4]}],
  "colors": [
    {"id": "skin", "inside": "head", "fill": "#f0c5a0"},
    {"points": [[380, 60], [340, 300], [400, 560], [560, 300]], "closed": true, "clip": "skin", "fill": "#b8705c@0.7", "blur": 5}
  ]
}
```

Colours go under the middle of the lines around them, so no pale edge shows. Entries are painted in the order listed.
Fade lines act on colours placed with `at`, once the last of these is down; shapes listed after that stay crisp.

### Shapes: colour, shading and outline in one

`shapes` is the quickest way to draw an object. Each entry is one inked thing, and **later entries cover earlier ones**, so
overlapping objects do not need layers of their own.

| key | meaning |
|---|---|
| a shape | Any shape keys of a line, always closed. |
| `fill` | Its colour. `fills` is a list that the copies of a `repeat` take in turn. |
| `line` | The outline: a thickness, a pressure profile, `false`, or an object with `thickness`, `fill`, `ends`, `wobble` and so on. Your `defaults.line` apply. |
| `shade` | A list of areas (shape, `fill`, `blur`, `blend`), always clipped to this shape. Draw them generously past the edge. |
| `lines` | Details drawn on top, not clipped. |
| `open` | Leaves the last piece of the outline undrawn. |
| `id`, `style`, `opacity`, `blend`, `blur`, `clip`, `repeat`, `scatter`, `hidden` | As elsewhere. |

```json
{
  "size": [900, 500], "background": "#cfe6f2",
  "defaults": {"line": {"fill": "#1b1a24", "thickness": 5}},
  "shapes": [
    {"id": "cloud", "ellipse": [200, 120, 130, 55], "bumps": {"size": 60, "height": 20, "jitter": 0.4}, "fill": "#fff",
     "shade": [{"ellipse": [220, 185, 160, 50], "fill": "#a9c8dc@0.8", "blur": 8}]},
    {"id": "rock", "points": [[60, 450], [110, 300], [210, 260], [320, 340], [360, 450]], "corners": true, "fill": "#957795",
     "shade": [{"points": [[210, 260], [320, 340], [360, 450], [230, 450]], "corners": true, "fill": "#5a4560"}]},
    {"id": "torso", "points": [[520, 240], [640, 240], [660, 460], [500, 460]], "tension": 2, "fill": "#e4572e"},
    {"id": "arm", "points": [[622, 262], [720, 330], [700, 390], [612, 330]], "open": 1, "fill": "#e4572e"},
    {"id": "books", "rect": [760, 330, 22, 120], "fills": ["#d63a2f", "#2f78a0", "#ffc94d"], "repeat": {"count": 5, "offset": [25, 0]}}
  ]
}
```

---

## 8. Layers and symbols

A layer holds its own lines and colours. A later layer covers an earlier one, so give each object that overlaps another
its own layer. Lines only divide the colours of their own layer.

| key | meaning |
|---|---|
| `name` | For `show` and `hide`, messages and `inspect`. |
| `layers`, `colors`, `solids`, `images`, `panels`, `shapes`, `lines`, `text` | Content. |
| `along` | Places symbols one after another on a curve, see below. |
| `origin`, `position` | The point `origin` of the layer (0,0) lands on `position`. |
| `scale`, `rotate`, `flip` | Around `origin`. `scale` is a number or `[x, y]`, `flip` is `"x"`, `"y"` or `"xy"`. |
| `opacity`, `blend`, `blur` | Applied to the layer as a whole. |
| `clip` | A shape the layer is cut to, or a list of shapes: what is inside any of them stays visible. |
| `palette` | Colours that replace the drawing's inside this layer. |
| `camera`, `gap` | As at the top level. |
| `hidden`, `guide` | Not drawn; drawn only with `--guides`. |

A **symbol** is a layer kept under a name and placed with `use`. Its hidden layers can be switched per placement, which
is how one character gets several expressions:

```json
{
  "size": [900, 500],
  "palette": {"coat": "#4f8a8b"},
  "symbols": {
    "robot": {"layers": [
      {"name": "body", "lines": [{"id": "b", "rect": [0, 0, 200, 220], "radius": 30, "thickness": 8}], "colors": [{"inside": "b", "fill": "coat"}]},
      {"name": "calm", "lines": [{"start": [50, 150], "end": [150, 150], "thickness": 8}]},
      {"name": "alarmed", "hidden": true, "lines": [{"circle": [100, 150, 24], "thickness": 8}]},
      {"name": "eyes", "colors": [{"circle": [60, 80, 14], "fill": "#fff"}, {"circle": [140, 80, 14], "fill": "#fff"}]}
    ]}
  },
  "layers": [
    {"use": "robot", "position": [100, 140]},
    {"use": "robot", "position": [560, 140], "hide": "calm", "show": "alarmed", "palette": {"coat": "#c9572f"}}
  ]
}
```

**Along a curve.** `along` takes a shape and the names of the symbols to `use`, in turn: notes on a staff, leaves on a branch, spots, beads,
footprints.

```json
{
  "size": [900, 300],
  "symbols": {
    "leaf": {"shapes": [{"points": [{"at": [0, 0], "corner": true}, [18, -22], {"at": [44, -26], "corner": true}, [30, -4]], "fill": "#6fa35c", "line": 2}]},
    "berry": {"shapes": [{"circle": [0, -10, 7], "fill": "#d63a2f", "line": 2}]}
  },
  "lines": [{"start": [40, 200], "end": [860, 160], "curve": [[420, 90]], "thickness": [8, 5, 1]}],
  "layers": [{"along": {"start": [40, 200], "end": [860, 160], "curve": [[420, 90]], "use": ["leaf", "leaf", "berry"], "spacing": 42, "scale": [1.3, 0.6]}}]
}
```

`count` spreads that many evenly; `spacing` sets the distance instead. `scale` is a number or `[first, last]`, `shift` moves them sideways off the
curve (a list alternates: `[-15, 15]`), `from` and `to` (0-1) use part of the curve, and `"turn": false` keeps them upright.

Put symbols in a file of their own and `include` it, and every page shows the same person.
`nibwright new characters.json --template characters` writes one to start from.

---

## 9. Perspective: camera and solids

With a `camera`, any point may be written in 3D as `[x, y, z]`: x = right, y = up, z = away from the viewer. Units are
free; metres are convenient.

| camera key | meaning |
|---|---|
| `position` | `[0, 1.6, 0]`. The second number is the eye height, and everything at that height lies on the horizon. |
| `yaw`, `pitch`, `roll` | Turn right, look up, tilt. Or `look_at`: a 3D point. |
| `fov` | Horizontal angle of view (60). 35 is a long lens, 90 is dramatic. |
| `horizon` | Page y of the horizon. Moves the view without tilting it, so verticals stay vertical. |
| `center` | Page point the camera looks at (the middle). |

`yaw` 0 gives one-point perspective, any other yaw gives two points, and a `pitch` adds the third.

A layer or symbol drawn flat can **stand in the scene**: give it a 3D `position`. It is sized by its distance; `unit` says how many of its own
units make one world unit (100). Put its `0,0` where it touches the ground.

`ring` is a circle in space: `[x, y, z, radius]` lies flat, and `{"center": [x, y, z], "radius": r, "axis": "x"}` stands up. `axis` is the direction it faces,
`from` and `to` take part of it (0 = right, 90 = away). Use it for rugs, cage hoops, wheels and round railings.

`cast` pushes 3D shapes along the light until they land on a floor or wall. Repeat the window panes with a `cast` and you have their light on the floor:

| `cast` key | meaning |
|---|---|
| `light` | The direction the light travels, `[1, -0.8, 0.2]`. Or `lamp`: the point it shines from. |
| `on` | Where it lands: `{"y": 0}` (the default, the floor), or `{"x": 3}` or `{"z": 8}` for a wall. |

```json
{
  "size": [1200, 900],
  "camera": {"position": [0, 1.7, 0], "fov": 70, "horizon": 400},
  "symbols": {"lamp": {"shapes": [
    {"rect": [-4, -150, 8, 150], "fill": "#333"}, {"polygon": [[-40, -150], [40, -150], [24, -200], [-24, -200]], "fill": "#ffd873"}]}},
  "layers": [
    {"name": "room", "solids": [{"box": [-3, 0, 1, 6, 3, 6], "inside": true, "shade": 0, "fill": "#d9b38c"}]},
    {"name": "light", "shapes": [{"polygon": [[-3, 1, 4], [-3, 1, 5], [-3, 2.2, 5], [-3, 2.2, 4]], "cast": {"light": [1, -0.8, -0.2]}, "fill": "#fff3c4@0.7", "line": false, "blur": 3}]},
    {"name": "window", "shapes": [{"polygon": [[-3, 1, 4], [-3, 1, 5], [-3, 2.2, 5], [-3, 2.2, 4]], "fill": "#a9dcf2"}]},
    {"name": "rug", "shapes": [{"ring": [0.4, 0, 4, 1], "fill": "#b8433f"}]},
    {"use": "lamp", "position": [1.9, 0, 6]},
    {"use": "lamp", "position": [-1.4, 0, 3.2]}
  ]
}
```

**Line weight by distance.** `"depth": 5` on a line, or once in `defaults.line`, makes a 3D line's thickness count for things 5 units away: nearer lines get thicker
(up to 3 times), farther ones thinner (down to a fifth), also along a single line running into the distance. It works for lines, shapes and solids.

`solids` are drawn far to near with hidden faces removed:

| key | meaning |
|---|---|
| `box` | `[x, y, z, width, height, depth]` from its near lower left corner. |
| `prism` | A footprint `[[x, z], ...]`, with `base` and `height`. |
| `cylinder` | `[x, y, z, radius, height]` standing on `y`, with a different `top` radius for cones, pots and lampshades. `fill` runs across it, so a left-to-right gradient makes it round; `fills` takes `top`, `bottom` and `side`. |
| `plane` | Any flat 3D polygon: a road, a wall, a sign. |
| `fill`, `fills` | One fill, or per face: `front back left right top bottom side`. |
| `shade`, `light` | How much faces turned from the light darken (0.35), and the light's direction `[-0.5, 0.8, -0.6]`. |
| `line` | A thickness, `{"thickness", "fill", "depth"}`, or `false`. |
| `shadow` | A colour, or `{"fill", "blur", "on"}`: the solid's shadow on the floor (or on height `on`), away from `light`. |
| `windows` | `{"grid": [columns, rows], "size": [0.55, 0.6], "margin", "fill", "lit": 0.3, "lit_fill", "seed", "faces", "line"}` |
| `inside` | `true` shows the inner faces: a room. |
| `rotate`, `repeat`, `opacity` | `rotate` is around the vertical axis. |
| `order` | Overrides the depth order; lower is drawn first. Give floors a negative number. |

```json
{
  "size": [1200, 800],
  "camera": {"position": [0, 1.6, 0], "yaw": 20, "horizon": 420},
  "solids": [
    {"box": [-4, 0, 1, 9, 3, 8], "inside": true, "fill": "#e6d3b3"},
    {"box": [0.5, 0, 4, 1.8, 0.75, 0.9], "fill": "#8a5a3c"}
  ],
  "lines": [{"polygon": [[4.98, 1, 5], [4.98, 1, 7], [4.98, 2.2, 7], [4.98, 2.2, 5]], "thickness": 4}]
}
```

---

## 10. Images and panels

`images` place a picture file, another drawing file, or an inline `drawing`:

| key | meaning |
|---|---|
| `src` or `drawing` | A path relative to this file (`.png .jpg .webp ...` or a drawing), or a drawing object with its own `size`. `page` picks a page. |
| `position`, `anchor` | Where the image's `anchor` goes: `top-left` (default), `top`, `center`, `bottom-right` and so on. |
| `scale` or `size` | A number, `[x, y]`; or `[width, height]` in pixels, with `null` for one of them to keep the proportions. |
| `panel`, `fit` | Place into a panel and cut to it: `cover` (default), `contain`, `stretch`, `none`. `position` and `scale` then adjust the result. |
| `crop` | `[x, y, w, h]` of the source. |
| `clip`, `rotate`, `flip`, `opacity`, `blend`, `blur` | As for layers. |

Placed drawings are redrawn at their final size, so they stay sharp.

`panels` are frames with a picture inside:

| key | meaning |
|---|---|
| `box` or `points` | `[x, y, w, h]`, or corners for a slanted panel. Leave both out to take the next cell of the `layout`. |
| `id` | For `panel` on images, bubbles and text. |
| `drawing` or `src` | The content. An inline drawing without a `size` is as big as the panel, and its `0,0` is the panel's corner. |
| `background` | A fill behind the content. |
| `border` | A number, or `{"thickness", "fill", "wobble"}`; 0 or `false` for none. |
| `clip` | `false` lets the content break out of the frame. |
| `fit`, `position`, `scale`, `page`, `opacity` | As for images. |

`layout` divides the page into cells, left to right and top to bottom:

```json
{
  "size": "manga",
  "layout": {"margin": 60, "gutter": 24, "rows": [{"height": 1.3, "cols": 1}, [2, 1], {"height": 0.8, "cols": 3}]},
  "panels": [
    {"id": "a", "background": "#cfe3ee"},
    {"id": "b", "drawing": {"lines": [{"start": [0, 300], "end": [900, 260]}], "colors": [{"at": [100, 100], "fill": "#ffd873"}]}},
    {"id": "c"}, {"id": "d"}, {"id": "e"}, {"id": "f"}
  ],
  "bubbles": [{"panel": "b", "position": [240, 100], "text": "In here.", "tail": [380, 240]}]
}
```

---

## 11. Speech bubbles

Only `text` and `position` are needed. The bubble breaks the lines, sizes itself, and is drawn above all artwork.

| key | meaning |
|---|---|
| `type` | `speech`, `round`, `box`, `caption` (narration), `thought`, `shout`, `whisper`, `electric` (radio, phone), `wavy` (weak, eerie), `none` (words only), `custom` with a `shape`. |
| `position`, `anchor` | The bubble's centre, or another `anchor`. |
| `edge` | Sticks the bubble to an edge instead, see [below](#stuck-to-the-edge). |
| `clip` | `true` cuts the bubble off at the edge of its panel, or of the page. |
| `tail` | `[x, y]` it points at. Or `{"to": [x, y], "width": 30, "bend": 0.15, "type": "point"}`; types are `point`, `bubbles`, `line` and `zigzag` (a lightning bolt with `zigzags` turns). A list gives several tails. `bend` is -1 to 1. `gap` stops it short of the target. `from` is the side it leaves the bubble at, in degrees: 0 right, 90 down. |
| `join` | The `id` of another bubble to merge with, for one speaker saying two things. |
| `panel` | Makes `position` and `tail` relative to that panel. |
| `width` | Where lines wrap. `size`: a fixed `[width, height]`; lettering shrinks to fit unless `font_size` is set. |
| `padding`, `radius` | Space around the text, a number or `[sides, top and bottom]`; corners of a `box`. |
| `aspect` | The width to height it aims for when it sizes itself: 1 is round, 4 is long and flat. |
| `roundness` | 2 is an ellipse, 2.5 the usual balloon, 5 nearly a box. |
| `wobble` | An uneven, hand-drawn outline: 2 to 6. |
| `text_offset` | `[x, y]` moves the words inside the bubble. |
| `fill`, `outline`, `text_fill` | `outline` is a thickness or `{"thickness", "fill", "dash"}`. A list draws one outline around the other, from the inside out: `[4, {"thickness": 5, "fill": "#fff"}]`. |
| `spikes`, `depth`, `seed` | Number and size of spikes, waves or lobes, and their variation. |
| `shadow`, `opacity`, `rotate` | `shadow` is `{"offset": [5, 5], "fill", "blur"}`. |
| `font`, `font_size`, `bold`, `italic`, `align`, `line_height`, `letter_spacing`, `caps` | As for [text](#12-text). |

```json
{
  "size": [1200, 600], "font_size": 30,
  "bubbles": [
    {"id": "one", "text": "I told you not to open it.", "position": [240, 130]},
    {"join": "one", "text": "You opened it.", "position": [470, 270], "tail": [560, 430], "italic": "opened"},
    {"type": "shout", "text": "It was ticking!", "position": [900, 170], "tail": [780, 420]},
    {"type": "caption", "text": "Later.", "position": [30, 570], "anchor": "bottom-left"}
  ]
}
```

### Stuck to the edge

`"edge": "bottom-right"` lets a bubble grow out of a corner, and `"left"`, `"right"`, `"top"` or `"bottom"` out of a side. The border cuts it off, and the words are
centred in the part that stays visible. With `panel` it sticks to that panel, slanted ones too; without, to the page. Do not give a `position`.

| `edge` key | meaning |
|---|---|
| `side` | One of the four sides or four corners. |
| `at` | How far along the side, 0 to 1. The default is the middle. Or give the bubble a `position`; only the part along the edge counts. |
| `cut` | How much of the balloon is cut off: 0 to 0.49, normally 0.25. |
| `span` | `true` stretches it along the whole side, for a caption across the top of a panel. |
| `inset` | Distance from the edge. A panel's border is already allowed for; on a page with a frame drawn by hand, give the frame's thickness. |
| `line` | `true` inks the cut side too. |

```json
{
  "size": [1200, 700], "font_size": 30,
  "defaults": {"bubble": {"caps": true, "bold": true}},
  "panels": [
    {"id": "a", "box": [30, 30, 560, 640], "background": "#8fb6d8"},
    {"id": "b", "points": [[620, 30], [1170, 30], [1080, 670], [620, 670]], "background": "#d8b08f"}
  ],
  "bubbles": [
    {"panel": "a", "edge": {"side": "top", "span": true}, "type": "caption", "text": "The third floor.", "align": "center"},
    {"panel": "a", "edge": {"side": "left", "at": 0.45}, "text": "Is it asleep?", "tail": [330, 420]},
    {"panel": "b", "edge": {"side": "right", "at": 0.3}, "type": "electric", "text": "Come in, unit four", "tail": {"to": [180, 380], "type": "zigzag"}},
    {"panel": "b", "edge": "bottom-left", "type": "round", "text": "To be continued...", "italic": true, "fill": "#ffe27a", "outline": 5}
  ]
}
```

---

## 12. Text

| key | meaning |
|---|---|
| `text` | The words. `\n` starts a new line. |
| `position`, `anchor` | `top-left` by default. The top is the top of the capitals. |
| `font` | A family name, a font file, or a bundled one: `Comic Neue` (default), `Bangers` (sound effects), `Patrick Hand`. The bundled fonts look the same on every machine. |
| `font_size`, `fill` | |
| `bold`, `italic` | `true`; `[index, range]`, meaning `range` characters from `index` (counting from 0); `{"index": 4, "range": 6}`; the words themselves, `"never"`; or a list of these. |
| `width`, `align` | Wrap at this width; `left`, `center` or `right`. |
| `line_height`, `letter_spacing`, `caps` | 1.15; pixels; `true` for capitals. |
| `outline` | `{"thickness", "fill"}`, or a list from the inside out. |
| `shadow` | `{"offset": [8, 8], "fill", "blur", "solid": true}`; `solid` makes a block letter. |
| `rotate`, `skew` | Degrees. |
| `warp` | `{"arc": 40}` bends the line, `{"grow": [0.6, 1.4]}` changes size along it, `{"wave": 0.2, "waves": 2}`, `{"bulge": 0.4}`. They combine. |
| `jitter` | Uneven letters: degrees, or `{"rotate", "offset", "seed"}`. |
| `opacity`, `blend`, `blur`, `panel` | |

```json
{"text": [
  {"text": "Never say never", "position": [100, 100], "font_size": 60, "italic": [0, 5], "bold": ["say"]},
  {"text": "THOOM", "font": "Bangers", "font_size": 260, "position": [800, 600], "anchor": "center", "rotate": -8,
   "fill": {"type": "linear", "angle": 90, "colors": ["#fff36b", "#ff7a1a"]},
   "outline": [{"thickness": 9, "fill": "#2a0d1c"}, {"thickness": 8, "fill": "#fff"}],
   "shadow": {"offset": [14, 16], "solid": true}, "warp": {"arc": 28, "grow": [0.8, 1.2]}}
]}
```

Text inside a layer (a shop sign, a T-shirt) is part of the artwork; text at the top level is above the bubbles.

---

## 13. Guides

Guides calculate the coordinates that are hard to judge by eye. They print JSON.

```bash
nibwright guide face --at 600,500 --height 480 --yaw 30 --expression angry
nibwright guide face --at 600,500 --height 480 --yaw 30 --layer -o face.json
nibwright guide figure --at 800,1500 --height 1100 --pose run --set arm_r=-20,-60
nibwright guide perspective street.json --person 2,8 --box 4,0,10,6,9,8
```

* **`face`** turns a 3D head and reports the outline, hairline, eyes, irises, brows, nose, mouth, ears and neck.
  `--yaw` above 0 faces the right of the picture and 90 is a profile, `--pitch` above 0 looks up, `--roll` tilts,
  `--eyes` and `--jaw` change the build. Expressions: `neutral happy laugh sad angry shout surprised afraid tired smirk`.
  Names such as `left_eye` mean left in the picture.
* **`figure`** gives the joints of a pose: `stand relaxed heroic walk run sit crouch point punch fall`. `--set` bends a
  limb by the directions of its upper and lower part. `--heads` sets the proportions.
* **`perspective`** reports the horizon and vanishing points of a drawing's camera, or of one described by flags, and
  projects `--point`, `--box` and `--person x,z,height`.

`--layer` on a face or figure prints a finished layer to paste in and restyle.

---

## 14. Checking a drawing

Errors name the object, and all of them are listed at once. Warnings point out things that are legal but probably wrong:

| warning | what to do |
|---|---|
| spilled out to the page edges | The section is open. Join the line ends, add a thickness 0 line across the opening, or use `inside`. |
| fills the same section as | Two different colours landed in one section, so the line between them has an opening. |
| the point sits on a line | Move `at` into the middle of the section. |
| fade line does not separate two sections | Make both of its ends touch other lines. |
| overlaps / runs off the page | Move the bubble or text. |

`nibwright inspect drawing.json --image map.png` shows every section with its number and a safe point for `at`.
`--crop` with `--grid` and `--names` shows a detail with its coordinates and line names.

---

## 15. Python

```python
import nibwright

image = nibwright.render("page.json", scale=2)        # a Pillow image
image = nibwright.render({"size": [200, 100], "background": "tomato"})
doc = nibwright.load("book.json")                     # doc.pages, doc.warnings
```

Mistakes raise `nibwright.DrawErrors`, whose `errors` each have a `path` and a `msg`. A `.py` drawing is handy when a
picture has a lot of repetition:

```python
drawing = {"size": [800, 800], "lines": [
    {"circle": [400, 400, 20 * i], "thickness": 1 + i % 3} for i in range(1, 19)]}
```

---

## 16. Performance, limits and project layout

The core is C++: anti-aliased fills, strokes, blurs, blending and section labelling, on all processor cores. A full
1600x2400 comic page with five panels takes about a second. Panels are drawn in parallel. Work at `-s 0.5` for quick
proofs.

Limits: strokes have one fill along their length, solids that pass through each other are not cut, and colour fonts
(emoji) are not supported.

```
nibwright/
  cli.py           commands
  document.py      reads files; pages, layers, colours, panels, images
  lines.py         line shapes, thickness, ends, effect lines
  curves.py        splines, SVG paths, basic shapes
  color.py         colours, gradients, patterns
  sections.py      the areas between lines
  camera.py, solids.py     perspective
  bubbles.py, text.py, fonts/     lettering
  guides.py        head, figure and perspective guides
  compose.py       puts everything together
  native/raster.cpp        the drawing core
tests/             python3 -m unittest discover -s tests
```

The bundled fonts are under the SIL Open Font License; their licences are in `nibwright/fonts`.

---
name: inkscript
description: Draw images, comics and graphic novels with the inkscript command-line tool, which renders pictures from a JSON file. Use whenever asked to draw, sketch or illustrate something, to adapt a written story into a comic, to write a comic script or dialogue, or to make a comic page, manga, storyboard, character, portrait, scene, speech bubble or sound effect as an image. Covers faces and expressions, figures, hands, perspective, light, inking, colour, panel layout, scripting and lettering.
---

# Drawing with inkscript

You write a JSON file, render it, **look at the image**, and correct it. Expect three to six rounds. A first render is a
sketch, never the result.

```bash
inkscript new page.json --template page      # or: blank, portrait, characters, scene, room
inkscript render page.json -o page.png       # then open page.png and look at it
inkscript render page.json -o eye.png --crop 500,300,400,300 --grid --names   # zoom in, with coordinates
inkscript inspect page.json --image map.png  # numbered map of the areas you can colour
inkscript docs bubbles                       # manual for one topic: lines, fills, colours, layers, ...
```

If the command is missing, run `./install.sh` in the inkscript folder, or use `python3 -m inkscript` from there.

## The model in one minute

* `0,0` is the top left; y grows **down**. Angles are clockwise: 0 right, 90 down, 180 left, -90 up.
* **Lines** pass *through* the points you give: `start`, `curve`, `end`, or `points`. 3 to 6 points make a better curve
  than 20. Add `"corner": true` to a point for a sharp turn, `"angle"` to steer.
* **Shapes** are whole objects in one entry: `fill`, clipped `shade`, outline `line`, detail `lines`. Later ones cover earlier ones. **Start here.**
* **Colours** fill the section `at` a point, or the shape `inside` named lines, or a shape of their own.
* **Layers** stack. Later covers earlier. **Bubbles** sit above all art, **text** above bubbles.

```json
{
  "size": [1000, 1000],
  "palette": {"ink": "#1d1522", "skin": "#eebb94", "shade": "#b8705c"},
  "defaults": {"line": {"fill": "ink", "thickness": 6}},
  "layers": [
    {"name": "backdrop", "colors": [{"all": true, "fill": {"type": "linear", "angle": 90, "colors": ["#ffe0a3", "#e8825a"]}}]}
  ],
  "shapes": [
    {"id": "ball", "circle": [500, 520, 240], "fill": "skin", "line": [5, 11, 5],
     "shade": [{"points": [[640, 280], [560, 520], [380, 740], [560, 800], [800, 620]], "fill": "shade", "blur": 8}],
     "lines": [{"start": [370, 400], "end": [470, 330], "curve": [[405, 355]], "thickness": [0, 9, 0], "fill": "#fff"}]}
  ]
}
```

### Rules that prevent most failures

1. **Draw objects as `shapes`, back to front.** With separate `lines` and `colors`, all lines of a layer are above all its colours, so a line behind an arm shows
   through the arm; then each overlapping thing needs its own layer. Order for a person: hair back, neck, body, collar, head, features, hair front.
2. **Prefer `inside` for objects, `at` for areas between lines.** `at` leaks through openings. If a warning says a colour
   spilled, close the shape with a line of `"thickness": 0`.
3. **Clip every shadow and highlight** to its base. `shade` in a shape does it for you; in `colors` write `"clip": "skin"`. Then draw it generously past the edge.
4. **A closed curve's first and last points need care.** Where the outline should have a point (hair tips, collars,
   leaves), mark it `"corner": true`, or the curve will loop. Rocks and other faceted things: `"corners": true`.
5. **Give parts that go behind others extra length.** A neck must continue under the collar, hair behind the head.
6. **Name colours in `palette`** and reuse them. Put characters in `symbols`, in a file you `include`.
7. **Leave joints open.** An arm, sleeve or leg with a closed outline looks like a doll's. Put the joint between the last and first point and add `"open": 1`.
8. **Do not draw copies by hand.** `repeat` (rows, grids, `around` an axis), `scatter` (stars, dust, leaves), `along` (symbols on a curve), `bumps` (curls, fur, clouds, lace).
9. **Read the warnings.** They are nearly always right.

## Faces

**Never place a face by eye. Ask for the landmarks:**

```bash
inkscript guide face --at 620,640 --height 620 --yaw 28 --pitch -3 --expression smirk --layer -o face.json
```

`--at` is the point between the eyes, `--height` is crown to chin. The result is a layer with correct foreshortening at
that angle. Paste it in, then restyle: you are inking over a construction drawing. `--yaw` 20-35 (three-quarter view) is
the most natural and lively; use 0 for confrontation or a mugshot, 90 for a profile. Without `--layer` you get the raw
landmarks, including `hairline`, `brow_line`, `eye_line` and `center_line`.

Proportions, to check any head:

* Eyes are **halfway** down the skull. Beginners put them too high.
* Hairline to brow, brow to base of nose, base of nose to chin: three equal parts.
* The head is five eyes wide, with one eye's width between the eyes.
* Mouth: a third of the way from nose to chin. Its corners fall below the irises.
* Ears run from brow to base of nose. In three-quarter view the near ear is behind the middle of the head.
* The far side is narrower: smaller far eye, nose reaching toward the far cheek, far mouth corner close to the edge.
* Neck: nearly as wide as the jaw on a man, about half the head's width on a woman or child. It slants forward.

**Finish the face in this order**, each step in its own layer or group:

1. *Contour.* Thickness profile such as `[5, 9, 6, 9, 5]`. Keep cheek and jaw to a few points.
2. *Eyes.* The upper lid is the heaviest line in the face, the lower lid the thinnest. The lid covers the top of the iris;
   a full circle of iris showing means shock. Clip iris and pupil to the white, shade the top of the white, and give both eyes
   the highlight on the **same** side.
3. *Nose.* Draw less than you think: a short shadow line, the underside, one nostril wing. Never outline both sides.
4. *Mouth.* The line between the lips matters most and is darkest at the corners. Add a short line under the lower lip. Fill the lips only
   for made-up or stylised faces.
5. *Shadow.* One clear shape down the side away from the light: temple, eye socket, under the cheekbone, jaw. Then under the nose,
   under the lower lip, and a cast shadow on the neck, which separates the head from the body.
6. *Hair*, next.

### Hair

Hair is a **mass with volume**, not strands. Its outline sits outside the skull, by 5-10% of the head height at the top.

* *Back layer*, before the neck: the whole silhouette in the darkest tone.
* *Front layer*, after the features: one to three large locks falling from the parting. Each is a closed shape with
  corner points at the parting and at the tip.
* *Detail*: 4-8 thin lines, `"thickness": [0, 4, 0]`, following the flow from root to tip. One light band across the
  curve of the head, clipped and slightly blurred.

`inkscript new characters.json --template characters` writes a complete head built this way, with two expressions. Copy its
structure, or start from it.

### Expressions

The brows and the mouth carry the emotion. The eyelids set its strength. Move all three.

| emotion | brows | eyes | mouth |
|---|---|---|---|
| happy | raised a little, relaxed | narrowed from below | corners up and wide |
| angry | inner ends down, close together | narrowed, lid cut straight by the brow | corners down, or square and open |
| sad | inner ends **up** | upper lids droop | corners down, narrow |
| afraid | up and drawn together | wide, white above the iris | open, stretched sideways |
| surprised | high and arched | wide, small iris | open oval, jaw drops |
| smug | one up | half closed | one corner up |
| tired | flat | half closed, line beneath | flat |

Exaggerate by about a third more than seems right, and tilt the head: `--roll` 5-10 brings a face alive. **Age**: children have
eyes below the middle, large eyes, a small nose and a round jaw (`--eyes 1.3 --jaw 0.9`). For age add folds from nose to mouth corner, bags
under the eyes, a thinner upper lip.

## Figures

```bash
inkscript guide figure --at 800,1500 --height 1100 --pose run --set arm_r=-20,-60 --layer -o runner.json
```

* An adult is 7 to 8 heads tall, a hero 8, a child 5 to 6, a cartoon 3. The crotch is at half the height, the elbow at the waist, the wrist at the
  crotch, the fingertips at mid-thigh. Shoulders are 2 to 3 head widths on men, slightly under 2 on women.
* Start with a **line of action**: one curve through head, spine and the leg that carries the weight. If it is straight, the pose is stiff.
* Standing at rest, tilt the shoulders one way and the hips the other. The head is above the foot that bears the weight.
* **Silhouette test:** would the pose read as a black shape? If not, move the arms away from the body.
* Leaning past the feet gives speed; the figure in a run is falling forward.

The layer from the guide is a mannequin. Turn it into a person: replace the torso with a jacket or dress shape, add
a collar, cuffs, belt and folds, and put a `guide face` head on it.

**Limbs and fingers are thick lines with an outline.** A pressure profile gives the muscle:

```json
{
  "size": [900, 700],
  "background": "#f4e4c8",
  "palette": {"ink": "#1d1522", "skin": "#eebb94", "sleeve": "#4f8a8b", "shade": "#b8705c"},
  "styles": {"finger": {"fill": "skin", "thickness": [46, 44, 38], "outline": {"thickness": 5, "fill": "ink"}}},
  "layers": [
    {"name": "thumb", "lines": [{"points": [[430, 420], [470, 510], [560, 540]], "fill": "skin", "thickness": [74, 56, 40], "outline": {"thickness": 5, "fill": "ink"}}]},
    {"name": "sleeve", "lines": [{"start": [-40, 380], "end": [250, 368], "thickness": [180, 156], "ends": "flat", "fill": "sleeve", "outline": {"thickness": 6, "fill": "ink"}},
      {"points": [[90, 300], [112, 340], [100, 390]], "thickness": [0, 6, 0]}, {"points": [[180, 440], [160, 400], [172, 360]], "thickness": [0, 6, 0]}]},
    {"name": "little", "lines": [{"points": [[500, 440], [580, 456], [652, 452]], "style": "finger", "thickness": [40, 38, 32]}]},
    {"name": "ring", "lines": [{"points": [[510, 404], [610, 414], [706, 402]], "style": "finger"}]},
    {"name": "middle", "lines": [{"points": [[510, 362], [620, 362], [736, 344]], "style": "finger"}]},
    {"name": "index", "lines": [{"points": [[500, 322], [610, 306], [720, 276]], "style": "finger"}]},
    {"name": "palm", "lines": [
      {"id": "top", "points": [[250, 312], [330, 306], [420, 292], [510, 298]]},
      {"id": "bottom", "points": [[250, 426], [340, 456], [430, 474], [500, 462]]},
      {"id": "wrist", "start": [250, 312], "end": [250, 426], "thickness": 0},
      {"id": "knuckles", "points": [[510, 298], [532, 380], [500, 462]], "thickness": 0},
      {"points": [[520, 322], [534, 330], [540, 344]], "thickness": [0, 5, 0]}, {"points": [[530, 368], [543, 378], [546, 390]], "thickness": [0, 5, 0]}],
     "colors": [
      {"id": "palm", "inside": ["top", "knuckles", "bottom", "wrist"], "fill": "skin"},
      {"points": [[240, 400], [380, 430], [500, 430], [520, 500], [240, 480]], "closed": true, "clip": "palm", "fill": "shade@0.6", "blur": 6}]}
  ],
  "defaults": {"line": {"fill": "ink", "thickness": 5}}
}
```

**Hands:** as long as the face from chin to hairline. The palm is a box, about half the length; the fingers are the rest. The middle finger is
longest, the little finger ends at the ring finger's last joint, and the thumb leaves from the wrist side at about 45°. Group two
fingers together: evenly spread fingers look like a rake. When hands are not the point, hide them in pockets, behind things or off the panel.

**Clothes** hang from points of tension: shoulder, elbow, hip, knee. Folds start there and fan out, 3 to 5 tapered lines per place, never
evenly spaced.

## Perspective

**Do not work out vanishing points by hand.** Set a `camera` and write the world in metres as `[x, y, z]`: right, up, away.

```json
{
  "size": [1400, 900],
  "background": {"type": "linear", "angle": 90, "colors": ["#7fb7d8", "#f6e7c8"]},
  "defaults": {"line": {"fill": "#1d1522", "thickness": 3}},
  "camera": {"position": [0, 1.6, 0], "yaw": 25, "fov": 65, "horizon": 500},
  "layers": [
    {"name": "ground", "solids": [{"plane": [[-80, 0, 0.5], [80, 0, 0.5], [80, 0, 200], [-80, 0, 200]], "fill": "#a39a8c", "shade": 0, "line": false}]},
    {"name": "houses", "solids": [
      {"box": [5, 0, 8, 8, 6, 8], "fill": "#d9825b", "windows": {"grid": [4, 2], "fill": "#4b5a70"}},
      {"box": [5, 0, 17, 8, 9, 10], "fill": "#e8c07a", "windows": {"grid": [4, 3], "fill": "#4b5a70"}},
      {"box": [-14, 0, 12, 8, 7, 12], "fill": "#8fa58c", "windows": {"grid": [5, 2], "fill": "#4b5a70"}}]},
    {"name": "fence", "lines": [
      {"start": [3.6, 0, 6], "end": [3.6, 1, 6], "repeat": {"count": 16, "offset": [0, 0, 1.2]}},
      {"start": [3.6, 0.9, 6], "end": [3.6, 0.9, 24]}]}
  ]
}
```

* **The horizon is the viewer's eye level.** Everyone standing on the same ground as a standing viewer has their eyes on the horizon, near or
  far. Low horizon: the subject looms. High horizon: it looks small and watched.
* To put people in the scene, get their size: `inkscript guide perspective scene.json --person 2,8` returns the page position of head and feet
  for a person at x = 2, z = 8. Place the figure there with `origin` at its feet.
* `yaw` 0 is one point (corridors, calm, symmetry); 20-40 is two points (streets, corners); add `pitch` 15-30 for towers from below or a bird's eye view.
* `fov` 35-50 is calm, 60-75 is the usual range, 90 and more is dramatic and distorts the edges.
* For a room, use one box with `"inside": true`.
* **Build interiors from these parts:** walls are one `inside` box; window panes are repeated `polygon`s on the wall; the same panes with a `cast` are the light on the floor;
  rugs, hoops and railings are `ring`s; pots, tables and lampshades are `cylinder`s; furniture is `box`es with a `shadow`. Draw people, plants and beds flat as symbols
  and give them a 3D `position`: the size follows. `inkscript new room.json --template room` is a start.
* **Space is a feeling.** For lonely or vast: a wide `fov`, a high ceiling, furniture pushed to the walls, small figures, and a large bare floor with one patch of light. For cosy: a long lens,
  overlapping furniture, things cut off by the frame.
* **Halls and other huge rooms:** repeat one unit into the distance (window, pilaster, beam, patch of light, all with the same spacing), set `"depth": 5` in `defaults.line` so far lines
  thin out, make the far end lighter, and put one small familiar thing in the middle distance. A stairwell, a tiny door at the end or treetops below the windows say how big the place is.
* In one layer solids lie under shapes. Boxes that belong on top of a shape (steps in a dark stairwell) need a layer after it.
* A wide view stretches round things near the bottom corners. Keep foreground objects further than twice the camera's height away.
* **Depth without lines:** farther means lighter, bluer, less contrast, thinner lines, less detail. Overlap things on purpose, with a foreground,
  middle and background in every wide shot.
* Put a soft dark ellipse under everything that stands on the ground. Without it, things float.

## Inking

* **Line weight is depth and light.** Thick: outer contours, near things, the shadow side, undersides. Thin: inside details, far things, the lit
  side. On a page 1600 wide: contours 6-9, inner lines 3-5, details and texture 1-3.
* Hardly any line should have an even thickness. `[2, 8, 3]` for contours, `[0, 5, 0]` for folds and hair, `"ends": "taper"` for flicks.
* Machines and buildings: even lines, `"join": "miter"`. Living things: curves with pressure.
* Leave lines open where strong light hits. Do not outline cheeks, or every tooth.
* Solid blacks give a page weight. Aim for a clear black area in most panels: hair, a coat, a shadow, a night sky.
* `"wobble": 1.5` makes straight lines look hand-made.

## Light and colour

1. **Choose one light source per scene, and say where it is** before you colour. Every shadow must agree with it.
2. Flat colours first. Then *one* shadow tone per surface, as a clear shape. Then a few highlights. Soft gradients everywhere look like plastic.
3. Shadows are not the base colour plus black: shift them toward blue or purple and make them richer. Skin `#eebb94` shades to `#b8705c`.
4. Hard edges for cast shadows, soft (`blur` 5-15) where a round form turns away. For soft form shadow between two `at` colours, use a `"thickness": 0` line with `blur`.
5. Limit a scene to 4-6 hues, with one saturated accent on the thing that matters. Warm against cool separates figure and background.
6. Check the values: squint, or picture it in grey. The figure must be clearly lighter or darker than what is behind it.
7. A thin rim of light on the edge away from the main light, or a layer with `"blend": "screen"`, makes a night scene. A `multiply` layer over
   everything sets a mood.
8. Texture with restraint: `halftone` for skies and shadows, `hatch` for grit, `noise` for smoke and stone.

## Pages

**Adapting a story, or more than one page? Read [SCRIPTING.md](SCRIPTING.md) first** (or `inkscript docs scripting`): how to choose the beats, plan pages, decide what each
panel shows and write the words.

**Before drawing, write the script**: for each panel, one line with what happens, who is in it, the shot, and the words. One action per panel.

* 4 to 6 panels on a page; 1 to 3 for a big moment. The largest panel gets the most important beat. Wide panels slow time, narrow ones speed it up.
* Readers go left to right, then down. (Manga: right to left. Place panels and bubbles accordingly.) Keep gutters equal.
* **Change the shot** from panel to panel: wide to establish the place, medium for action, close-up for emotion, detail for a clue. No two alike in a row.
* Keep characters on the same side of each other through a scene. Let them look **into** the panel and toward the next one.
* Do not centre everything. Put the subject on a third, and leave room for the bubbles **before** you draw.
* Crop with purpose: at mid-thigh, waist, chest or through the top of the hair. Never at a joint, never just touching the chin.
* End the page on a question or a reveal.

Structure: `characters.json` with the palette and `symbols`; one file per page that includes it; a `book.json` with
`{"pages": ["page1.json", "page2.json"], "output": "book.pdf"}`. A symbol holds one drawing of a character with a hidden layer per expression
(`mara` here comes from the `characters` template):

```json
{
  "size": [1600, 1200],
  "include": "characters.json",
  "layout": {"margin": 50, "gutter": 24, "rows": [[1, 1.4]]},
  "panels": [
    {"id": "calm", "drawing": {"background": "#b0576a", "layers": [
      {"use": "mara", "origin": [640, 900], "position": [300, 860], "scale": 0.72}]}},
    {"id": "shock", "drawing": {"background": "#ffb545", "layers": [
      {"name": "burst", "lines": [{"generate": "focus", "center": [430, 560], "inner": 380, "thickness": [16, 0], "fill": "#7a1330"}]},
      {"use": "mara", "origin": [640, 700], "position": [430, 620], "scale": 0.9, "hide": "smirk", "show": "shock"}]}}
  ],
  "bubbles": [
    {"panel": "calm", "position": [330, 150], "text": "It's only a drill.", "tail": [350, 330], "caps": true, "bold": true}
  ]
}
```

Draw a character at least twice: front or three-quarter, and in profile or from behind. Reuse them everywhere, so the person stays the same.

### Lettering

* Give a bubble only `text`, `position` and `tail`. It sizes itself. Keep it to 25 words, three bubbles to a panel.
* Bubbles are read top left first. The first speaker's bubble goes highest and furthest left.
* Out of room, or a speaker outside the picture? Stick the bubble to the border: `"edge": "left"`. Narration: `"edge": "top-left"` with `"type": "caption"`.
  "To be continued": `"edge": "bottom-right"`, `"type": "round"`, in yellow. One or two to a page; the rest float.
* The tail points **toward the mouth** and stops well short of it. It must not cross a face or another tail. Bubbles never cover faces,
  hands or the action; empty sky and wall are for bubbles.
* Comic dialogue is set in capitals: `"caps": true, "bold": true` in `defaults.bubble`, `font_size` 30-36 on a page 1600 wide. Stress one word with `"italic": "word"`.
* Types: `shout` for yelling, `whisper` for a hushed voice, `thought`, `electric` for radio and phone, `caption` for narration. Do not shout twice in a row.
* **Sound effects are part of the picture.** Font `Bangers`, 5-8 times the dialogue size, rotated, warped, outlined in dark then white. Let
  them break the frame but not cover the face.
* `focus` lines for shock and impact, `speed` lines for motion, along the direction of movement.

## Check before you call it finished

Look at the full page, then crop into every face and hand. Ask:

1. At thumbnail size, is it clear what happens and where to look?
2. Do faces look the intended way, with matching eyes and the right emotion? Is the head sitting on the neck?
3. Zoom in on every window, cage and fence: does a bar cross an eye? Move the figure, not the bars. Do any lines show through things in front of them? Any unfilled slivers, loops at corners, floating feet?
4. Does all light come from one side? Does the figure stand out from the background?
5. Are bubbles in reading order, clear of faces, with tails toward the right speaker? Any typos?
6. Is a character the same in every panel?
7. `inkscript validate file.json --strict` passes.

Fix the worst problem first, render, and look again. If a shape will not come right after two attempts, delete it and draw it with fewer points.

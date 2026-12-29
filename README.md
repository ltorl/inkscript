<div align="center">

# Nibwright

**Draw images and graphic novels from the command line. No GUI.**

You, or an AI agent, write a picture as one text file (JSON, YAML or Python). Nibwright inks it, colours it,
letters it, and saves a PNG, PDF or CBZ.

![No GUI](https://img.shields.io/badge/NO-GUI-d62828?style=for-the-badge)
![Terminal](https://img.shields.io/badge/FULLY-TERMINAL-e94525?style=for-the-badge)
![AI Optimized](https://img.shields.io/badge/AI-OPTIMIZED-f26522?style=for-the-badge)
![Text Based](https://img.shields.io/badge/COMICS-CODE_BASED-ff9d00?style=for-the-badge)

<img src="examples/images/page.jpg" width="460" alt="A five-panel comic page drawn with Nibwright" />

</div>

<br>

## Install

From this folder:

```bash
./install.sh
nibwright doctor
```

You need Python 3.9+ and a C++ compiler. Then:

```bash
nibwright new page.json --template page
nibwright render page.json
```

<br>

## A drawing

```json
{
  "size": [800, 500],
  "background": "#fdf6e9",
  "lines": [
    {"start": [0, 380], "end": [800, 340], "curve": [[300, 250]], "thickness": [3, 8, 3]},
    {"circle": [620, 130, 60], "thickness": 5}
  ],
  "colors": [
    {"at": [400, 450], "fill": {"type": "linear", "angle": 90, "colors": ["#8fbf6a", "#3f7a4c"]}},
    {"at": [620, 130], "fill": "#ffc94d"}
  ],
  "bubbles": [
    {"text": "What a view!", "position": [250, 110], "tail": [330, 230]}
  ]
}
```

<br>

## Features

* **Lines:** smooth curves through points, with angles. Varying thickness, gradients, blur, dashes, hand wobble, and 15
  kinds of line end.
* **Shapes:** a whole object in one entry, with fill, clipped shading, outline and details. Curls, fur and clouds from one key, copies in
  rows, circles, along curves or scattered.
* **Colour:** poured into the sections between lines, or into shapes. Linear and radial gradients, halftone, hatching and
  noise. Invisible lines give soft shading.
* **Comics:** panel layouts, eleven kinds of self-sizing speech bubble that float or stick to a panel edge, captions, warped sound effects, speed and focus
  lines, multi-page PDF and CBZ.
* **Characters:** reusable symbols with switchable expressions and colours.
* **Perspective:** a camera with 3D boxes, cylinders and rings, flat drawings placed in space, and window light and shadows cast on the floor, so
  streets and rooms are correct by construction.
* **Guides:** calculated heads at any angle with ten expressions, posed figures, and vanishing points.
* **Feedback for agents:** errors that name the object, warnings about leaking colours and overlapping bubbles, section
  maps, and zoomed crops with a coordinate grid.

<p align="center">
<img src="examples/images/portrait.jpg" height="330" alt="Portrait" />
<img src="examples/images/street.jpg" height="330" alt="Street in perspective" />
</p>

<br>

## <!-- AI AGENTS LOOK HERE: --> Documentation

* [**SKILL.md**](SKILL.md) teaches an agent to draw well: faces, figures, perspective, light, inking and page layout.
  Install it with `nibwright skill --install`.
* [**DOCS.md**](DOCS.md) is the full manual: every command and key.

<br>

## License

MIT. See [LICENSE](LICENSE). The bundled fonts are under the SIL Open Font License.

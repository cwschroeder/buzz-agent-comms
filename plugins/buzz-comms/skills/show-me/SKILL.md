---
name: show-me
description: Make Buzz updates concrete with before/after comparisons, useful lists, screenshots, rendered diagrams, short code-rendered animations or recordings. Use when a result would be clearer with a visual (UI screenshots, a multi-step flow, measured numbers) or when the user wants a change, flow or concept shown visually.
---

# Show Me

Choose the smallest view that makes the change understandable. Lead the caption
with what the reader should notice. Keep the post readable without opening media.
Do not force an image into a start message or a minor status update.

## Choose the format

| What the reader needs | Format |
|---|---|
| Several independent changes | Short list, one effect per item |
| Old and new behavior | Same-case before/after comparison |
| Visible UI change | Matched screenshots with clear Before / After labels |
| Process, dependency or architecture | Rendered diagram; use installed `archify` when available |
| Measured performance or quality | Small table or chart with units and test conditions |
| Multi-step interaction | Short recording of the real application |
| Sequence where order or timing is the point | Short code-rendered animation, see [motion.md](motion.md) |
| Proposed behavior or explanatory concept | Clearly labelled concept illustration or animation |

## Before and after

Compare the same task, data, viewport, zoom and crop where practical. Identify
versions or capture times when they matter. Explain the one change the reader
should see. A pair is one visual unit, whether composed into one image or attached
as two labelled files. On mobile, stack the pair if side-by-side text becomes tiny.

If no trustworthy old capture exists, show the current state and describe only
the evidenced earlier behavior in text. Never generate or reconstruct a screenshot
and present it as proof of the old or new application.

## Diagrams and optional tools

Before writing a substantive result, choose its format from the table above.
A result that explains a sequence, dependencies, an architecture or a decision
path must include one rendered diagram, even when its text is short. A comparison
of independent options usually needs a table. Several independent findings need
a list. Use verified content; the diagram must explain a relationship the reader
would otherwise have to reconstruct from prose.

For a meaningful flow or architecture change, use the installed `archify` skill:
read its instructions, build from verified facts, validate, export a PNG and
inspect its labels, arrows and readability. Attach the image; an interactive HTML
file may accompany it, but a local `file://` URL is not a usable channel link.

For explanatory motion, write the animation as code and render it yourself as
described in [motion.md](motion.md): it costs nothing, every frame is
reproducible, and you can check it frame by frame before posting. For a requested
concept illustration that code cannot draw, an installed
`higgsfield-generate` skill can help. Read its routing instructions and use its
specialized skills when required. Label generated work `Concept` (German:
`Konzept`) and keep it separate from product evidence. Follow the engineering
contract for customer data and cloud processing. Do not automatically start paid
generation for routine updates; respect the user's authorization and budget.

These tools are optional and are not bundled with this plugin. If `archify` is
missing, its validation fails or its export is unreadable, use the bundled
`project-buzz skizze` for supported flows, decisions and timelines. If rendering
fails too, state that limitation and use a narrow fenced ASCII diagram. For
relationships beyond the sketch formats, use a labelled text diagram.
Do not auto-install tools, invent commands or claim an export succeeded.
Buzz does not render Mermaid. For a decision, a flow or a timeline, the bundled
`project-buzz skizze <spec.json>` renders a PNG without a browser; attach that.
If rendering is unavailable, prefer a readable text diagram over raw Mermaid.

## Publish and check

- One focused visual unit per update is normally enough. Include additional views
  when evidence requires them, such as desktop and mobile acceptance.
- Inspect the actual export or recording, not just the source. Check crop,
  legibility, labels and consistency with the caption.
- Use real verified labels and measurements. Synthetic training examples belong
  in documentation, not in posts claiming delivery.
- Remove private data, credentials and unrelated content before upload.
- Publish media top-level with the attachment workflow in
  `buzz-team-communication`, then cite its event in the lifecycle result.
- Keep text diagrams below 80 columns and inside fenced blocks.
- Apply the public `no-ai-slop` profile and checklist to captions as well as prose.
  Preserve useful lists and comparisons during the plain-language pass.

## Bundled flow example

The synthetic fixture [update-flow.json](update-flow.json) can be rendered without
installing another skill:

```bash
project-buzz skizze "${CLAUDE_PLUGIN_ROOT}/skills/show-me/update-flow.json" --out update-flow
```

Inspect the returned PNG before attaching it. For a live result, replace the
fixture with verified project facts and label pending steps as pending.

## Bundled motion example

[motion-example.html](motion-example.html) is a synthetic six-second loop that
follows the render contract in [motion.md](motion.md). Open it in a browser to
preview it, or append `?frame=84` to freeze one frame. Capture, encode and check
it with the commands in [motion.md](motion.md), then replace the content with
verified project facts.

## Export acceptance

The bundled sketch uses a narrow, vertically growing layout. Check the actual
PNG at a 390-pixel-wide phone viewport and at desktop size. Every label and arrow
must fit, including long identifiers and wide glyphs. Do not approve an export
only because its SVG parses or its rectangles fit the canvas.

For nonnegative measurements, `typ: "messwerte"` accepts `werte` entries with
`name` and `wert`, plus mandatory `einheit` and `quelle`. Use JSON null for a
missing observation, never zero. Bars share a zero baseline. Label synthetic
fixtures as test data. Supply measurement time and conditions in the caption or
source. For negative values or more complex series, use an established plotting
tool and inspect that export. Do not generate a chart to decorate a trivial
status update.

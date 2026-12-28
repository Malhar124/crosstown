# Design rules

Use only the values in `app/tokens.css`. Do not add a color, font size, space, or radius without a change there.

**Layout**
- One left edge for each page (`--edge`) and one in the chat panel (`--inset`). Align text, buttons, and tables to it.
- Button labels have 1 to 3 words on one line. If the row is too narrow, move the button to a new row.
- No sideways scroll at 320 px. Correct the cause, do not hide the overflow. Only wide tables, formulas, and code can scroll.
- Full-screen height uses `svh`.

**Color**
- Neutral colors use one warm hue. Change only the lightness.
- Each model has one color: green is local, blue is small, red is medium, lilac is large. Yellow is the router. A word
  always gives the same information.
- No shadows and no gradients. If you add one: tint the shadow with the background hue, and ease the gradient.
- To fade elements that overlap, fade the parent.

**Text**
- Below 18 px, use weight 500 or more. Contrast is 4.5:1 or more.
- Code uses `--code` with slashed zeros. Normal text does not.
- A highlight goes past the text on each side. The text stays on the left edge.
- An error gives the problem and the action in words.

**Motion**
- 24 frames each second or more. Animate only position, scale, opacity, and clip.
- `prefers-reduced-motion` stops all motion.
- Keep the 3 px focus ring.

**City**
- Only real data moves or lights: no train without a question, and no building without a request.
- The subject sets the shape only. Height is time, light is tokens, and color is the model.
- A new building needs its words in `gateway/crosstown/district.py`, a name in `lib/skyline.ts`, and a shape in `lib/draw.ts`.
- The animation follows the answer. It never delays it.

**Pages**
- Each page has its own title and description. The preview image is `app/opengraph-image.png`, 1200 x 630 px.

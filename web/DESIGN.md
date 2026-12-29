# Design rules

Use only the values in `app/tokens.css`. Do not add a color, font size, space, border, or radius without a change there.
A test in `lib/lib.test.ts` finds each margin, padding, border, and text size that is not a token.

**Self-evident**
- A person must see what to press, what is selected, and what occurred, without a thought. If a control needs a
  sentence, change the control first.
- One look has one meaning. A frame is a control. A thin line only separates.
- Color is never the only sign. Add a line, a fill, or a word.
- A link in a text has a line below it. An action that nobody can undo needs a second step, and "Keep" has the focus.
- The same control stays in the same place on each page. The logo and "Chat" go to the open chat.
- Remove words before you add them.
- A login is an offer, never a gate: one line tells what it gives, and the app works without it.
- The decision of the router is the main idea, so it is below each answer: model, reason, time, and cost. "Details" has
  only the values that few people need.

**Layout**
- One left and one right edge for each page (`--edge`), and one in the chat panel (`--inset`). Align text, buttons, and
  tables to it. Lines, tables, and charts end at the right edge, below the last button of the header.
- Button labels have 1 to 3 words on one line. If the row is too narrow, move the button to a new row.
- No sideways scroll at 320 px. Correct the cause, do not hide the overflow. Only wide tables, formulas, and code can scroll.
- Full-screen height uses `svh`.
- On a phone, the chat gets the space: after the first question, the city is a low strip, and the help for "Auto" goes away.
- From 1100 px, a person can drag the line between the chat and the city, or move it with the arrow keys. The limits are
  `--panel-min` and `--city-min`. The city always gets the space that is left, and the place in the chat does not move.

**Space**
- The space tells what belongs together. Use the smallest space that is correct:

| Space | Between |
|---|---|
| 4, 8 | Parts of one thing: a title and its note, a label and its field, buttons in a row |
| 12, 16 | Inside a control, between paragraphs, between text and its buttons |
| 24 | Groups in one part |
| 32 | The edge of the page and of the panel, and parts of one topic |
| 48 | Two topics, or two questions in a chat |

- Put a space above an element, not below it. Then two spaces do not add up.

**Borders and sizes**
- `--border-line` (1 px, `--line`) separates rows and parts. You cannot press it.
- `--border-frame` (2 px, `--frame`) is around each button and field. Hover makes it `--text`.
- A button that comes again on each row ("Delete" in History, "Copy" on code) has no frame before the hover, so that the
  text of the row is stronger. The question "Delete forever" or "Keep" has its frames.
- `--border-mark` (3 px) is the present page, the focus ring, the logo, and a quote.
- A button is `--target` high (44 px). A field and its button are `--field` high (56 px).
- Radius: `s` for code in text, `m` for controls and boxes, `l` for the chat panel only.

**Color**
- A yellow frame or fill is the main action of the page. A red frame disconnects, deletes, or tells an error. All other
  frames are neutral.
- Titles, large numbers, and your question are cream (`--text`). Their size makes them strong, so yellow and red keep
  their meaning.
- Neutral colors use one warm hue. Change only the lightness.
- Each model has one color: green is local, blue is small, red is medium, lilac is large. Yellow is the router. A word
  always gives the same information.
- No shadows and no gradients. If you add one: tint the shadow with the background hue, and ease the gradient.
- To fade elements that overlap, fade the parent.

**Text**
- Four sizes: 16 px for buttons, notes, and tables, 18 px for reading and fields, 24 px for your question, 32 px for the
  title of a page (24 px below 1100 px).
- Goldman (`--display`) is for the logo, the titles, and the large numbers only. All other text is Chakra Petch.
- One thing has one look: a short question and a long question use the same font and size.
- A question shows a maximum of six lines, so that its answer is near. "Show all" is there only when text is hidden.
- Below 18 px, use weight 500 or more. Contrast is 4.5:1 or more.
- Code uses `--code` with slashed zeros. Normal text does not.
- A highlight goes past the text on each side. The text stays on the left edge.
- An error gives the problem and the action in words.
- Bars that a person compares have one scale, and the page tells it. A length without a value is not true.
- Text in a chart keeps its size on a phone. Use percentages for positions, not a `viewBox`.

**Icons**
- An icon always has its word beside it. A person must not guess. Do not make a button with only an icon.
- The logo of Google on "Sign in with Google" is the only icon with its own colors. Google asks for it.
- One icon has one meaning. All icons are in `components/Icon.tsx`: a grid of 24, a line of 2, no fill.
- Give an icon only to an action that comes again on many pages or answers. Other buttons have only words.

**Motion**
- 24 frames each second or more. Animate only position, scale, opacity, and clip.
- `prefers-reduced-motion` stops all motion.
- Keep the focus ring. It is yellow and has a space around the control.

**City**
- Only real data moves or lights: no train without a question, and no building without a request.
- One question is one building. A new answer to it builds it again on the same place.
- The subject sets the shape only. Height is time, light is tokens, and color is the model.
- A new building needs its words in `gateway/crosstown/district.py`, a name in `lib/skyline.ts`, and a shape in `lib/draw.ts`.
- The animation follows the answer. It never delays it.
- A building opens its chat. The name of a district shows a list of all its chats in the sky, and the open chat stays.
  The list covers no name of a district. "Close", Escape, an empty place, or the same name closes it.

**Pages**
- Each page has its own title and description. The preview image is `app/opengraph-image.png`, 1200 x 630 px.

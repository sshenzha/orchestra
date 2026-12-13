# Recourse design rules

One system for every page of the dashboard: Inbox, Cases, a case (Live, Overview, Agent, Evidence, Conversations, Log), Jobs and workflows, Supplier network and Integrations. If a page needs something new, add it here first.

## Brand

- **Mark:** a sphere drawn in horizontal lines, coloured amber to red to indigo. It is the logo, the agent and the AI label. Still when idle, lines scroll while the agent thinks, lines turn vertical while it speaks.
- **Wordmark:** `recourse`, lowercase, in Geist Mono.
- **Background:** the same mark, in grey, very large and faint at the bottom right, lines drifting slowly. No dots, no grid, no warm tint.

## Colour

| Token | Light | Dark | Use |
| --- | --- | --- | --- |
| `--ink` | #18181b | #ececf1 | Text, primary buttons |
| `--soft` / `--mute` | greys | greys | Secondary text, labels |
| `--accent` | #5b5bd6 (indigo) | #8e8ff5 | The only accent: links, focus, selection, live work |
| `--warn` | same as accent | same as accent | Human approval. Never amber or yellow |
| `--ok` | green | green | Done, connected, confident |
| `--bad` | red | red | Errors, reject on hover |

Not allowed: amber or yellow anywhere outside the mark; the old blue #2e6bff; gradients other than the mark.

## Type

- **Font:** Geist for everything. Geist Mono only for codes (CP-2602, proof ids, tool names), keyboard hints and the wordmark.
- Numbers use tabular figures, in the same font as the text.
- Page titles are light and large. Panel titles are 14px, semi-bold. Labels are sentence case, never upper case.

## Building blocks

- **Panel:** a 6px box with a header (title and one-line subtitle, optional right-side status) and rows. Everything on every page is panels.
- **Row:** optional icon, a title, a small grey tag, a one-line detail, a right side. Icons only when they mean something: document or phone on evidence, step icons on the Agent tab, company logos. No decorative icons.
- **AI panel:** a panel with the mark, an "AI" label, a cool tint, a shimmer while thinking. Always foldable.
- **Summary bar:** one slim box of label and value cells. Used at the top of a case, the inbox detail and Cases.
- **Status:** a small dot and words in rows; a pill badge only in page headers.
- **Selection:** a soft indigo tint, with a thin indigo edge on lists. Never a black outline.
- **Controls:** a checkbox to tick off approval items and follow-ups, a switch for anything on or off, a Connect button for integrations. Switches, sliders and checkboxes use the brand indigo when on. Primary buttons are ink (black in light, white in dark). No browser-default blue.

## Words

| Say | Do not say |
| --- | --- |
| Human approval | Needs your approval, a person decides, waiting for you |
| Agent (the tab) | How it decided |
| Live, Replay | Workflow (the tab) |
| Conversations | Calls, Communications |
| Supplier network | Knowledge graph, company brain |
| Jobs and workflows | Configurator |
| agent can act | can act |

Plain, short sentences. No em dashes. No PolyAI or Twilio in the product.

## Motion

- Live work moves: the mark's lines, the stage bar, the call waveform, the streaming activity feed.
- Nothing else moves except gentle fades and the drifting background mark. Respect reduced motion.

## Layout

- Sidebar (foldable to icons with `[`), the page, the agent panel (hideable with `]`). When the agent panel is hidden, a floating agent bar appears; ⌘K opens the command palette anywhere; D switches light or dark.

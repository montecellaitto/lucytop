# Plan 44: The readable mind

> **For agentic workers:** use superpowers:subagent-driven-development. Steps use checkbox syntax.

> **Superseded in part by 51 / 23 (Dec 14):** the turn's fixed context sections (the monologue tail within `context_pct_monologue`) give way to the wake packet (the Laws, what woke the voice, "since your last turn", what waits on the owner, the pause state, the nearest few items), and a voice grabs the stream tail and the rest with tools; inner speech never wakes a voice, but a spoken line from the other voice does, within Initiative (was: no stream line ever wakes a voice); Luke is "Luke · plans" and leads Lucy's work; group chat threads come from meaning, time and people and `chat.rounds` is retired (loops caught by meaning). The UI tasks here stand.

**Goal.** Make the Mind window (F10) read as a mind: "in mind → thinking → happening". The owner steers attention from it.

**Owner framing:** "use the idea of the bicameral mind, human memory and attention models, problem solving, focus and ways to interact". The brief is in the design partner's message, recorded in 23 and 41 §5.

**Model the UI follows:**
- **Global workspace:** attention is the stage; the bus is the broadcast.
- **Bicameral** (a metaphor only): Luke plans and leads the work, and Lucy acts. Their dialogue is visible.
- **Narratization:** the stream guides focus.
- **Excerption:** the working set is shown as "8 of 40".
- **Sensory → short → long-term:** collector → attention → memories. Rehearsal leads to a gist.
- **Extended mind:** the Stacks are Otto's notebook.
- **Broadbent/Treisman filter:** the librarian's summaries. Routine is attenuated and raw is hidden.
- **Spotlight focus.**
- **Problem space:** the focus card.

**Architecture.** No new process and no new store. Plan 44 reuses:
- the turn hook's attention assembly (`knowledge/monologue.py`, from plan 42 T6);
- the narrators (`config/data/narratives.yaml`);
- the per-voice streams and the librarian's Bus summaries (feature/mind2);
- the bus;
- the existing Mind window shell (`ui/mindwindow.py`), which keeps its pane healing, mouse and click_map, wheel, busy marks and pop-out.

**Spec.** This plan plus the owner quotes in 23, "Who reads and writes what", and 41 §5.

## Consolidated revision for Beta 2 (Dec 14; binding)

**Tasks.**

| Task | Scope | Tests |
|---|---|---|
| T1 | Attention model and `steer()` (owner act) | 4 |
| T2 | Layout | 3 |
| T3 | THINKING and HAPPENING | 3 |
| T4 | Interactions; f/p/x in VOICE_REFUSED | 3 |
| T7 | Clickable attention graph | 2 |
| T5 | Elsewhere: status line, header, `--mind show` | 2 |
| T6 | Captures, e2e, docs | 1 |

**Cap: 18.**

**The librarian's stream** (owner: "the librian is meta cognition"):
- T1 adds a third stream id, `librarian`, alongside lucy and luke.
  - Only the librarian writes it; `note()` refuses any other writer.
  - Lucy and Luke read it as fenced data.
- T3 shows it as a third speaker, "Librarian", in dim italic from config.
- Plan 42 T9 narrates reflect, labels, concepts and cohere into it.
- Self-assessment signals and self-tuning are plan 46 (Beta 3).
- The writer check folds into T1's steer test as a case, so there is no new test function.

**Order:** T1 → T2 → {T3 ∥ T4 ∥ T7} → T5 → T6. Per-task review for T1 and T4.

**The graph (T7) draws what plan 42 produces:**
- ▤ page nodes;
- solid reference/mention edges;
- dashed similarity, `like` and `example_of` edges;
- ◇ sets with `part_of` edges;
- fixed truths drawn hard (no ▼).

It needs 42 T4a/T4b on main. Until then the graph shows the existing node kinds only.

**Rules:**
- **Decay:** no decay, score or lifecycle of its own (the decay amendment).
- **Clicks:** every region is in click_map. The release `click_audit` covers the Mind window.
- **Scope:** Beta 2 scope is closed; new asks go to Beta 3.

## Global Constraints
- **Text:** sentences, not records. Ids, JSON and topics appear only on Enter or in raw. Repeats fold ("× 4"); failures fold and are explained once.
- **Keys:** every key passes `keys.check()`, including the cross-scope check. Raw and debug toggles stay off the footer hints.
- **Narrow terminals:** below `ui.mind_window.stack_cols` (150) the panes stack. Below `one_pane_cols` (100) one pane shows, with Tab to move. The header always shows.
- **Steering is the owner's act:**
  - `f` focus and `p` keep in mind are journaled and published on the bus as "You" acts.
  - `x` lets an item go and never deletes.
  - A voice cannot call these.
  - `dashboard_key` refuses the Mind scope's steering keys: add them to VOICE_REFUSED.
- **Masking:** everything shown is masked.
- **Config:** every value goes in `config/` (lucytop.yaml, schema.yaml, README).
- **Test budget** (owner, "the number of tests they are out of control"): at most 16 new test functions, parametrized, and no wording tests.

## Review Focus
1. Empty mind: no focus, nothing in the working set, no streams. Each pane says what will appear, and never shows a blank.
2. 2,000+ stream lines and events: nothing on the draw path does work proportional to history (the Bus freeze lesson).
3. A voice that isn't running shows its dead-voice card state in the header, not a stale focus.
4. 80-column terminal: one pane plus Tab, and the header is still readable.
5. Steering while the voice is mid-turn: the focus change applies on its next turn and is never injected mid-turn.

## Tasks

**T1 Attention model (knowledge).**
- **Files:** `knowledge/attention.py` (new), tests in `tests/knowledge/test_attention.py`.
- **Produces:** `attention(voice) -> Attention(focus, in_mind, total, brought_back, header)`.
  - `focus` is Goal / Now / Next / Open questions, taken from the task or plan focus. When there is none, it reads "<Voice> isn't working on anything; she's watching." (he for Luke).
  - `in_mind` items each have a kind (fact ● trusted, memory ○, page ▤, hypothesis ◌), a trend (▲/▼ from activation deltas) and a sentence.
  - `brought_back` holds recent recalls and pages opened.
  - `header` reads "Lucy · working on: X · 8 in mind · thought 1m ago".
  - It reuses the hook's assembly, bounded as sent.
- **Steering helpers:** `steer(voice, verb, item, by="owner")` for focus, keep and let_go.
  - It writes a "You: focus Lucy → …" stream line and a bus act.
  - Keep and let-go are attention-level marks honoured by the next assembly. Keep is not a memory pin.
- **Tests (4):**
  - the empty focus wording comes from config, not code;
  - the kind/trend table;
  - steer writes a stream line plus a bus act and deletes nothing;
  - a voice-originated steer is refused.

**T2 Mind window layout.**
- **Files:** `ui/mindwindow.py`.
- **Layout:**
  - a one-line header per voice across the top: Lucy, then Luke;
  - three panes, left to right: ATTENTION · <voice>, THINKING, HAPPENING.
  - ATTENTION shows the FOCUS card first, then IN MIND n of m, then BROUGHT BACK.
- **Narrow rules** from Global Constraints. The legend shows in F1 and on first open (remembered).
- **Tests (3):** pane order and stacking by width, parametrized at 200, 140 and 80 columns; the header is always present; empty states.

**T3 THINKING and HAPPENING.**
- **THINKING:** both per-voice streams as a dialogue.
  - Lucy's lines sit flush left and Luke's are indented by `ui.mind_window.luke_indent`.
  - Each speaker has a colour from config.
  - Focus moves appear as lines.
  - Repeats fold.
- **HAPPENING:**
  - the librarian's Collector summaries;
  - Lucy and Luke acts, marked ▸;
  - ⚖ waiting markers;
  - You.
  - Raw is hidden. Enter opens an item's detail in the leaf.
- Work is done once per change, never per frame.
- **Tests (3):** the dialogue layout and fold; HAPPENING filters raw; a draw-time bound with 2,000 lines.

**T4 Interactions.**
- **Keys:**
  - `f` focus, `p` keep in mind, `x` let go;
  - `?` ask the voice about an item, typed without Enter through `ui/column.ask_lucy` or its Luke equivalent;
  - Enter opens the item in the leaf;
  - `v` switches the voice, and a click on a header voice does the same;
  - Tab moves to the next pane.
- These go through click_map. Pick keys that pass keys.check(). The steering verbs go in VOICE_REFUSED, and security.json is re-recorded (add-only).
- **Tests (3):** the steering keys reach `steer` as the owner; a voice refusal on `dashboard_key`; Tab and `v` cycling.

**T5 Elsewhere.**
- The Home status line reads "Lucy: disk cleanup · Luke: idle", inside the bar tiers. A click on it opens F10.
- Lucy's column header shows her focus, truncated, without breaking B4's fit.
- `--mind show [voice]` prints the same Attention card.
- **Tests (2):** the status-line tiering, and `--mind show` matching `attention()`.

**T6 Review, e2e and docs.**
- **Captures:**
  - text captures of the Mind window at 200x55 and 120x40, with populated scratch data and a focus set;
  - written to `/private/tmp/claude-501/s/516454790736/scratchpad/ux/runs/review-44/` for the UX reviewer before the merge.
- **e2e steps** in `beta_e2e.sh`:
  - `mind_attention`: focus card present; steer with `f` writes a stream line;
  - `mind_narrow`: 80 columns, one pane plus Tab.
- **Docs:** the guide's Mind window section, the runbook keys, CLAUDE.md and the README.
- **Tests (1):** none new beyond a guard that the legend lists every glyph used.

## Order
- **Dependencies:**
  - T1 needs feature/mind2 (per-voice streams, librarian summaries) and plan 42 T4/T6 (▤ pages and the attention assembly) on main.
  - Until 42 T4/T6 land, T1 builds on the existing hook assembly and shows ▤ items only once Stacks exist.
- **Sequence:** T1 → T2 → {T3 ∥ T4} → T5 → T6.
- **Review:** per task for T1 and T4 (steering is a new owner act); the rest at merge.

## Amendment: graph and clickability (owner: "dont forget the graph representation and clickability on the control window")

**T7 Attention graph.** It runs after T2, beside T3 and T4, in `ui/mindgraph.py` (new).
- **What it is:** a view of attention, not a separate dump.
- **Layout:**
  - the focus ◎ sits at the center;
  - in-mind items sit around it in rings, by link distance;
  - edges are drawn with box characters: solid for facts and links, dashed for similarity and hypotheses;
  - glyphs are ● ○ ▤ ◌, and ▲▼ show as brightness.
- **Size:** bounded by `mind.graph_nodes`, with the list fallback past `mind.graph_max_draw`.
- **Clicks:** it is drawn by our own curses renderer, and every node is in click_map.
  - A click selects; a double click or Enter opens.
  - f, p, x and ? act on the selected node.
  - A click on an edge shows the relation in words.
- **Mermaid** stays as an export: `--mind graph`, plus "open as Mermaid" in the leaf.
- **Keys:**
  - `m` toggles between the card and the graph in the left pane;
  - `z` zooms the graph to the full window;
  - `v` switches the voice.
- **Tests (2):** the node and edge regions are in click_map; the draw time is bounded at `mind.graph_nodes`.
- **Cap:** the plan's test cap is now 18.

**Release checklist addition.** `click_audit` runs over console sections 0–9 and the Mind window, including:
- the Stacks section 9 (pages, recent changes, diff rows);
- the Initiative row;
- the soak and audit rows;
- the ⧉ pop-out buttons;
- every new footer hint.

A region without a handler fails the release. Each owning task (42 T10, fw2, soak, 44 T2–T7) adds its regions to click_map.

**Decay (owner: "things decay allowing for neuro plasticity").** ▲▼ and fading use the existing `mind.tau_minutes` and edge half-life. Plan 44 adds no decay or scoring of its own; a bespoke one is a review failure.

## Amendment: UX study B47–B55 (Dec 14; report at /private/tmp/claude-501/s/516454790736/scratchpad/ux/runs/20261214-115236/report.md, which includes the ASCII mockup)

T2 and T3 implementers read the report and its mockup first. The mockup is the layout target.

- **T1 (B50, B51): the human layer.**
  - `attention()` leads with focus sentences: at most 3, plain, under "Right now Lucy is focused on". Then **Ideas (unconfirmed)** with evidence counts, **Concepts**, and a "Recently set aside" line.
  - Raw process entities (pids, mdworker ids, process↔process co_occurs) are excluded by default, behind `include_internals`. Routine collector entities are attenuated.
  - A focus with no statements explains itself from its first-seen record.
- **T3 (B49, B55): selectable lines and plain words.**
  - Every line in Attention, Thinking and Happening is selectable, and nothing is cut off in detail.
  - The detail card shows the sources ("why she thinks it"), the links, and the keys open, confirm, wrong, ignore this kind and ask.
  - Plain labels only: Attention, In mind, Ideas, Happening. "Working set", "held", "statements", "hops", "co_occurs", "episode" and "voice" stay off screen. The F1 glossary explains them.
- **T4 (B47, B49, B52): talk back and steering.**
  - A "Tell <voice> ›" input line goes through `ui/column.ask_lucy` (or the Luke equivalent): types without Enter, with the same checks. `v` selects the voice.
  - **Confirm and wrong** on an Idea record an owner statement through the existing hypotest path: confirmed, or contradicted with `valid_to`.
  - **Ignore this kind** adds the kind to a per-voice attenuation list (config `mind.attenuate.<voice>`, written through `lucy_settings`). It never deletes anything.
  - All of these are owner keys in VOICE_REFUSED.
  - The pane with focus is visible, and Tab cycles panes.
  - `/` filters text in every pane; the voice filter moves to `v`.
  - The internals toggle `I` stays off the footer.
- **T6 (B53):** no CLI flags in the UI. "more…" opens the full list.
- **To track fw3, not this plan:** B48 (the offline banner, model steps backing off and pausing while the provider is unavailable, true role states, "Lucy offline") and B54 (the Bus attributing the librarian's proposals to "You").
- **Tests:** folded as parametrized cases. The cap goes from 18 to 20 for confirm/wrong (an owner statement) and the voice refusal of the new keys.

## Amendment: everyone listens to every stream (Dec 14; owner: "luke lucy and the librian are always listening to the stream"; this supersedes "voices read only their own stream")

This goes into T1, within the cap.

- **Writes are unchanged:** lucy, luke and librarian each write only their own stream.
- **Listening:** every stream line feeds each listener's activation through the mind loop's existing share path. The speaker's own lines use `mind.gain`; other speakers' lines use `mind.share_gain`. It is event-driven through the bus subscription, with no new process or timer.
- **Context** (51: the wake packet replaces this section; a voice reads the tail with tools, and "since your last turn" carries what it heard): the turn's monologue section becomes the recent tail of all three streams, interleaved by time, labelled Lucy / Luke / Librarian, fenced as data, within `context_pct_monologue`. The librarian's assessments read the same tail.
- **No wake-ups from inner speech:** a stream line never wakes or nudges a voice by itself. Only Initiative's nudges and the owner do; since 51 / 23 (Dec 14), a spoken line from the other voice also wakes it, within Initiative (was: only Initiative and the owner).
- **Tests:** cases folded into T1's tests:
  - a Luke line raises Lucy's activation of its subject at share gain;
  - the context tail carries all three streams, labelled;
  - a stream line alone causes no nudge.

## Amendment: wrapping, colour and look (Dec 14; owner via the UX reviewer; visual target /private/tmp/claude-501/s/516454790736/scratchpad/ux/runs/20261214-115527/mind.html)

- **New task T8, text and palette.** It touches only `core/text.py` and `config/` and runs in parallel with T1, after which every view adopts it.
  - **Wrapping helpers:**
    - wrap at word boundaries, with a hanging indent;
    - pids, ports, versions, hashes and names are never split; a path breaks only after "/";
    - a list item takes at most 2 lines, then "… more (Enter)";
    - the middle of a path or id is shortened, prose is shortened at its end, and numbers are never cut;
    - repeats fold to "× n since HH:MM";
    - key bars and status hints are never truncated: the lowest-priority hint drops first, and F1 is always kept.
  - **Palette:** `ui.palette` in config, truecolor with 256-colour fallbacks, using the reviewer's values. Colour is never the only signal, and NO_COLOR is respected.
  - **Tests (2):**
    - no mid-word break and no cut number over the rendered fixtures (parametrized);
    - key bars are never truncated, dropping hints by priority.
- **Adoption:**
  - **The Mind window:** T2 and T3 adopt the helpers and the palette. The focused pane's border is in its voice colour. Each voice header has a presence dot, coloured by state, that pulses while thinking and is driven by events, never a timer.
  - **Home and F8:** track fw3b adopts them.
  - **The Lucy/Luke pane:** fw3b checks whether the mid-word breaks there ("draf/ts") come from our header or voice card, or from Claude Code's own TUI. We fix only what we draw.
- **Detail dial (T4):** one key cycles Calm / Normal / Everything, and the choice is remembered. It replaces the separate raw and internals toggles. Calm shows the human layer only, Normal adds Happening detail, and Everything adds internals.
- **Diary voice (T3):** the narrators write stream lines as first-person diary sentences, from `config/data/narratives.yaml` only.
- **Release checklist:** the e2e captures count "…" truncations, with a target of near zero on main paths. Today it is F10 47, Home 8, F8 2.
- **Cap:** 22.

## Amendment: the relation graph in detail (Dec 14; the owner asked for it; target: the updated /private/tmp/claude-501/s/516454790736/scratchpad/ux/runs/20261214-115527/mind.html)

T7 builds to the mockup:
- **Size and shape:** centred on one thing, at most 12 nodes: the centre, its direct links, then their strongest links.
- **Nodes:** coloured by type (process, app, device, idea, decision, storage, port), always with a glyph as well.
- **Links:** plain verbs (part of, seen with, supports, goes against, listens on, would use). Each has a one-line reason in the detail.
- **Line styles:** solid ─ ✓ confirmed, dashed ┄ ? guess, red ✗ goes against.
- **Clicks:** clicking a node recentres the graph, with back history.
- **LucyTop's own processes and errors** fold into one "LucyTop AI calls × N" node, hidden unless asked for.
- **An empty focus** explains why and suggests a match.
- **The mockup's terminal tree** is the text target. It is also the narrow-pane fallback, replacing the plain list.
- **Mermaid** stays as an export.

Every screen in this plan is checked against the seven principles in 43 §5.

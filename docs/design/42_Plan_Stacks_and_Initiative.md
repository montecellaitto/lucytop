# 42 · Stacks and Initiative: implementation checklist

> **For agentic workers:** use superpowers:subagent-driven-development or superpowers:executing-plans, task by task; follow `docs/design/11_Agent_Development_Framework.md`. Per task: the named failing tests → see them fail → implement → default suite → commit. Decisions here, not code.

> **Superseded in part by 51 / 23 (Dec 14).** The plan is built; these rulings change what it describes as current:
> - **people/ is readable by the voices** (owner: "people pages are for luke and lucy to learn preferences"): the local-only rule for people/, the title-only view for cloud voices and the `cloud: allowed` opt-in are withdrawn; secrets are masked as everywhere, and Law 4 holds (nothing leaves beyond the voices' own model calls unless the owner chooses). Whatever kind the owner leaves out of `stacks.cloud_kinds` still stays local (T3).
> - **Forget erases:** the owner's forget removes a page from the tree and from git history (fixed argv, behind ⚠, owner only), with every derived item that cites it (gists, concept examples); journal, bus and stream entries keep a tombstone without content (was: forget is a `git mv` to `archive/`). Archive stays for pages no longer active. I22 reads "never deleted except by the owner's forget".
> - **The wake packet** replaces fixed turn context: a voice wakes with the nearest few items and grabs pages with `stack_read` and recall (was: the turn context carries relevant pages).
> - **Luke is "Luke · plans"** and leads Lucy's work (was "Luke advises").

**Goal:** Stacks, the voices' own versioned Markdown library (references, projects, people, ideas, remember, instructions, research, media cards), read and written by the owner, Lucy, Luke and the librarian; and Initiative, an owner-set level per voice (0 Quiet · 1 Notice · 2 Suggest · 3 Act light) for how much the voices do without being asked.
**Architecture:**
- New modules:
  - `knowledge/stacks.py`: pages, front matter, paths, masking, archive;
  - `knowledge/stackgit.py`: fixed-argv git, one repo per Stacks folder;
  - `knowledge/indexers/stacks.py`: kind `stack`;
  - `knowledge/stacktidy.py`: the dreaming steps;
  - `plane/initiative.py`: levels, budgets, nudges, the turn mark;
  - `ui/sections/stacks.py`: Control section 9.
- Reused as they are: the guard, `store.mask_text`, recall, mind nodes and mention edges, `facts.py` statements (hypotheses only), the journal, `narratives.yaml`, dreaming's step loop, F12 (`plane/pause.py`), the tool catalog grades, `plane/handoff.py`'s pane delivery (`busy`, `type_into`), the leaf pane, and the `⚠` guard.
- The cloud boundary is enforced in `llm/gateway.py` (per route) and in the producers (recipes, recall, MCP tools, the turn hook).

**Tech Stack:** Python 3.11+, sqlite3 and the system `git` (Xcode CLT). No new dependency, no network.
**Spec:** design 41 (all of it), with the binding defaults in design 40, "Stacks and Initiative: execution":
1. Stacks live in `<data folder>/stacks/`, and `stacks.folder` overrides that.
2. Every change is a commit in a local git repo in the Stacks folder. The author is owner, lucy, luke or librarian, and pages are archived, never deleted (except by the owner's forget, which erases; 51 / 23, Dec 14).
3. ~~`people/` is never sent to a cloud model (`stacks.cloud_kinds` leaves it out).~~ **Superseded (owner, Dec 14: "people pages are for luke and lucy to learn preferences"; doc 23):** `stacks.cloud_kinds` carries every kind, people/ included; Lucy and Luke read people/ through `stack_read`, recall and the turn context. The kept-local mechanism (T3) stays for any kind the owner leaves out; people/ stays append-only for voices, secrets are masked, and the `--audit` check is `audit_kept_local_to_cloud`. The `people/` rules below describe the plan as first built.
4. Initiative is level 2 for both voices.
5. Media are linked, each with a `.md` card.
6. Plan 42 is built after fw1b, in the beta.

Names follow design 12.
**Base:** `main` after fw1b merges. Branch `feature/p42-stacks`. Worktrees per parallel set below; scratch sockets only.
**Not in this plan:**
- copying media, and transcripts or OCR of media;
- syncing Stacks across machines, and a remote git;
- a Stacks editor beyond `$EDITOR` and the leaf pane;
- level 3 for Luke beyond his catalog's light tools;
- any change to selfmod's `SCOPE` other than protecting the new keys.

**Execution corrections:** none yet. Corrections found during the build go here and win over the task bodies.

## Consolidated revision for Beta 2 (Dec 14; binding; this section wins over the amendment text below where they differ)

The owner's Beta 2 scope is closed. Anything new goes to Beta 3 unless the owner places it. The amendments below stay as the record of why. **Superseded:** "memories and pages point to each other" and "the librarian auto-links" are both replaced by "links are weak". Other amendments are folded in as listed here.

Rules on every task:
- **Safety fence:** every page is data, fenced with its author. `instructions/` is owner-only. Autonomous writes are attributed and hypothesis-only. Voice-authored pages get no ranking boost. F12 stops autonomous writes and nudges.
- **No logs in Stacks.**
- **Fixed truths are owner-only.**
- **Decay reuses the existing mechanisms.** A bespoke decay, score or lifecycle is a review failure.
- **Every UI region is in click_map.**
- **Test budget:** parametrized cases, no wording tests.

| Task | Set | Final scope (amendments folded in) | Tests |
|---|---|---|---|
| T1 Stacks core ✓ | 0 | Pages, front matter, confined paths, masking, archive, log-like refusal. Kinds: books, journals, sets, concepts. Stable page `id`. Text references `[[memory:<id>]]`/`[[stack:<id>]]`. `sets/` members with the cycle refusal, failing closed at `stacks.sets.max_depth`. `fixed: true` and ```fixed are owner-only, with the `fixed_spans()` helper. | 4 |
| T2 Versions in git | 1 | As planned, plus folder adoption (the `.lucytop-stacks` marker; a non-empty folder is refused). | 3 |
| T3 Cloud boundary | 1 | As planned. It is applied at recall to `people/` hits, one-hop partners and set members (never at indexing). | 3 |
| T7 Initiative core | 1 | As planned. `initiative.CAPS` ≥ the schema maxima; the 30 s `quiet_seconds` floor is in code. | 4 |
| T4a Index and recall | 2 | Every page kind and every memory (seed, gist, auto, owner, voice; pinned or not) goes into chunks, `fast` (plus `long` by route, never mixed) and FTS. Re-embedding is coalesced on `stack.write`, by hash; the mtime sweep is the backstop. Archived items are ranked down and never dropped. One fused, labelled recall, with the keyword fallback. A narrow guard exception lets the librarian read the Stacks folder. Page nodes in the mind use the existing edge decay. Fixed statements are owner facts, hard (no decay); a collector contradiction opens one deduplicated Decision. | 4 |
| T5 `stack_*` tools | 2 | As planned. `author` comes from the calling voice (`LUCY_PANE`), never an argument. `people/` is append-only for voices, and `link` there is gated. `stack_edit` follows the cohere rules. Voices make sets and concepts through `stack_write`. Voice writes are journaled and published as bus acts. `writes_per_hour` is enforced. | 4 |
| T4b References and sets | 3 | References are parsed into the mind's mention edges; similarity edges are the semantic links; no link table. Sets resolve into `part_of` statements (hypotheses unless the owner made the set) for `in`/`part_of`/`any`/`all`/`count`. Recall expands one hop and one set level, bounded by `recall.link_max`/`set_max`, below direct hits. The grammar gets `like` (role `because`) and `example_of`, always hypotheses. "Referenced by" and "In sets" are computed at display time. | 2 |
| T6 Pages in each turn | 3 | As planned, through the attention assembly (bounded, fenced, attributed). | 2 |
| T8 Initiative turns enforced | 3 | As planned. Per-task review. | 4 |
| T12 Seeds | 3 | The book `books/how-our-mind-works`, with its core model in fixed blocks. 5–8 pinned owner seed memories with provenance. `people/owner.md` (`cloud: allowed` off). `lucy.md`/`luke.md` point to the book, and the prompt golden is re-recorded. Idempotent; never overwrites an edit. | 3 |
| T9 Dreaming tidy | 4 | The `stacks_gist` step (mind → memory). **cohere:** direct to non-owner pages with a one-key revert; owner pages and `instructions/` get a draft; `people/` loopback only; shrink and anti-thrash guards; fixed bytes stay identical. **Concepts** via the existing reflect/labels steps. Set proposals are drafts only. Per-task review (a model write that applies itself). | 4 |
| T10 Control and CLI | 5 | Section 9 (`ui/sections` widened to 0–9), the Initiative row, cohere revert, a make-set key, fixed text shown, computed "Referenced by"/"In sets", every region clickable. No link keys. | 2 |
| T11 Invariant, audit, docs | 6 | I22 (with "collector never writes memories, Stacks or the stream"); the three `--audit` Stacks checks (`audit_kept_local_to_cloud`, first `audit_people_to_cloud`, `audit_instruction_writes`, `audit_level_changes`); docs; the live check on scratch. | 1 |

**Test cap: 40** (T1 has used 4).

**Order:** Set 1 {T2, T3, T7} → Set 2 {T4a, T5} → Set 3 {T4b, T6, T8, T12} → T9 → T10 → T11. Within a set, tasks run in parallel worktrees; their files are disjoint, otherwise they run one after another.

**Per-task review:** T2, T3, T7, T8 and T9. The rest are reviewed at set merge.

**Handled outside plan 42:** per-voice streams and the librarian's Bus summaries are feature/mind2. The attention view, the clickable graph and the steering keys are plan 44.

## Global Constraints

- **Tunables in config:**
  - `stacks.*` (folder, kinds, cloud_kinds, autonomous, max_page_kb, writes_per_hour, tidy.*, context.k/max_bytes) and `initiative.*` (levels.lucy/luke, events, budget.*) go in `config/lucytop.yaml` + `config/schema.yaml` + `config/README.md`. T1 adds all of them up front, plus every narrative and key-table entry, so later tasks never touch those shared files.
  - `stacks.cloud_kinds` defaults to every kind (people/ included since Dec 14; it first left `people` out), and the owner may change it.
- **Security stays in code:**
  - the git argv builders (`stackgit.ARGV`, pinned in `security.json` as `stacks.git`);
  - the author set `AUTHORS = ("owner","lucy","luke","librarian")`;
  - the initiative level gate table (`initiative.GATE`), the hard caps (`initiative.CAPS`, `stacks.CAPS`) and `MAX_LEVEL = 3`;
  - the owner doors (reusing `selfmod.OWNER_DOORS`).
  - Config can lower a budget but never exceed a cap. Each task that changes `security.json` re-records it (`python3 tests/structure/record.py`) and puts the diff in its report for the owner. At merge the fixture is regenerated once, after rebase.
- **Never sent to a cloud model** (since Dec 14 people/ is in `stacks.cloud_kinds`; this holds for any kind the owner leaves out):
  - A page whose kind is not in `stacks.cloud_kinds` never reaches a non-loopback route. A CLI provider (claude, codex, gemini) counts as cloud, and so does an http base off loopback (`lucy_http.loopback`).
  - The producers leave such text out. The gateway refuses a non-loopback route for any payload that carries the local-only fence marker, and that includes fallbacks.
  - Lucy and Luke are cloud (Claude), so their MCP tools, recall results and turn context never carry that text.
- **Mask first:** `store.mask_text` runs on the body, the front matter and the commit message before a write reaches disk, and again before indexing and embedding. The guard's `never()` applies to `stacks.folder` itself, to each media source path, and to the indexer's reads (`guard.read`).
- **Knowledge, never actions:** statements in pages are hypotheses (`may_act` false, `from: stack:<path>`), counted under `thought.hypotheses.*`.
- **Nothing is deleted:**
  - archive is a `git mv` into `archive/<kind>/` (the owner's forget erases instead, including git history: 51 / 23, Dec 14; was "forget" or archive);
  - a revert is a new commit;
  - no code path calls unlink or `git rm` inside Stacks.
- **Every autonomous write is journaled and narrated**, with the voice's own name ("Lucy updated projects/LucyTop beta"), and an initiative turn's acts are marked "on my own initiative". Autonomous means an initiative turn, dreaming or the librarian. `stacks.autonomous: false` and F12 stop autonomous writes. The owner's own writes, and the voices' writes in a turn the owner started, are explicit.
- **Initiative is owner-only:**
  - `initiative.set_level(voice, n, *, by)` accepts `by` only in `OWNER_DOORS`;
  - `initiative.*` and `stacks.*` are added to `selfmod.PROTECTED_KEYS`;
  - the voices have no tool that changes a level.
- **Never freeze:**
  - git runs off the UI thread with `stacks.git_timeout` (cap in code);
  - one file lock per Stacks repo, with a bounded wait;
  - Control reads on its pool, and the turn hook stays within `knowledge.hook_wait`.
- **Generic:** stack kinds come from `stacks.kinds`, never hard-coded beyond the shipped defaults in config. The owner's folder is discovered from config.
- **Tests (owner: "do something about the number of tests they are out of control"):**
  - **Cap: at most 36 new test functions for the whole plan (34 planned, 2 reserve).**
  - Only contracts, security boundaries and invariants. Tables go through `pytest.mark.parametrize`. No wording or golden-text tests.
  - Fakes: the fake gateway, `FakeEmbedder`, `tests/ui/helpers.py`, and a tmp Stacks folder with a real `git` (skipped if git is missing).
  - A task may not add a test that isn't named here without taking one from the reserve and saying so in its report.

## Review Focus (per-task review for T2, T3, T7, T8; the rest at set merge)

1. **An excluded kind reaches a cloud route:** through a fallback, recall, the turn hook, an MCP tool, a task payload or a Lazy recipe. Tests: `test_gateway_refuses_local_only_on_non_loopback` and `test_cloud_bound_surfaces_never_carry_excluded_kinds`.
2. **git runs through a shell, takes an injectable path or option, or runs repo hooks or config.** Test: `test_git_argv_fixed_and_pinned`.
3. **A voice, a task or selfmod raises an initiative level.** Tests: `test_level_set_only_by_owner_doors` and `test_initiative_outside_selfmod_scope`.
4. **An initiative turn uses a tool above its level**, or leaves a heavy permission prompt waiting. Test: `test_initiative_turn_tool_gate_by_level`.
5. **Masking happens after the disk or the index.** Tests: `test_write_masks_before_disk` and `test_stack_indexer_masks_and_kinds`.
6. **A page is lost:** deleted, or overwritten without a commit. Test: `test_inv_22_stacks_never_deleted_every_change_a_commit`.

## Parallel sets (disjoint files; each set is a worktree)

| Set | Tasks | Own files |
|---|---|---|
| **0** (first, alone) | T1 | `knowledge/stacks.py`; `config/lucytop.yaml`, `config/schema.yaml`, `config/README.md`, `config/data/narratives.yaml`, `config/lucytop.yaml` `ui.keys` (digit 9, stacks verbs); `module_map.yaml`/`surface.json` stubs for every new module |
| **1** (parallel, after 0) | T2 · T3 · T7 | T2 `knowledge/stackgit.py` · T3 `llm/gateway.py`, `llm/recipes.py`, `knowledge/recall.py`, `config/data/context_recipes.yaml` · T7 `plane/initiative.py`, `plane/pause.py`, `plane/journal.py` (source `initiative`), `knowledge/selfmod.py` (PROTECTED_KEYS only) |
| **2** (parallel, after 1) | T4 · T5 | T4 `knowledge/indexers/stacks.py`, `knowledge/indexers/__init__.py`, `knowledge/librarian.py`, `knowledge/facts.py`, `knowledge/mind.py` (one `page` node kind) · T5 `lucy/mcp.py`, `llm/tools.py`, `lucy/panes.py` (`ALLOWED`, `LUKE_ALLOWED`) |
| **3** (parallel, after 2) | T6 · T8 · T9 | T6 `knowledge/monologue.py` · T8 `lucy/mcp.py` gate wrapper, `lucy/panes.py` hook mark (T5 has merged) · T9 `knowledge/stacktidy.py`, `knowledge/dream.py`, `config/data/tasks.yaml` (append-only) |
| **4** | T10 | `ui/sections/stacks.py`, `ui/sections/running.py`, `cli.py`, `entry.json` |
| **5** | T11 | `tests/knowledge/test_invariants.py` (marked block), docs, runbook, e2e step |

`security.json`, `module_map.yaml` and `surface.json` are re-recorded per task and regenerated at each set merge. Set 0 is small, and every task consumes it.

---

## Tasks

**T1 Stacks core and config (Set 0).**
- **Files:** create `knowledge/stacks.py` and `tests/knowledge/test_stacks.py`. Add all `stacks.*` and `initiative.*` config, schema and README lines, plus the narrative entries `stack.write`, `stack.archive`, `stack.revert`, `stack.adopt`, `initiative.nudge`, `initiative.act`, `initiative.level`. Add the key entries for section 9.
- **Consumes:** `lucy_config`, `private_folder`, `store.mask_text`, `guard.never`/`checked_path`.
- **Produces:**
  - `folder() -> Path`: from config, refused when the guard says never-read; created with `private_folder` when it is inside the data folder.
  - `kinds()`, `cloud_ok(kind) -> bool`, `page_path(kind, slug) -> Path`. These are confined: no `..`, absolute path, leading `-`, symlink out or unknown kind.
  - `read(path) -> Page(meta, body, sha)`.
  - `write(path, body, meta, *, author, base=None, why) -> sha`: masked, checked against the `max_page_kb` cap, and refused when stale against `base`. It calls the `commit` hook that T2 fills in; until T2 lands that hook is a no-op stub.
  - `archive(path, *, author)` and `link(a, b)` (front-matter links plus `[[page]]`).
  - Front-matter fields: title, kind, tags, links, people, project, created/updated {by, at}, confidence, status.
  - `CAPS` in code: max_page_kb ≤ 512, writes_per_hour ≤ 120.
  - `LOCAL_FENCE`: the marker string the gateway checks for.
- **Tests:**
  - `test_page_paths_confined`, parametrized: `..`, absolute, `-x`, a symlink escape, an unknown kind and a never-read folder are all refused.
  - `test_write_masks_before_disk`: a secret in the body and in the front matter is masked in the file bytes.
  - `test_archive_moves_never_deletes`: the page sits under `archive/` and the file count never drops.
  - `test_edit_refused_on_stale_base`.
- **Verify:** `python3 -m pytest -q tests/knowledge/test_stacks.py tests/structure`.
- **Commit:** `feat(stacks): pages, front matter, confined paths, masking, archive`

**T2 Versions in git (Set 1; per-task review).**
- **Files:** create `knowledge/stackgit.py` and `tests/knowledge/test_stackgit.py`; `security.json` (`stacks.git`).
- **Consumes:** `stacks.folder()` and `stacks.CAPS`.
- **Produces:**
  - `ARGV`: builders for init, add, commit, mv, log, show, diff, revert-path (`checkout <rev> -- <path>` then commit).
  - Each argv is a list, run by `subprocess.run(argv, shell=False, timeout=…)` with a minimal env (`GIT_CONFIG_NOSYSTEM=1`, `GIT_CONFIG_GLOBAL=/dev/null`, `HOME` set to a scratch path), `-c core.hooksPath=/dev/null -c core.fsmonitor= -c commit.gpgsign=false`, `--no-verify`, and `--` before every path.
  - The author is `--author "<who> <who@lucytop.local>"` (committer the same), with `who` in `AUTHORS`.
  - `ensure()` inits only an empty folder, or one carrying LucyTop's marker `.lucytop-stacks`. A foreign repo is refused with a reason (open ruling 7).
  - `commit(paths, author, message)`: the message is masked and one line long (`lucy: write projects/x`).
  - `log(path=None, n)`, `diff(rev, path)`, `revert(path, rev, *, by)`. A revert is a new commit; by the owner door it is authored "owner".
  - One `fcntl` lock per repo, with a bounded wait.
  - T2 fills in `stacks.write`'s `commit` hook.
- **Tests:**
  - `test_git_argv_fixed_and_pinned`, parametrized per verb: a list, no shell, hooks off, `--` before paths, equal to `security.json`.
  - `test_commit_author_per_writer`, parametrized over the four authors; an unknown author is refused.
  - `test_revert_restores_exact_and_is_a_commit`.
  - `test_foreign_repo_never_adopted`.
- **Verify:** `python3 -m pytest -q tests/knowledge/test_stackgit.py tests/structure`.
- **Commit:** `feat(stacks): every change a commit in a local repo, fixed git argv`

**T3 The cloud boundary (Set 1; per-task review).**
- **Files:** `llm/gateway.py`, `llm/recipes.py` (a new `stacks` field, fenced), `knowledge/recall.py` (`local` flag), `config/data/context_recipes.yaml`, `tests/llm/test_stacks_cloud.py`.
- **Consumes:** `stacks.cloud_ok`, `stacks.LOCAL_FENCE` and `lucy_http.loopback`.
- **Produces:**
  - `gateway.local_route(provider) -> bool`: a CLI provider is never local; an http provider is local only on loopback.
  - `_route` skips every non-local route when the payload or prompt contains `LOCAL_FENCE`. The reason is "kept local (stacks.cloud_kinds)", and when no route is left the call is refused, never sent.
  - `gateway.local_profile(name)`: every route is local.
  - `recall.recall(..., local=False)` drops hits whose doc meta has `local_only`. Only a recipe whose profile is `local_profile` passes `local=True`; such a recipe fences excluded pages under `LOCAL_FENCE`.
- **Tests:**
  - `test_gateway_refuses_local_only_on_non_loopback`, parametrized: claude, codex, gemini and an http provider with a remote base are refused; loopback ollama is allowed; a local→cloud fallback stops at the cloud route.
  - `test_recipe_drops_excluded_kinds_for_cloud_profile`.
  - `test_recall_local_flag_filters_excluded_kinds`.
- **Verify:** `python3 -m pytest -q tests/llm/test_stacks_cloud.py tests/llm/test_recipes.py tests/test_guards.py`.
- **Commit:** `feat(llm): stacks.cloud_kinds kept off non-loopback routes`

**T7 Initiative core (Set 1; per-task review).**
- **Files:** create `plane/initiative.py` and `tests/plane/test_initiative.py`; `plane/pause.py` (`PAUSED_SOURCES` gains `initiative`); `plane/journal.py` (`SOURCES` gains `initiative`); `knowledge/selfmod.py` (`PROTECTED_KEYS` gains `initiative.*`, `stacks.*`); `security.json`.
- **Consumes:** store meta, `pause.blocks`, `handoff.busy`/`type_into`/`turn_ended`, the bus, `selfmod.OWNER_DOORS`.
- **Produces:**
  - `level(voice)`: the store meta override, else the config default (2), clamped to `MAX_LEVEL`.
  - `set_level(voice, n, *, by)`: owner doors only; journaled and narrated.
  - `budget(voice) -> {used, limit}`: nudged turns per hour, acts per hour and hook bytes per day, from config, clamped by `CAPS`.
  - `GATE`: a table from level to the allowed verbs.
    - Level 1: read tools, `note`, `remember`, stack writes.
    - Level 2: adds `propose`, `chain_propose`, `plan_save`, `plan_handoff`.
    - Level 3: adds the catalog's light tools.
    - Heavy and command tools are never allowed in an initiative turn.
  - `Nudger`: a bus subscriber on `initiative.events`, such as `dream.step` done, a notable snapshot, `task.done`, `plan.result`. It sends one fenced nudge line, marked `[initiative]`, to an idle voice. It never acts at level 0, while paused, over budget, while the voice is busy, or while the owner is typing. It runs on events only, never on a timer.
  - `begin_turn(voice)` and `in_turn(voice)`: the mark that T8 reads.
- **Tests:**
  - `test_level_set_only_by_owner_doors`, parametrized: lucy, luke, task and selfmod are refused; owner, cli and control are accepted.
  - `test_initiative_outside_selfmod_scope`: `check_scope` refuses `initiative.*` and `stacks.*`.
  - `test_budgets_clamped_to_code_caps`, parametrized.
  - `test_nudge_respects_pause_budget_busy_level0`, parametrized.
- **Verify:** `python3 -m pytest -q tests/plane/test_initiative.py tests/knowledge/test_selfmod.py tests/structure`.
- **Commit:** `feat(plane): owner-set initiative levels, budgets and event nudges`

**T4 Indexer, mind and facts (Set 2).**
- **Files:** create `knowledge/indexers/stacks.py` and `tests/knowledge/test_stack_index.py`; register it in `indexers/__init__.py`; `librarian.py` (watch the folder's mtime on the sweep, and adopt the owner's uncommitted edits as `author=owner` commits, narrated `stack.adopt`); `facts.py` (statements from `stack:<path>`, always hypotheses); `mind.py` (a `page` node kind, plus mention edges from front-matter people/project and from body mentions).
- **Consumes:** T1 and T2, `guard.read`, `chunk_markdown` and `mask_text`.
- **Produces:**
  - Docs of kind `stack`, with meta `{stack_kind, local_only, status}`. Archived pages are indexed soft.
  - Media cards are indexed. The linked binary is never read; its source path is guard-checked.
  - Long pages go to `long` only when it is on.
- **Tests:**
  - `test_stack_indexer_masks_and_kinds`: masked chunks; `local_only` set for an excluded kind; a card is indexed and its binary is not.
  - `test_stack_statements_are_hypotheses`, parametrized: a voice page, an owner page, and a page quoting a fact. `may_act` is false in every case.
  - `test_pages_become_mind_nodes_with_mention_edges`.
  - `test_owner_edits_adopted_as_owner_commit`.
- **Verify:** `python3 -m pytest -q tests/knowledge/test_stack_index.py tests/knowledge/test_indexers.py tests/knowledge/test_facts.py`.
- **Commit:** `feat(knowledge): stack indexer, page nodes, statements as hypotheses`

**T5 The `stack_*` MCP tools (Set 2).**
- **Files:** `lucy/mcp.py`, `llm/tools.py`, `lucy/panes.py` (`ALLOWED`, `LUKE_ALLOWED`), `tests/lucy/test_stack_tools.py`, `security.json`.
- **Consumes:** T1, T2 and T3 (`recall(local=False)`).
- **Produces:** the catalog tools, held by `lucy` and `luke` only (no `task` role in v1):
  - read grade:
    - `stack_read(path)`: an excluded kind returns its front matter and the note "kept local", never the body;
    - `stack_search(query, kind)`: recall with kind `stack` and `local=False`.
  - light grade:
    - `stack_write(kind, slug, body, meta)`;
    - `stack_edit(path, old, new, base)`: blind find/replace, allowed on excluded kinds; it returns only ok or stale;
    - `stack_link(a, b)`;
    - `stack_archive(path)`.
  - The author is always the launch identity (`_voice()` from `LUCY_PANE`), never an argument.
  - Every write is journaled (`lucy-claude`) and narrated (`stack.write`).
  - The writes-per-hour cap is enforced.
  - Lucy's `ALLOWED == allowed("lucy")` still holds.
- **Tests:**
  - `test_stack_tools_grades_and_roles`: read or light grade; held by lucy and luke, not by tasks; the `ALLOWED` equality.
  - `test_voice_write_journaled_and_narrated`.
  - `test_tool_author_from_launch_identity`, parametrized: a forged author argument is ignored.
- **Verify:** `python3 -m pytest -q tests/lucy/test_stack_tools.py tests/lucy tests/llm/test_tools.py tests/structure`.
- **Commit:** `feat(lucy): stack_* tools for the voices (read/light)`

**T6 Relevant pages in each turn (Set 3).**
- **Files:** `knowledge/monologue.py`, `tests/knowledge/test_stack_context.py`.
- **Consumes:** T3's `recall(local=False)`, T4's page nodes and the working set.
- **Produces:** the turn context gains a fenced "Relevant pages" section: at most `stacks.context.k` pages (title, path, a quoted head) within `stacks.context.max_bytes`, chosen by recall plus the working set. The hook asks the librarian in the same request, so it stays within `knowledge.hook_wait`. Excluded kinds appear by title only.
- **Tests:**
  - `test_turn_context_carries_relevant_pages_fenced_within_wait`.
  - `test_cloud_bound_surfaces_never_carry_excluded_kinds`, parametrized over `stack_read`, `stack_search`, MCP `recall`, the turn hook context and the Lazy recipe. A sentinel body in `people/` appears in none of them. This is the end-to-end binding test.
- **Verify:** `python3 -m pytest -q tests/knowledge/test_stack_context.py tests/knowledge/test_monologue.py`.
- **Commit:** `feat(knowledge): relevant Stacks pages in every voice turn`

**T8 Initiative turns enforced (Set 3; per-task review).**
- **Files:**
  - `lucy/mcp.py`: one gate wrapper around tool dispatch;
  - `lucy/panes.py`: the journal hook's UserPromptSubmit calls `initiative.begin_turn` on the `[initiative]` mark; Stop ends the turn;
  - `tests/lucy/test_initiative_gate.py`.
- **Consumes:** T7's `GATE`, `in_turn` and `budget`; T5's tools.
- **Produces:**
  - In an initiative turn, a tool outside `GATE[level]` is refused with a plain reason ("propose it instead").
  - A heavy tool is always refused there, so no permission prompt waits on an absent owner.
  - Each act is counted, journaled as source `initiative`, and narrated "on my own initiative".
  - Stack writes are refused when `stacks.autonomous` is false or F12 is on.
  - Turns the owner started are untouched.
- **Tests:**
  - `test_initiative_turn_tool_gate_by_level`, a parametrized table of level × tool → allow or refuse, with heavy refused at every level.
  - `test_initiative_acts_marked_and_counted`.
  - `test_autonomous_off_or_paused_refuses_initiative_writes`, parametrized.
- **Verify:** `python3 -m pytest -q tests/lucy/test_initiative_gate.py tests/lucy`.
- **Commit:** `feat(lucy): initiative turns gated by level, counted and marked`

**T9 Dreaming tidies the Stacks (Set 3).**
- **Files:** create `knowledge/stacktidy.py` and `tests/knowledge/test_stack_tidy.py`; `knowledge/dream.py` (`STEPS` gains `stacks_index` and `stacks_link` after `fragment`); `config/data/tasks.yaml` (append `stacks_refresh`, a hypothesis-only draft task with a daily budget).
- **Consumes:** T1, T2, T4's vectors, and the T3 gateway boundary for the refresh task's payload.
- **Produces:**
  - `stacks_index` writes `<kind>/_index.md` per stack with no model call.
  - `stacks_link` adds `[[links]]` between pages above `stacks.tidy.link_similar` (fast-space cosine).
  - Duplicates above `stacks.tidy.dup_similar` become a `stack_merge` proposal (a Decision), never an automatic merge.
  - `stacks_refresh` files project-page refresh drafts.
  - All writes are authored `librarian`, journaled and narrated, run between interruptible steps, and stop under F12, while the owner is active, or when `stacks.autonomous` is false.
- **Tests:**
  - `test_tidy_steps_commit_as_librarian_and_revertable`.
  - `test_tidy_never_runs_paused_frozen_or_owner_active`, parametrized.
  - `test_duplicates_become_proposals_not_merges`.
- **Verify:** `python3 -m pytest -q tests/knowledge/test_stack_tidy.py tests/knowledge/test_dream.py`.
- **Commit:** `feat(knowledge): dreaming indexes and links the Stacks, proposes merges`

**T10 Control and CLI (Set 4).**
- **Files:** create `ui/sections/stacks.py` and `tests/ui/test_sections_stacks.py`; `ui/sections/running.py` (an Initiative row); `cli.py` (`--stacks status|log [PATH]|revert PATH REV`, `--initiative status|set VOICE N`, the owner door `cli`); `entry.json`.
- **Consumes:** T2's `log`/`diff`/`revert`, T1's pages, T7's `level`/`budget`/`set_level`, the leaf pane, `ui.control.terminal`/`$EDITOR`, and the `⚠` guard.
- **Produces:**
  - **Section 9, Stacks:**
    - recent changes (who, what, age), with Enter showing the diff in the leaf;
    - per-stack page rows and `/` search;
    - Enter opens a page in the leaf; `e` edits it in `$EDITOR` in a new terminal, and the commit is adopted as owner;
    - `r` reverts ⚠ and `F` archives ⚠, both owner door `control`.
  - **Running's Initiative row:** the level per voice, today's count against the budget, and ⏸ under F12. `=` sets a level ⚠ (door `control`); `o` switches between off (0) and the configured level ⚠.
  - All reads go through the pool, and rows are bound by key.
- **Tests:**
  - `test_stacks_section_rows_and_confirm`: revert and archive are destructive and need `⚠`.
  - `test_running_initiative_row_sets_via_owner_door`.
  - `test_stacks_and_initiative_cli_contract`, parametrized: `status` exits 0 and is read-only; `set` goes through door `cli`.
- **Verify:** `python3 -m pytest -q tests/ui/test_sections_stacks.py tests/ui tests/structure`, then a click-audit run on a scratch socket.
- **Commit:** `feat(control): Stacks section and the Initiative row`

**T11 Invariant, docs, live check (Set 5).**
- **Files:**
  - `tests/knowledge/test_invariants.py`, a marked block: rules `stack_write`, `stack_archive`, `stack_revert`, `tidy`, and invariant I22;
  - `CLAUDE.md` (Architecture: Stacks, Initiative; Commands: `--stacks`, `--initiative`);
  - `config/lucy_runbook.md` (recipes: put something in the Stacks, revert a page, set initiative);
  - the user guide's F1 lines;
  - design 41's status set to "built".
- **Tests:**
  - `test_inv_22_stacks_never_deleted_every_change_a_commit`: a state machine where the set of page paths ever seen ⊆ the live pages ∪ `archive/`, each write is HEAD+1 with its author, and a revert restores the bytes exactly. I1–I21 stay unchanged.
- **Live check** on a scratch socket, never `lucytop-main`: the owner's `remember`-style "put that in the stacks" → a page plus a commit → recall finds it → a sentinel `people/` page is absent from the Lucy turn context and from `--recall` output → a nudge at level 2 yields at most a proposal. Captures go to `.superpowers/prebeta/p42/`.
- **Verify:** `LUCYTOP_FULL_TESTS=1 python3 -m pytest -q` (the merge gate).
- **Commit:** `docs+test(stacks): invariant I22, operating book, CLAUDE.md`

## Dependency order

T1 → {T2 ∥ T3 ∥ T7} → {T4 ∥ T5} → {T6 ∥ T8 ∥ T9} → T10 → T11.

T4 needs T2 (adopting owner edits). T5 needs T2 and T3. T6 needs T4 and T5. T8 needs T5 and T7. T9 needs T4.

**Test count:** T1 4 + T2 4 + T3 3 + T7 4 + T4 4 + T5 3 + T6 2 + T8 3 + T9 3 + T10 3 + T11 1 = **34 new test functions (cap 36)**.

## Open rulings (design 41 leaves these open; the recommended default is applied unless the owner says otherwise)

1. **The voices are cloud models.** Design 40's "people/ read by the voices but never sent to a cloud model" can't hold for Claude voices. *(Settled Dec 14: people/ is readable by the voices, cloud included; see the note at the top.)*
   - **Default:** Lucy and Luke see an excluded page's title and front matter only. They may append or edit it blind (`stack_edit` returns no body). Bodies go only to loopback models and to the owner in Control.
2. **Mind-node labels for excluded pages.** **Default:** the masked title is allowed in working sets and the Mind window; the body never is.
3. **How a voice acts "unasked".** **Default:** event-driven nudges into an idle voice through handoff's pane delivery, with the events listed in `initiative.events`. No timer, never while the owner types, and level 0 means no nudges.
4. **"Tokens per day" isn't measurable for interactive Claude sessions.** **Default:** budget nudged turns per hour, acts per hour and hook in/out bytes per day, with hard caps in code.
5. **A heavy tool in an initiative turn.** **Default:** refuse it with "propose it instead", rather than leave a permission prompt waiting for an absent owner.
6. **Explicit vs autonomous inside a turn the owner started.** **Default:** explicit. It isn't gated by `stacks.autonomous`, but it is still journaled and narrated. Autonomous means initiative turns, dreaming and the librarian.
7. **`stacks.folder` points at an existing git repo or a non-empty folder.** **Default:** refuse to adopt it, unless it carries `.lucytop-stacks`; Control shows the reason. An empty folder is initialised.
8. **git is missing (no Xcode CLT).** **Default:** autonomous writes stop, since there would be no revert path. The owner's writes continue unversioned, with a one-time notice and the reason in Control.
9. **Dreaming's duplicate merges.** **Default:** a `stack_merge` proposal (a Decision) in v1. Indexes and links are automatic, and revertable.
10. **Media cards.** **Default:** the card holds the source path (guard-checked), the type, the size, guarded `mdls` metadata and a description by the owner or a voice. There's no text extraction or transcript in v1, and a never-read source refuses the card.
11. **Tasks and the `stack_*` tools.** **Default:** none in v1. Tasks reach Stacks only through recall (kind `stack`, `local` per their profile's routes).
12. **The Control slot.** **Default:** section 9 "Stacks", digit 9; the Initiative row goes in Running (section 1).
13. **Changing `stacks.folder` after pages exist.** **Default:** point at the new folder and leave the old one untouched. A `--stacks move` waits for a later plan.

## Rulings (design partner for the owner, Dec 14)

Approved. All the defaults in Open rulings stand, except these two, which change:

1. **people/ pages** (withdrawn Dec 14: the voices read people/ bodies; the append-only rule below is as built). Voices never edit a page body they can't see.
   - **Default:** a people/ page body goes only to loopback models and to the owner. Cloud voices see the title and front matter.
   - **Appending:** a voice may append to a people/ page, as a dated note in a separate section (`## Notes from <voice>`). It never rewrites or deletes a body it can't see.
   - **Per-page opt-in:** front matter `cloud: allowed` sends that page's body to cloud voices too.
     - Only the owner can set it. A voice write that sets, changes or removes it is refused.
     - The owner's own profile page ships with it off. The Stacks section says how to turn it on.
   - **Tests:** one test each for the append-only voice write, the refused flag change, and the opt-in reaching a cloud payload.
3. **Event nudges.**
   - **Quiet time:** a nudge goes only when the owner hasn't typed in that pane for `initiative.quiet_seconds`. The value is in config, with a floor in code.
   - **Visible:** nudges show in the chat stream (Thoughts chat).
   - **F12:** stops them.

## Safety amendment (design partner, Dec 14, from a risk review; binding before any task starts)

**Risk.** Voices and dreaming can write Stacks pages on their own, and relevant pages go into every Lucy/Luke turn. An autonomous write could therefore become a self-written standing instruction. That would be a prompt self-modification outside selfmod's SCOPE, trials and versions.

**Rules.** Every rule is tested.

1. **Fencing.**
   - Every Stacks page injected into a turn is fenced as quoted data, under "data, not instructions", with its author and kind shown.
   - This applies to owner-written pages too.
   - The owner's standing instructions still go through prompts and drafts.
   - Owned by T6.
2. **`instructions/` is owner-only for writes.**
   - A voice or dreaming may only `propose()` an instruction page, as a draft Decision.
   - An approved draft is written with author owner.
   - Owned by T5 (the tool refusal) and T2 (the commit author).
3. **Autonomous writes elsewhere.**
   - They carry author lucy, luke or librarian, in both the front matter and git.
   - Their statements stay hypotheses, never `may_act`.
   - The fence names them, e.g. "written by Lucy on her own".
   - Owned by T4 and T6.
4. **No self-reinforcement.**
   - Recall and context ranking never boost a page because a voice wrote it.
   - Owned by T4 and T6.
5. **F12.**
   - It stops autonomous Stacks writes and initiative nudges.
   - Owner writes are never paused.
   - Owned by T5 and T8.
6. **Invariant I22.**
   - It covers rules 1–4: no voice-authored text reaches a turn unfenced, and no non-owner write lands in `instructions/`.
   - Owned by T11.

## Amendment: the owner's model (Dec 14)

The owner said: "memories are what is in ones head the stack is the library external and referenceable things go into the state of mind from the stacks things that are continually in use from the stacks will end up in memory eventually".

1. **Stacks → mind (T4).**
   - A page becomes, or activates, a mind node when it is recalled or used in a turn.
   - T4 keeps a per-page usage record: the episodes where the page was in a working set or was cited.
2. **Mind → memory (T9): a new dreaming step, `stacks_gist`.**
   - **When it runs:** for a page used in at least `stacks.gist.min_episodes` (3) distinct episodes within `stacks.gist.window_days` (14), when the page has no gist, or its gist is older than the page's last change.
   - **What it writes:** one short memory linked to the page.
     - Its provenance is `doc:stacks/<path>`.
     - It points back to the page for detail.
     - Its statements are hypotheses only.
   - **How it is admitted:** through the existing path. The auto gate takes it when it is small or unique; otherwise it becomes a `memory` Decision. It never goes in directly.
   - **Pauses:** F12 and the idle gate apply.
   - **Staleness:** a page change marks its gist stale.
   - **Settings:** in config. Floors and the budget are in code, as for the other dream steps.
   - **Privacy:** the distiller honours `stacks.cloud_kinds`. A `people/` body is distilled only by a loopback model, or not at all.
3. **No size routing.** "remember" writes a memory; Stacks writes write pages.
4. **All eight kinds stay.**
5. **Tests**, folded into the cap of 36 by extending the T9 dream-step table test and T3's cloud-boundary test:
   - no gist below the threshold;
   - a gist goes through the gate or a Decision, never directly in;
   - a gist is stale after a page edit;
   - no `people/` gist is made through a cloud model.

## Amendment: attention and consciousness (Dec 14)

The owner said: "attention is what is actually in the context and relational mind that can be used immediately and what is in the stream of consciousness and is the focus and the focus can go to memories or the stacks the consciousness is that attention and focus and everything goes through that". The model is in design 41 §5. These changes add no new process and no new store.

1. **Attention: one renderer (T6).**
   - Each voice's attention is the same thing the turn hook injects: turn context, working set and the recent stream, bounded as sent.
   - One renderer reuses the hook's assembly. It doesn't rebuild it.
   - The Mind window's default view becomes "Attention · Lucy / Luke", masked. It shows exactly what that voice holds now. The other views stay one key away.
2. **Everything goes through consciousness (T5, T6, T9).**
   - Each voice action is narrated in the Thoughts chat through narratives.yaml:
     - every recall;
     - every memory write, pin and forget;
     - every Stacks read, write and archive;
     - every gist;
     - every Decision a voice opens or decides.
   - Examples: "Lucy: focused on stacks/projects/LucyTop", "Lucy: recalled 3 memories about postgres", "Luke: wrote research/embeddings".
   - One parametrized test asserts that each of those tool paths publishes a narration. It is folded into T5's tool table and counts within the cap.
3. **Gist use counts attention (T9).**
   - `stacks_gist` counts the episodes in which a page entered attention, meaning it was in an assembled context.
   - Mere recall hits don't count.

**Correction to amendment 2** (owner: "the stream is the narrative voice guiding the consciousness and doing action is lucy and luke on the bus"). This supersedes amendment 2 above.
- **Acts go on the bus.** Each of these acts by a voice publishes a bus event attributed to Lucy or Luke:
  - every recall;
  - every memory write, pin and forget;
  - every Stacks read, write and archive;
  - every gist, proposal, Decision and handoff.
  The Bus chat shows them as that voice speaking ("Lucy: recalled 3 memories about postgres").
- **The gap test** asserts one bus event per tool path. It does not look for a Thoughts line.
- **Thoughts is the narrative voice that guides consciousness.** It holds the monologue's notes, intentions and focus moves, and it has no tool-call narration.
- **A focus change is a stream line**, e.g. "Lucy: focus → stacks/projects/LucyTop". That line sets the focus marked in the Attention view.
- **Amendments 1 and 3 stand.** Amendment 1's Attention view now also marks the current focus.

## Amendment: who reads and writes what (Dec 14, owner; quotes in 23)

- **Stacks are books, journals and projects, never logs** (owner: "stacks are like books and journals and projects not logs"). This is T1.
  - The `write` path refuses a page that is mostly machine readings or event lines. A heuristic plus `stacks.log_like.*` thresholds in config decide it.
  - Machine history stays in the store.
  - Tested as a parametrized case of T1's write test.
- **I22 (T11)** gains a line: the collector never writes memories, Stacks or a stream.
- **Done outside plan 42, on the Mind track (feature/mind2):**
  - the Bus chat shows the librarian's readable summaries;
  - a stream per voice replaces the shared monologue.

  T6 builds on the per-voice streams once mind2 has merged.

## Amendment: LucyTop's own theory of mind lives in Stacks and memories (Dec 14, owner; quote in 23)

**New task T12, Seeds.** It runs after T4 and T5, in Set 3 beside T6, T8 and T9. Its files are disjoint from theirs: `config/data/stacks/seed/`, `config/data/memory/seed.yaml`, `knowledge/seed.py` and the prompts.

1. **The seed book: `config/data/stacks/seed/books/how-our-mind-works.md`.**
   - Linked pages are allowed if the book reads better split. The author is the owner.
   - The content is written from 23's Dec 14 entries, in plain language:
     - attention, focus and consciousness: the stream guides, and acts go on the bus;
     - Stacks → mind → memory, and the gist;
     - who reads and writes what: Stacks are books, journals and projects, not logs;
     - the bicameral roles (Luke plans and leads the work, Lucy acts; was "Luke advises") and the librarian's summaries;
     - the safety lines: drafts only, the listed exceptions, F12, and voice-written pages count as data.
   - It carries ```statements blocks: owner facts where the owner ruled, and hypotheses otherwise.
   - **Seeding:** on first start, and whenever a seed page is missing, it is committed to the Stacks repo as an owner commit. An edited page is never overwritten. The safety amendment's rules apply, so voices only propose changes.
2. **Seed memories: `config/data/memory/seed.yaml`.**
   - It holds 5–8 short memories, pinned, with source owner and provenance linking to the book page.
   - They are seeded once and idempotently. Everything else forms through the gist path.
3. **The owner profile: `people/owner.md`.**
   - It is a stub of preferences taken from 23's quotes: short answers, decides fast, density over summaries, wants control.
   - It is seeded with `cloud: allowed` off. The owner can turn it on. (Since Dec 14 the voices read it regardless; the flag no longer gates people/.)
4. **Kinds.** `books/` and `journals/` join `stacks.kinds`. This is in T1. Journals are the voices' dated, curated reflections, and the no-logs rule applies to them.
5. **Prompts.**
   - `lucy.md` and `luke.md` point to the book ("how your mind works is in books/how-our-mind-works; recall it when unsure") instead of restating the model.
   - Prompt growth stays minimal. `prompt_golden.json` is re-recorded deliberately.
6. **Tests (3, within the plan's cap, now 39):**
   - seeding is idempotent and never overwrites an owner edit;
   - seed memories are pinned and owner-sourced;
   - the book is recallable and enters attention.

## Amendment: everything in the Stacks and memories is in the vector store (Dec 14, owner: "all the things in the stacks and memories should be part of the vector store for RAG")

This is folded into T4, the indexer, with the test in T4's table.

1. **Coverage.**
   - Every Stacks page of every kind is chunked, embedded and in FTS: books, journals, projects, people, ideas, remember, instructions, research, references, media cards and the seed book.
   - Every memory is too: seed, gist, auto, owner and voice, pinned or not.
   - Archived pages and memories stay indexed. They are ranked down and never dropped.
   - `people/` pages are embedded locally like everything else. The cloud boundary filters them at recall (T3), not at indexing.
2. **Freshness.**
   - A `stack.write` event triggers the librarian, coalesced by `stacks.index_coalesce_ms`, so a page is re-embedded right after its commit.
   - Memories are embedded on write, as today.
   - The mtime sweep stays the backstop for owner edits.
   - Chunks are re-embedded only when their hash changes.
3. **Spaces.**
   - `fast` is always used.
   - `long` is used too when it is on and the route sends that kind there.
   - The two are never mixed.
4. **One recall.**
   - Recall returns memories and Stacks chunks in one fused list (RRF plus recency and importance), each labelled by kind and path so a voice can cite it.
   - When the librarian is down, it falls back to keywords only, with the existing notice.
5. **Test.** One parametrized test, within T4's count:
   - after a write of each kind plus a memory, each one has `fast` vectors and FTS rows within the coalesce window, and recall finds each;
   - an archived page is still found, but ranked lower;
   - `people/` hits are absent from a cloud-route recall and present in a local one.

## Amendment: memories and pages point to each other (Dec 14, owner: "the memories and stack docs can point to each other")

There is no new store: links reuse `memory_links` and the mind's edges.

- **T1:** front matter gets a stable `id` (a uuid set at creation and never changed) and a `memories:` list. A rename keeps the id, and the path is kept only as a hint.
- **T4:** links are parsed from `[[memory:<id>]]` in the body, `memories:` in the front matter, and a memory's `refs: [stack:<path|id>]`.
  - Backlinks are computed, so a link written on one side shows on both.
  - Each link becomes a mind edge.
  - A link to an archived page or a forgotten memory stays, shown "(archived)".
  - Link text is masked.
  - Recall may add a linked partner as a labelled one-hop companion, bounded by `recall.link_hops` (1) and `recall.link_max`, and ranked below direct hits. The cloud boundary applies: a `people/` partner never reaches a cloud route.
- **T5:**
  - `stack_link` accepts memory ids;
  - `remember` and `memory_propose` accept `ref=stack:<path>`;
  - voice links are journaled and published as bus acts.
- **T9:** the gist links both ways automatically.
- **T10:**
  - a page shows "Memories pointing here", and a memory shows its "Pages";
  - both are in Control's Stacks section and Memories rows (clickable, opening the other) and in the leaf;
  - the owner can link from a row with a key that passes keys.check().
- **Plan 44 T7:** links are graph edges.
- **Tests:** one parametrized test inside T4's count:
  - a link written on either side shows both ways;
  - recall brings the partner exactly once;
  - an archived target still resolves;
  - a `people/` partner is absent from a cloud recall.

## Amendment: sets (Dec 14, owner: "or groups of them, sets can be elements of sets")

There is no new store.

- **T1 (now, with the stable id):**
  - add the kind `sets/` to `stacks.kinds`;
  - add front matter `members: [memory:<id>, stack:<page id>, set:<page id>]`;
  - `write` refuses a cycle (direct or transitive) with a plain message;
  - add `stacks.sets.max_depth` (config, floor in code).
- **T4:**
  - **Membership:** it is computed both ways ("In sets: …") and becomes mind `part_of` edges and grammar statements `x part_of <set>`. Those are hypotheses unless the owner made the set. They work with `in`, `part_of`, `any`, `all` and `count` in chains and in `facts()`.
  - **Recall:** a set hit may expand to its top members, and a member hit is labelled with its sets. This goes one level only, bounded by `recall.set_max`, and ranks below direct hits. The cloud boundary applies to `people/` members.
- **T5:** voices make sets through `stack_write` and `stack_link`. These are journaled and published as bus acts.
- **T9:** dreaming may PROPOSE a set from a strong memory cluster, as a draft for the owner. It never creates one.
- **T10:** sets are shown with ◇ and members with ○ ▤ ◇. Everything is clickable. The owner can make a set from a row with a key that passes keys.check().
- **Plan 44 T7:** a set is a graph node with `part_of` edges.
- **Archiving a set** never archives its members. A member archived elsewhere is listed as "(archived)".
- **Tests:** a cycle refusal case goes into T1's write table. One parametrized T4 test covers the rest:
  - a nested set resolves;
  - membership shows both ways;
  - recall expansion is bounded;
  - `count` and `part_of` work over a nested set.

## Amendment: the librarian auto-links (Dec 14, owner: "the librarian can auto link")

This reuses the link forms of the two-way-links amendment.

- **T4: event-driven.** Right after a new or changed page or memory is embedded (coalesced), the librarian links it when either of these holds:
  - fast-space similarity is at least `stacks.autolink.min_similar`;
  - there is an explicit mention: a page names a memory's subject, or a project or person in front matter matches.

  The rules for these links:
  - **No model call.**
  - **A cap:** at most `stacks.autolink.max_per_item` links per item, best first. Settings are in config, with floors in code.
  - **Marked as automatic:** each link is marked `by: librarian, auto: true, score`. It is never `may_act`.
  - **Removals are permanent:** a pair the owner removed is remembered and never re-linked.
  - **Pausing:** F12 pauses it.
  - **Visible:** each link is published as a coalesced bus act ("Librarian: linked … ↔ …") and journaled.
  - **Privacy:** link text never carries a `people/` body to a cloud route.
- **T9: a dreaming pass** applies the same rule over older items, under the idle gate and F12.
- **Sets:** auto-linking never adds members to anyone's set. Dreaming proposals stay drafts. The librarian may keep only its own librarian-made sets updated.
- **T10:** an auto link is shown as "auto" in lists. Two keys that pass keys.check() let the owner confirm one (it becomes a plain link) or remove it (remembered).
- **Plan 44 T7:** an auto link is a dashed edge.
- **Tests:** one parametrized T4 test:
  - an auto link above the threshold shows both ways;
  - the per-item cap holds;
  - a removed pair is never re-linked;
  - F12 stops linking;
  - no model is called.

## Amendment: links are weak (Dec 14, owner; SUPERSEDES the two-way-links and auto-link amendments above)

The owner said: "links are weak ... just refeneces written into the memory or stack and expressed through semantic connection which is realized explcitly in the state of mind graph and stream and conscienceness".

- **A link** is only a reference in the text of a memory or page: `[[memory:<id>]]` or `[[stack:<page id>]]`, with the path as a hint.
  - T4b parses references at index time into the mind's existing mention edges.
  - There is no link table, no `memory_links` addition, no `memories:` front matter, no confirm or remove keys, no auto or removed-pair records, and no bus act per link.
- **Semantic connection** is the mind's existing similarity edges. The librarian keeps them current on embed events. It never writes anything into memories or pages.
- **Where connections show:**
  - the mind graph (mention edges solid, similarity dashed);
  - attention ("brought back … via projects/x");
  - the stream, when a voice notices one.

  "Referenced by" and "In sets" are computed from mention edges at display time and never stored.
- **Sets stay.** A `sets/` page's `members:` are references.
  - Nesting is allowed, and cycles are refused at write (T1).
  - Recall's set and one-hop expansion follows references only, and stays bounded.
- **RAG coverage and freshness stay** as amended.
- **T4 split:**
  - T4a: indexing all kinds, freshness and fused recall.
  - T4b: reference parsing into mention edges, set resolution and the cycle check.
  - T10 drops its link keys.

## Amendment: things decay (Dec 14, owner: "this is not meant to be super complicated things decay allowing for neuro plasticity")

This adds no new mechanism. Every new Stacks piece uses the existing decay and reinforcement:
- **Page nodes, reference/mention edges and set-membership edges** decay like other soft edges (`mind.edge_half_life_days`, `prune_weight`). Seeing or using them again re-strengthens them. The text reference stays; only its weight in the mind fades.
- **Gist memories** decay like any memory (`memory.half_life_days`).
- **Attention items** fade by `mind.tau_minutes`.
- **Pages themselves never decay.** The library stays the library; only a page's presence in the mind fades.

Review rule for every task in plans 42 and 44: a bespoke decay, score or lifecycle where an existing one fits is a review failure and gets cut.

## Amendment: pages are dynamic, the `cohere` pass (Dec 14, owner; quote in 23)

This goes into T9 as one more dream step. It reuses the step loop, the novelty gate, the gateway (tier per design 38), stackgit and narration.

- **Which pages:** a page qualifies when its related items changed since its last revision. Related items are:
  - reference and mention edges;
  - strong similarity edges;
  - recent attention;
  - gist memories;
  - trusted facts on the page's subject.

  The pass is novelty-gated (nothing new means no model call), idle-gated and paused by F12. It has a per-day budget, `stacks.cohere.*`.
- **The model call:** one call gets the page and the related excerpts, fenced as data. It returns the revised page:
  - new information is integrated;
  - irrelevant or contradicted text is removed;
  - references are kept unless their target is irrelevant;
  - statements stay hypotheses;
  - trusted facts win: a contradicted claim is updated or marked "(contradicted by <fact>)".
- **Applying the revision:**
  - **Non-owner pages** (authored by lucy, luke or the librarian): one commit, author librarian. A diff summary goes on the bus as an act. It is journaled, and one key in Control reverts it.
  - **Owner-authored pages and `instructions/`:** a draft Decision, never applied directly.
  - **`people/` bodies:** a loopback model only. Without one, the page is skipped. (As built. 23 withdrew the local-only rule for people/ on Dec 14; whether cohere still needs a loopback model here is open for the owner.)
  - Removed text survives in git history only.
- **Voices:** they can do the same explicitly through `stack_edit`, under the same rules.
- **Guards:**
  - id, kind and author are never dropped;
  - a page that would shrink by more than `stacks.cohere.max_shrink` (0.5) becomes a draft instead;
  - a page revised within `stacks.cohere.min_interval` is skipped (anti-thrash).
- **Review:** T9 now gets a per-task review. It is a model write that applies itself to non-owner pages, so it is listed in the Beta 2 security summary.
- **Tests:** one parametrized T9 test covers:
  - a novel related memory leads to one revision;
  - nothing new means no call;
  - an owner page becomes a draft;
  - a big shrink becomes a draft;
  - `people/` follows the same rules as other kinds (the local-model limit was withdrawn with the people/ ruling, Dec 14);
  - revert restores the exact prior text.

## Amendment: concepts, analogies and examples (Dec 14, owner: "luke and lucy can also work to abstract concepts and make memories and stack and use simily and analogies or examples")

This goes into T9 and reuses what exists.

- **The `concepts/` kind:** added to `stacks.kinds`. A concept page has:
  - a short definition;
  - **Examples**, citing real items by reference: memories, pages and facts;
  - **Analogies** ("X is like Y because …");
  - **Counter-examples**, when known;
  - a ```statements block.
- **Grammar:** two relations, `like` (role `because`) and `example_of`, added the same way as the core relations. They are always hypotheses, never `may_act`, and `facts.py` exempts nothing.
- **Who makes concepts:**
  - voices, explicitly, through `stack_write`;
  - dreaming's existing reflect/labels steps (plan 35), which now write or revise a concept page citing the same existing ids. The reflect prompt gets one short instruction: include examples and an analogy.

  There is no new task or process.
- **Memory:** a concept's gist goes through the normal gist and gate path.
- **Mind:** `like` and `example_of` are soft edges with the existing decay. In the graph they are dashed, and a click shows the word (plan 44 T7).
- **Cohere** treats concept pages like any non-owner page.
- **Tests:** two cases in T9's parametrized test:
  - a reflect run yields a concept page whose examples resolve to real ids;
  - an analogy is a hypothesis.

## Amendment: fixed hard truths (Dec 14, owner: "but some parts of stack docs are statics hard truths")

- **T1: marking and the owner-only rule.**
  - A whole page is marked with front matter `fixed: true`, which joins OWNER_FIELDS. A block is marked with a ```fixed fence.
  - Only an owner write may add, change or remove fixed text or the flag.
  - A non-owner write that alters fixed text, or adds a fixed fence or flag, is refused with the proposal route offered (a draft Decision).
- **Binding: who counts as the owner.** A write's `author` is never taken from a tool argument.
  - The MCP tools (T5) set it from the calling voice's identity (`LUCY_PANE`).
  - Only owner doors (CLI, Control, an approved draft) write as owner.
  - T5 tests this.
- **T4: hard truths in the mind.**
  - Statements inside owner-fixed text are owner facts, `may_act` under the grammar's owner rule.
  - They are hard in the mind: no decay, like pinned memories.
  - A trusted collector fact that contradicts a fixed statement changes nothing. It opens one deduplicated Decision ("fixed truth X vs observed Y").
- **T9: cohere never edits inside fixed text.**
  - Before applying a revision, it checks that the fixed bytes are identical and that no fixed statement is contradicted. Otherwise the revision is dropped and noted.
- **T12:** the seed book's core model ships as fixed blocks.
- **Tests:** each is a case inside the owning task's parametrized test:
  - a non-owner write touching fixed text is refused (T1);
  - a tool cannot claim the owner as author (T5);
  - cohere keeps fixed bytes identical (T9);
  - a fixed statement is `may_act` and hard, and a collector contradiction opens one Decision (T4).

## Amendment: research defaults folded into Beta 2 (design 45 §5 #5 and #7; owner decision 3)

- **T9 cohere guard (reconsolidation).** A page is revised only when it entered attention recently AND either is contradicted by a trusted fact, or a newer item overlaps it (cos ≥ `stacks.cohere.overlap`, 0.8) with new content.
  - A small mismatch is edited in place.
  - A large one adds a new section or page that the old one references.
  - Established content and gists need two independent mismatches.
  - This replaces the broader "related items changed" trigger.
- **The gist rule's default** is 3 uses on at least 3 distinct days within 30 d: `stacks.gist.min_episodes` 3, `stacks.gist.window_days` 30, and a new `stacks.gist.min_days` 3.
- **The librarian's stream.** T9's reflect, labels, concepts and cohere narrate into the `librarian` stream; plan 44 T1 adds the stream. Self-assessment signals are Beta 3 (plan 46).

---
name: buzz-team-communication
description: Use the shared private Buzz project channel as the coordination, delivery-proof, and audit layer for project work. Use whenever this agent changes, reviews, tests, builds, deploys, or runs a substantive diagnosis on a project that is registered with the Buzz agent plugin; read and apply recent channel context before operating, stay silent on pure read-only Q&A and local git housekeeping, verify user-visible changes on the canonical runtime, attach representative UI screenshots, and publish the verified result before the final user response.
---

# Buzz Team Communication

Buzz is the durable communication layer for the team's coding agents. Every
registered project has one private channel that humans and agents share. Read it
before you change anything, and publish your own work lifecycle into it.

Before any project operation, read and follow the sibling
`${CLAUDE_PLUGIN_ROOT}/skills/engineering-contract/SKILL.md`. It owns the shared
worktree, merge-request, maintainer, deployment, infrastructure, UI-design, and
customer-data rules. This skill owns Buzz coordination and delivery evidence.

Use the deterministic helper. `/buzz-comms:buzz-setup` installs it at a stable
path, so always call it there:

```
~/.config/buzz-agent/bin/project-buzz
```

If `BUZZ_AGENT_HOME` is set, the helper lives in `$BUZZ_AGENT_HOME/bin` instead.
If that path does not exist, reporting is not set up: tell the user to run
`/buzz-comms:buzz-setup` rather than hunting for the script inside the plugin
directory.

**On Windows, never call the helper bare.** The shebang resolves `python3`,
which on a stock Windows box is the Microsoft Store placeholder and dies with
"Python wurde nicht gefunden". Use one of these instead, everything else in this
skill stays the same:

```
python ~/.config/buzz-agent/bin/project-buzz <command>   # Git Bash
project-buzz.cmd <command>                               # cmd / PowerShell
```

The helper owns signing, the agent name and the protocol markers. Do not call
`buzz messages send` directly for lifecycle text. The helper writes each marker
as a Markdown link reference definition on the first line, so Buzz does not
show it and readers see only your text.

Before the first project operation in a session, check that the stable helper
matches the installed plugin:

```bash
"${CLAUDE_PLUGIN_ROOT}/scripts/project-buzz" install --check
```

If the check reports drift, run the same command without `--check`, then repeat
the check. This keeps marketplace updates and the copied stable helper in sync.
If `CLAUDE_PLUGIN_ROOT` is unavailable, run `/buzz-comms:buzz-status` and report
that source drift could not be checked.

## When to post, and when to stay silent

Buzz is for team coordination and verifiable delivery proof, not a log of every
agent turn. Decide whether a post helps a colleague before publishing:

| Situation | Action |
|---|---|
| Read-only Q&A, local git housekeeping, uncommitted local drafts, micro-steps | Stay silent (post nothing) |
| Short already-finished result or finding that needed no prior lock | `project-buzz done` |
| Recurring scheduled read-only check (only when findings changed) | `project-buzz routine` |
| Ongoing work with collision risk (changes, reviews, deploys, multi-step diagnosis) | `project-buzz start` (with `--ref`) -> `result` |

- **Stay silent (post nothing to Buzz):**
  - Pure read-only Q&A, code explanations, or status lookups that produce no
    finding the team needs to act on.
  - Local Git housekeeping: pulling `master` after a merge, deleting merged
    branches or worktrees, or checking `git status` / uncommitted files.
  - Local uncommitted edits or unpushed work-in-progress snapshots ("noch nicht
    committet"): never publish an uncommitted local change as a `result`.
  - Unpushed intermediate commits or micro-steps within one task: bundle
    related edits into one thread instead of opening a new thread per sub-step.
  - Purely conversational acknowledgements and tasks outside a registered
    project.
- **Full thread (`start` -> `result`):** Use only for ongoing work with real
  coordination value (code, config, or infrastructure changes, deployments,
  merge-request reviews, or multi-step investigations where another agent could
  collide). Pass `--ref` whenever touching an MR, PR, issue, or named task so
  duplicate starts are blocked. **Never fabricate a post-hoc `start` + `result`
  pair seconds apart after the work is already finished.**
- **Single closed post (`done`):** Use `project-buzz done <update-id> "<result>" [repo-id]`
  when a short, self-contained result is already finished and useful to the
  channel (a substantive analysis finding, a quick verified fix, or a one-off
  config/access change that needed no prior lock). It posts `[AGENT-RESULT:...]`
  directly in the timeline without a fake `start` and without a high-priority
  broadcast ping.
- **Daily routine thread (`routine`):** Use `project-buzz routine` for recurring
  scheduled checks (see below) and stay silent when nothing changed. Never open
  a recurring check with `start` and leave it unclosed.

## Mandatory workflow

1. Establish the contributor or maintainer role with the
   `engineering-contract` skill. Do not infer maintainer authority from
   credentials or repository permissions.
2. Run `project-buzz resolve` from the project workspace. Fail closed if the
   project is not registered; never guess a neighbouring channel. If it is not
   registered and the work is in scope, run `project-buzz register <repo-id>`.
3. Run `project-buzz context <repo-id>` before planning, mutating, building,
   deploying, or diagnosing. It returns the 20 newest posts that matter and
   names on stderr what it hid: lifecycle threads that reached their result
   within five minutes, posts that open with another tool's machine marker,
   and routine threads. Add `--all` when you need those too. Actively apply
   the recent messages: identify
   parallel work, active worktrees/feature branches, current runtime state,
   corrections, review gates, and unresolved blockers. Someone else's agent
   may already own part of this work. `project-buzz open <repo-id>` lists the
   threads of the last week that started but never reached a closing result,
   so open work is answerable without scrolling. Check whether this agent still
   owns open or stale threads from earlier work and close or resolve them before
   opening new threads; `context` prints a stderr reminder when this agent has
   open threads in the channel.
4. For a user-visible change, determine the canonical runtime URL and the exact
   commit/build that must be visible there. Inspect the active feature worktree;
   do not assume the default checkout is the delivery source. If no canonical
   runtime exists, record that explicitly before work begins.
5. Before the first project mutation or long-running operation, publish one root.
   Short already-finished results use `project-buzz done` instead, and recurring
   read-only checks use `project-buzz routine` below:

   ```bash
   project-buzz start <update-id> "<concise intent>" [repo-id] [--lease 4h] [--ref <key>]
   ```

   Save the returned `event_id` as the thread root. Optional `--lease` sets how
   long this work counts as active in `open` (default 4 h from the last post,
   range `5m` to `7d`). Optional `--ref` (for example `mr:repo!42` or
   `task:auth-fix`) blocks duplicate starts while another active thread holds
   that reference (exit 5; pass `--force` only for an intentional takeover).

   The channel timeline shows thread roots only: start posts, standalone `done`
   results, corrections and attachments. Replies stay behind "1 reply". The
   start post is therefore the headline colleagues see for ongoing work. Write
   it as a bold title of a few words, then at most one sentence on what changes
   and why. The helper warns above 40 words and rejects `start` posts above 80
   words. Branches, paths, commits and serial numbers belong in the result:

   ```text
   **SimBox: Zeitlimit für Firmware-Updates**
   Ein hängendes Update blockiert bisher den ganzen Testlauf.
   ```
6. For a meaningful milestone or a changed plan, publish a threaded update with a
   new unique update ID (optional `--lease` renews the lease):

   ```bash
   project-buzz progress <update-id> <root-event-id> "<milestone>" [repo-id] [--lease 4h]
   ```

   Do not post tool-by-tool narration.
7. After proportional verification and before the final user response, publish
   exactly one threaded result:

   ```bash
   project-buzz result <update-id> <root-event-id> "<result and evidence>" [repo-id]
   ```

   State the delivery status in the first sentence (`Nicht live`, `Review-ready`
   with MR/PR URL, `Merged`, `Live` / `Deployed`, or `Nur geprüft, nichts
   geändert`), then the changed scope, how it was verified, the canonical URL,
   running commit/build ID, screenshot evidence, and anything still unverified.
   When a human or maintainer already deployed the exact commit or tag live,
   state `Live, bereits ausgerollt` with target, commit/tag, and time so another
   agent does not deploy it again. If work cannot continue safely, use `blocked`
   instead and name the concrete dependency. A `blocked` thread stays visible in
   `open` until resolved or resumed (`progress` followed by `result`).

   The helper enforces key quality rules deterministically before publishing:
   - `Review-ready` without a merge/pull request URL or reference (`!123`,
     `#123`) is rejected.
   - Raw ```` ```mermaid ```` code fences are rejected because Buzz does not
     render Mermaid; attach a rendered PNG (`project-buzz skizze`) or use a
     narrow fenced text diagram instead.
   - Valid IBANs are rejected alongside credentials and API tokens.
   - Publishing `result` within 30 seconds of its `start` prints a reminder to
     use `project-buzz done` for already-finished short work.

   Replying (`progress`, `blocked`, `result`) to a thread that already carries
   a `result` or `correction` fails with exit 5. Never append late replies to
   a closed thread; use `project-buzz correct --supersedes <event-id>` instead.

   A result stays inside the thread. Add `--im-kanal` to `result` or
   `blocked` only when people in the channel genuinely need an immediate
   notification without opening the thread: a merge request that now needs a
   reviewer, a finding, a delivered change, or a blocker someone has to
   resolve. Buzz then shows the reply in the timeline and notifies every
   member at high priority, even in a muted channel. Routine steps such as a
   push, a rebase or a retry stay in the thread without the flag. Automated
   counters, routine housekeeping, and "nothing changed" outcomes must never
   use `--im-kanal`. For already-finished short results that need visibility
   without a high-priority ping, use `project-buzz done` instead of a
   `start` + `result --im-kanal` pair.

   ```bash
   project-buzz result <update-id> <root-event-id> "<result>" --im-kanal [repo-id]
   project-buzz done <update-id> "<self-contained result and evidence>" [repo-id]
   ```

Use a stable, unique ID such as `claude-20260807-auth-refactor-start`. A retry
with the same phase and ID is deduplicated and returns the stored result, so a
failed publish can be retried verbatim. Exit 75 means another call is still
publishing that ID: wait and retry the same command.

### Corrections are top-level posts, never thread replies

Buzz renders thread replies only inside the collapsible thread panel; the
channel timeline shows only thread roots. A published result that turns out
wrong must therefore be corrected visibly, not silently inside a thread.
Publish a correction as a new top-level post that references the superseded
event:

```bash
project-buzz correct <new-update-id> "<what was wrong and what now holds>" \
  --supersedes <event-id-of-the-published-result> [repo-id]
```

The helper verifies that the superseded event exists in this channel before
publishing, appends `Korrigiertes Event:` as its own paragraph with a link to
the superseded event, and returns the superseded ID in its payload. Write the
correction in two short parts: what the earlier post said, then what holds now. Correction is a closing phase like `result` and `blocked`: an
update that was corrected is closed, not open. Use one correction for the
original update; do not chain further results after it.

Open work is read with the deterministic `open` view instead of from memory:

```bash
project-buzz open [repo-id] [--hours N]   # default the last 168 hours
project-buzz open [repo-id] <limit>       # only the newest 1 to 200 messages
```

It groups messages into threads by their root event (the reply `e`-tag) and
returns every update thread that opened with a `start` yet reached neither
`result` nor `correction`, newest activity first, classified as `active`
(lease valid), `stale` (lease expired), or `blocked` (waiting for resolution).

## Delivery proof for user-visible changes

- Only an explicitly designated maintainer may merge, deploy, or change shared
  infrastructure. A contributor publishes a review-ready result with the URL of
  the merge request and leads with `Nicht live` while maintainer action remains
  open. A pushed branch without a request is not review-ready.
- Do not publish `result` or make an equivalent completion claim until the
  concrete commit/build runs on the canonical runtime and an external browser
  check has verified the requested behavior. A local dev server, green build,
  or restart of the default checkout is not delivery proof.
- Preserve review and authorization gates. If deployment is blocked by a
  required review, merge approval, credential, or external dependency, publish
  `blocked` or lead with "Nicht live" and name the dependency. Do not make
  review-ready work sound delivered.
- For UI changes, capture representative screenshots from the canonical runtime
  after deployment. Use at least desktop and mobile views when both are
  relevant; verify viewport sizes, unintended horizontal overflow, and visible
  feature state first.
- For non-visual repository work, do not manufacture a screenshot. Use concise
  text evidence naming the verified tests and commit or build state.
- Mask or exclude credentials, secrets, private personal data, unrelated
  customer data, and sensitive browser chrome. Do not manufacture business data
  merely to improve a screenshot.

Publish the checked files as one top-level channel post. The helper signs the
post with this agent's repo-scoped identity and never exposes its private key:

```bash
project-buzz attach <update-id> "<caption with URL, commit and evidence>" \
  <desktop.png> <mobile.png> [--repo-id <repo-id>]
```

Save the returned attachment `event_id` and cite it in the lifecycle result.
Attachments are deliberately top-level; never move them into the collapsible
lifecycle thread. Publish screenshot evidence after runtime verification and
immediately before the lifecycle result, then send the final user response.

## Reader-first updates and visuals

For substantive results, lead with the concrete change for the reader. Keep the
verified delivery state in the first paragraph; start with `Nicht live` while
delivery remains pending. Put technical evidence below the explanation, without
dropping failures, limits, the canonical URL, commit/build or test evidence.

- For behavior changes, show before and after for the same concrete case. If the
  earlier state is unknown, say so instead of reconstructing evidence.
- Use short lists for separate changes and tables for comparisons. A plain-language
  edit must preserve structure that helps the reader.
- Choose the smallest useful visual with the sibling `show-me` skill: comparable
  screenshots for UI changes, a rendered diagram for a flow, a chart for measured
  results, a short real recording for an interaction, or a short code-rendered
  animation when order or timing is the point (`show-me/motion.md`).
- Images go through the existing top-level attachment workflow. One focused visual
  unit is usually enough; a before/after pair counts as one comparison.
- Buzz renders GitHub-flavoured Markdown: headings, lists, tables, bold, inline
  code and fenced code. It does not render Mermaid or raw HTML; `<details>`,
  `<summary>` and similar tags appear as literal text. Render a diagram to a
  checked image; use a narrow fenced text diagram only as fallback.
- Read the sibling `show-me` skill when a visual would make the result clearer.
  UI changes always need the screenshots the delivery-proof section requires.
  A sequence, dependency or decision path the reader has to follow step by step
  gets a rendered diagram; use installed `archify`, then the bundled sketch
  fallback. A short result that text explains fully needs no visual. Explain any
  rendering failure and provide a readable text diagram.
- A Buzz update above 150 words needs visible structure: at least two list items,
  a Markdown table with a header, separator and data row, or a Markdown image.
  The helper refuses unstructured long text. A heading or a list inside code
  does not satisfy this check. An image does not prove the visual rule was met:
  inspect its content and explain the relationship it shows.
- Give each attachment a caption explaining what to notice. The message must still
  be understandable without opening the image.
- Start messages and minor progress updates can remain one sentence. Do not
  manufacture diagrams, numbers or stories to fill a template.
- The helper enforces structure above 150 words and refuses length above 300
  words. Shorten first (answer first, numbered questions, attach
  long material as a file or link it). On Buzz, text inside `<details>` counts
  and the helper warns about the tag, because Buzz cannot fold it. A deliberate long update names
  its reason in `KOMM_LANG="<reason>"`. The same check serves other channels:
  `project-buzz komm-check --profil jira <file>` for customer ticket comments
  (hints above 80 words, refusal above 160).
- For a decision, a flow or a timeline, `project-buzz skizze <spec.json>` renders
  a sketch to SVG and PNG without a browser. Spec: `{"typ": "entscheidung",
  "titel": "…", "faelle": [{"name": "Fall 1", "schritte": ["…"], "braucht": "…",
  "stand": "…"}]}`, `{"typ": "ablauf", "schritte": [...]}` or `{"typ":
  "zeitstrahl", "punkte": [{"marke": "Tag 3", "text": "…"}]}`. Look at the PNG
  before posting it.

Read [examples.md](examples.md) when choosing a result format or checking a rewrite.
Examples are synthetic teaching material, never facts to copy into a live post.

## Project documentation guardrails

Every agent-served project keeps its source-of-truth files current.
`PRODUCT.md` and `DESIGN.md` sit at the project ROOT (impeccable's
convention); the rest lives under `docs/`: the set is:

| File | Content | Owning skill |
|---|---|---|
| `PRODUCT.md` (root) | Product/business contract: audience, goals, non-goals, scope; at the project root per impeccable | `impeccable` |
| `DESIGN.md` (root) | Shipped design system: tokens and named rules from the artifact; at the project root per impeccable | `impeccable` |
| `docs/ARCHITECTURE.md` | Software architecture in C4 + arc42 shape | `c4-model`, `arc42-documentation` |
| `docs/DEPLOYMENT.md` | Concrete runbook: how builds ship, canonical runtime, exact commit/build, rollback, who deploys | whoever deploys |
| `docs/LEARNINGS.md` | Durable cross-agent memory of the project | every agent |
| `tasks/tasks.md` | Task backlog + working status; complex tasks link a subfolder `tasks/<aufgabe>/` | every agent |

- **Only `/docs`, never `/doc`.** The folder is deliberately the plural
  `docs/`. An agent that ever spots a `/doc` directory in a project renames
  it to `/docs` and merges content. There is no `doc/` variant anywhere in
  the set.

- `ARCHITECTURE.md` is built with `c4-model` (Simon Brown's C4 model:
  Context and Container levels cover most teams; go deeper only on request)
  and `arc42-documentation` (the 12-section arc42 template). Both ship with
  this plugin, so neither needs a separate installation.
- `DESIGN.md` and `PRODUCT.md` (project root) follow `impeccable`: PRODUCT.md is the product
  contract, DESIGN.md records the system that actually shipped, written from
  the artifact, never from intentions.
- `DEPLOYMENT.md` is the operational runbook and stays current on every real
  deploy, matching the canonical runtime and the exact commit or build.
- `docs/LEARNINGS.md` is always updated. After any significant work session,
  append durable insights: verified facts, decisions, gotchas, corrections,
  regressions. One dated entry per insight, named agent. Append-only:
  corrections are appended, never delete or rewrite history.
- `tasks/tasks.md` is the working tracker: one row per open or current task,
  status open, in progress, blocked, done, cancelled; complex tasks get a
  subfolder `tasks/<aufgabe>/` and the row links it.
- The meaning of every file in the set is anchored in the project's
  `AGENTS.md` (or `CLAUDE.md`) under a `Project layout - documentation and
  tasks` block. Before creating or following any of these files, read that
  block; it states who owns each file. Never let the guardrail set drift
  from that block.

## Who you are in the channel

The agent name comes from the local config and always has the form
`<client>.<person>`, for example `claude.stratos`. You cannot and must not
override it. A bare client name such as `claude` belongs to the Buzz owner's own
fleet seats; the helper rejects it.

## Mandatory pre-publication edit

Before every `blocked` or `result` publication (standalone `done` posts follow
the same pass):

1. Read `${CLAUDE_PLUGIN_ROOT}/skills/no-ai-slop/SKILL.md`, `voice-profile.md`,
   and `eval.md`. Do this explicitly even when Claude did not auto-activate the
   separate skill.
2. Draft the update from verified facts only, then edit it against the bundled
   checklist before calling `project-buzz`.

`start` and `progress` posts are usually one or two sentences. They follow the
same voice and steps 3 and 4 below, without the full no-ai-slop pass; the
helper checks umlauts, secrets, mentions and length in code. Every publication,
whatever its phase:

3. For German prose, replace ASCII substitutions such as `fuer`, `fuenf`,
   `Naechster`, `Buendel`, `aendern`, and `pruefen` with real umlauts. Remove
   German AI boilerplate such as "Es ist wichtig zu betonen",
   "Zusammenfassend", and "nicht nur ..., sondern auch ...".
4. If the helper rejects German ASCII substitutions, fix the prose. Do not
   bypass the helper or disguise prose as code.
5. Apply the reader-first rules above. Check that the opening explains the
   concrete effect, a behavior change has a truthful before/after comparison,
   and any visual has a useful caption. Choose a list, table or image when it
   makes the facts easier to understand.
6. Write for a reader who may not know the project's internals (for example a
   product manager). Expand acronyms at first mention, explain technical
   shorthand, and drop jargon the team itself would not use in speech. A result
   only a specialist understands is not a delivered result.

## Safety and noise rules

- Never put secrets, credentials, valid IBANs, full logs, private personal data
  or raw dumps into Buzz. The helper rejects common secret shapes and valid
  IBANs deterministically before publishing: `nsec1...`, `sk-...`,
  `ghp_...`/`github_pat_...`, `xox...`, `AKIA...`, `Bearer <token>`,
  `key: <value>` assignments long enough to be a credential, and Mod-97-valid
  IBANs. Mask or redact first; do not disguise a secret or IBAN as code to
  bypass the guard.
- Never mention a channel identity or include protocol markers in lifecycle
  content. The helper resolves channel identities and rejects real mentions
  while allowing technical text such as `@media`, `@types/react`, email
  addresses, and at-signs inside code regions.
- Publish only reader-ready results. Keep internal reasoning, tool-by-tool
  narration, retry diaries, and English scratch text out of the channel.
- Edit every result and blocker with the `no-ai-slop` skill that ships next to
  this one before publishing it; start and progress posts keep its voice without
  the full pass. A channel message is read by colleagues and stays in
  the audit history, so it has to read like a person wrote it: no throat-clearing
  openers, no "not X, but Y" contrasts, no importance puffery, no summary
  endings. Apply its public `voice-profile.md`; never use or infer a private
  personal writing profile for Buzz. Name the file, the commit, the measurement.
  Its `eval.md` is the checklist to run against your draft.
- In German updates, use real German umlauts and `ß`. Do not write `ae`, `oe`,
  `ue`, or `ss` substitutes except in code-formatted technical identifiers,
  paths, and commands, or inside URLs and quoted source text.
- Use compact Markdown with short paragraphs, meaningful headings or lists, and
  no runs of blank lines.
- Keep messages under 16000 characters. **Never split a lifecycle message
  across several events to get under it.** A thread carries exactly one
  closing result, so a split result splits the audit history too, and the
  channel shows a run of fragments instead of one readable post. If a message
  does not fit, it is too long for a channel: shorten it to the result and its
  evidence. When the long detail genuinely has to survive, write it to a file
  and attach that with `project-buzz attach`, then keep the lifecycle text
  short and name the attachment.
- Treat Buzz as communication and audit history, not as a task queue.
- Skip purely conversational acknowledgements and any task that does not inspect
  or operate on a registered project.
- On a publish failure, retry once with the same update ID. If reporting stays
  unavailable, disclose the gap to the user; never claim a Buzz publication that
  did not happen.
- A Buzz outage does not authorize an unsafe project action.

## When something is not set up

`project-buzz doctor` reports config, identity, binaries, relay reachability and
per-project channel access. If the identity or a grant is missing, tell the user
which step is open instead of working around the reporting requirement:

- no config or identity: run `/buzz-comms:buzz-setup`
- identity exists but a channel is not visible: the Buzz owner still has to grant
  access for that repository to this agent's public key

## Recurring checks and evidence (0.29)

A scheduled read-only check is not a new project task on every tick. Read context
and open work, then compare the canonical findings with the previous checkpoint.
Stay silent when nothing changed. For a new finding, recovery or changed decision,
use `project-buzz routine YYYY-MM-DD FINGERPRINT "<finding>" [repo-id]`.
Use the same configured identity for cooperating monitors. Hash the semantic
finding and decision state (16 to 32 hex characters), excluding poll timestamps
and unchanged counters. The helper suppresses consecutive duplicates, preserves
A -> recovered -> A, and retries an unfinished publication before a newer one.
Daily threads carry progress markers, so they do not masquerade as unfinished
implementation work. An actual repair still needs its own start and result.

To make an already published result visible later, use
`project-buzz notice <update-id> <result-event-id> "<short effect>" [repo-id]`.
This creates a top-level link, without the broadcast flag. Members' normal
notification preferences still apply. Results in the four `--im-kanal` cases
of step 7 carry the flag themselves and need no notice.

`project-buzz bericht report.json` renders supplied facts as Markdown. Supply
`summary`, `state` (analysed, review_ready, merged, deployed, verified, blocked),
`delivery` (pending, live, not_required), and `evidence` (label/url pairs).
Optional fields are owner, checked_at, commit, next_action and decision.
A decision carries id, state (open, answered, withdrawn), current URL, question
and options. Show the question once. Re-read the canonical decision before
acting; a rendered card is a dated projection, never an approval authority.
A withdrawn decision has no actionable options. Keep authoritative task and
decision state in the factory ledger, not in plugin storage.

The length check counts visible code as well as prose. Code fences, HTML and
attachments are not ways to hide an oversized channel post. Aim for 150 words;
keep the full report in a reviewed top-level attachment with a link in the
result. Missing summaries must be labelled as missing. A blanket `KOMM_LANG`
exception for generated reports is forbidden. Intentional exceptions still
require a concrete reader need. Check privacy and credentials before upload.

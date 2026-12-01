---
description: Open the compact Buzz channel and plugin status UI panel
---

In Claude Code 2.1.287 or newer with Mods enabled, `/buzz-comms:buzz-ui` (or `/buzz-ui`) opens the compact Buzz & Plugin status panel directly without starting a model turn.

If this message reached the model, this Claude Code version does not execute hook modules (`modules` in `hooks/hooks.json`). Fall back to `/buzz-comms:buzz-status` and run read-only diagnostics via `project-buzz doctor`, `install --check`, and `project-buzz open`.

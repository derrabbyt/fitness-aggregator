# 04: Agent loop, memory, guidelines

Status: ready-for-agent

Blocked by: 01

Spec: ../spec.md

## What to build

Anthropic SDK tool loop on one model (Opus default, a setting). System prompt = `guidelines.md` (about a page: phase table and rules from the spec, reference maintenance method, data-quality rules incl. Christmas 2026 and the December step history, MFP writes never retried) + profile + notes + training plan + current phase/targets + open proposals + a compact data summary.
Memory: every user message, assistant message, tool call and tool result goes to `messages` and is replayed; above the token budget (60k, setting) the oldest turns are folded into `summary` by the model. Scheduled messages go into the same history. Cache breakpoints on system prompt and history; max 15 tool rounds; tool results capped ~8k tokens; tokens logged per turn. Model failures are reported to ticket 02's alerts.

## Done when

- [ ] Tests with the fake model: tool calls and results are replayed next turn; a scheduled message is in the next chat's history; summarising kicks in over budget and keeps notes out of it
- [ ] guidelines.md written and reviewed by the user

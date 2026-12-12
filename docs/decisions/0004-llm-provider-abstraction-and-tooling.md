# ADR-0004: One orchestrated LLM workflow behind a provider abstraction, with narrow tools

- **Status:** accepted · default provider amended by ADR-0006 (accepted 2026-10-28: Groq free tier, `openai/gpt-oss-120b`, $0 budget)
- **Date:** 2026-10-27
- **Requirements:** FR-02, FR-08, FR-09, FR-13, blueprint §9–10

## Decision

- `services/api/app/services/llm/` exposes `generate_structured(schema, messages, tools)`; providers (Anthropic first) implement it. Model and provider come from env (`LLM_PROVIDER`, `LLM_MODEL`).
- Structured outputs only for anything that changes data; every result is parsed into Pydantic and validated against the exercise catalogue and coaching policy **before** it is saved or shown. Invalid → repair once → escalate (FR-02).
- The model gets narrow, authorized tools (`get_current_plan`, `generate_plan_draft`, `request_trainer_review`) — never SQL or unrestricted reads.
- The assistant may only say an action happened after the backend confirms it (FR-09).
- No multi-agent architecture until evals show a benefit (blueprint §9).
- Every call records latency, tokens, cost, outcome (FR-13); a monthly budget guard (`LLM_MONTHLY_BUDGET_USD`) fails closed.
- Eval suite in `services/api/app/services/evaluation` + fixtures in `data/evaluation-fixtures/ai`; run on every prompt/model change.

## Consequences

The Claude Pro subscription does not include API usage — the API key is a separate, pay-as-you-go cost. Keep fixtures small and cache plan drafts in dev.

## Amendment 2026-10-29: training-plan lifecycle (M3 S4, FR-02)

A generated plan is a **version**, never an edit. Each `POST /training-plans/generate` creates one row in `training_plans`, numbered `version` 1, 2, 3… per member. Plans that need review get a number too. A version has one of three statuses:

- **`active`**: the plan passed schema and domain validation, first try or after the one repair. A member has at most one active plan (a partial unique index enforces it). Saving a new active plan moves the previous one to `superseded` in the same transaction.
- **`superseded`**: an earlier active plan, still readable (`GET /training-plans`, `GET /training-plans/{id}`). Sessions can still reference it.
- **`needs_review`**: still invalid after one repair. It is saved with its `validation_issues` (code + validator message, never model text) and the last draft that parsed, for trainer review. It **does not** supersede the active plan. The member API returns it with `plan: null`, so a rejected draft is never shown (principle 2). Trainer review and approval are M5. Until then the status is terminal.

What else is stored with each version: `prompt_version` (`plan-v1`), provider, model, and `generation_metadata`. That holds the effective inputs, the defaults applied, per-attempt outcome, tokens, latency, list and billed cost, and the prompt file hash. It never holds prompt or model text.

Generation is single-flight per member (a claim row in `plan_generation_claims`, migration 0005, committed before the model call and deleted when the plan is saved; a claim older than 3 minutes is taken over, so a crashed worker never leaves a permanent lock; a concurrent request gets 409 `generation_in_progress`). No transaction or pooled connection is held during the model call. It is also idempotent per `Idempotency-Key`: the same key returns the stored version without calling the model, even if the member's profile has changed since (send a new key to plan from the new profile). A busy or unavailable provider saves nothing and returns 503 (`coach_busy` with `Retry-After`, or `ai_unavailable`).

Plans are only deleted together with their member. `workout_sessions.training_plan_id` references them with ON DELETE NO ACTION (migration 0004).

## Amendment 2026-12-12: controlled modification and proposals (M4 S5, FR-02, FR-10)

A change to the member's plan is also a **version**, never an edit of the old one. `services/plans/modification.propose_modification` is the one entry point; the member's own edits (`POST /training-plans/modifications`), rule-based adjustments (FR-10, S6) and the assistant's plan-change tool (FR-09, S8) all call it, so all three are validated by the generated plans' validator and none can write a plan the validator would refuse.

- A version records `source` (`generated`, `member_modification`, `adjustment_rule`, `assistant`), `reason`, `parent_plan_id` and `changes` (the server's diff of before and after, per exercise). Migration 0008.
- **`proposed`** is a stored change that is not the member's plan. Only the member's own act makes it `active` (`POST /{id}/confirm`), and that supersedes the plan it was based on. Rules and the assistant can only propose (the service refuses `apply=True` for them), which is how "never says a change happened before the backend confirms" is enforced. **`declined`** and **`expired`** (the base plan was replaced first, e.g. by regeneration) stay in the history and never become active. At most one proposal is pending per member (partial unique index): decide on it, then the next can be made.
- Confirming validates again against the profile as it is then. A change is judged on the issues it introduces, so a problem the plan already had (equipment given up since) does not block an unrelated edit. Nothing is fixed silently: a refused change returns the validator's issues and saves nothing.
- Edits are `swap` (a catalogue exercise the equipment allows; sets, rest and reps carry over, or the new exercise's default) and `adjust` (sets, reps or duration, rest) within the plan bounds. Members change exercises, not the schedule.
- `Idempotency-Key` on a change replays the stored version; a key that made another kind of version is 409. Confirm and decline are idempotent by state. Every step takes a row lock on the member (`FOR NO KEY UPDATE`), also the save step of a generation, so proposals, confirmations and regenerations of one member run one after another.
- Changes cost no model call; they are capped at `PLAN_MODIFICATIONS_PER_DAY` (30) per rolling 24 h so history is not flooded. They do not count against the generation cap.

# Progress

Current milestone: **M5 — Gym operations + hardening** (planned 2026-12-14, slices S0–S10 below).
Next up: build the slices in order of their dependencies; deploy is the owner's last step (Render and Vercel accounts). Your actions: enable **Zero Data Retention** in the Groq console (ADR-0006 §1) and then run the live evals (`make eval-ai`, `make eval-ai-nutrition`, `make eval-ai-assistant`); spot-check `data/nutrition/ingredients.json` against USDA FoodData Central; `make bench-phone` on a mid-range phone (ADR-0010); record shallow and forward-lean squats so the cue thresholds can be calibrated.

> Claude: read this file at the start of a session (the SessionStart hook prints the top of it).
> Update it with `/handoff` at the end of a session. Keep it short — history lives in git.

## Milestones (blueprint §11)

### M0 — Foundation ✅ done 2026-10-28

Monorepo + CI, exercise contract with parity, DB + RLS, JWKS auth, profiles API, logging, web auth, shell/onboarding/profile. Evidence: EXIT e2e (sign up → onboard → sign out → sign in → own profile), cross-member denial, axe; independent code + security reviews; merged #15–#24. ADRs 0003, 0007, 0008 accepted.

### M1 — 3D trainer ✅ done 2026-10-28

Squat demo opens, plays, pauses, replays (`exercise-viewer.spec.ts` EXIT); generated CC0 mannequin + IK clips (ADR-0009); asset gate; #26–#32.

### M2 — Live vision engine ✅ done 2026-10-28

**Exit:** "a member can perform a supported squat while the application tracks and counts repetitions, with explicit handling of unreliable tracking." **Proven by** `live-coaching.spec.ts` EXIT (real model in the worker, mannequin fake camera: 5/5 reps, count frozen while hidden, no outbound requests) + `live-coaching-states.spec.ts`. Worker + lite model + self-hosted runtime (ADR-0010); squat ruleset v3 calibrated on 25 Pexels clips (counting P 1.00 / R 1.00, refusal 12/14); live page with guidance, confidence and failure states; security + code reviews fixed (#34–#42). Open: phone benchmark (you).

### M3 — Integrated AI coaching ✅ done 2026-11-03

Plan → demo → tracked workout → saved summary (`workout-journey.spec.ts` EXIT, #66); Groq plans (ADR-0006), sessions + outbox + consent (ADR-0011), cue engine, eval suite; #43–#70. Accepted limitations still open: squat cue thresholds uncalibrated; budget guards per process; the medical-wording check can send a legitimate plan to `needs_review`.

### M4 — Full member experience ✅ done 2026-12-14 (curl tracking deferred)

**Exit (§11, as adjusted by owner decision, ADR-0015):** "the supported member journey works end to end across all three initial exercises": squat and push-up are tracked live; the curl is a 3D demo with manual sets, and **live curl tracking moves to M5**. **Proven by** `workout-journey.spec.ts` M4 EXIT (#89), green on three separate CI attempts with no flaky retries: plan with squat, push-up and curl → each 3D demo plays → squat and push-up counted on their mannequin feeds, count frozen while nobody is in view, no request started while a camera stream is live, nothing off-origin → curl logged by hand → complete, reload, saved summary (tracked push-up set accepted server-side) → progress view → an adjustment proposal that cites the two recorded sessions → a second member sees none of it.

- [x] S0 capture in CI (#77; without a Pexels key #81; ADR-0012 accepted with sheets private from now on)
- [ ] S1 curl analyzer → **deferred to M5** (ADR-0015): lite recall ceiling 74/80 = 0.925 against the 0.95 gate after four stock batches; labels, fixtures and gate kept on branch `feat/fr-05-curl-analyzer`
- [x] S2 push-up analyzer, ruleset v1, side view (#84, sources #82): counting P 0.98 / R 0.98, refusal 36/41, 0 false cues on 104 judged reps (in-sample, labelled by eye by the agent)
- [x] S3 curl and push-up 3D clips (#75) · S4 live tracking by exercise with per-exercise placement (#86)
- [x] S5 plan versions and controlled modification, migration 0009 (#76) · S6 progress view and rule-based adjustments (#79)
- [x] S7 nutrition from USDA FDC, ADR-0013, migration 0008 (#78) · S8 coaching assistant with consent-gated chat storage, ADR-0014, migration 0010 (#80, its security review fixed in-PR)
- [x] S9 EXIT e2e (#89); milestone code review and security audit: no Blockers; fixes in #90 (reps counted and recorded only from reliable frames), #91 (capture workflow split into read and write jobs, actions pinned, download hops checked), #92 (health signals unlinked from member logs, per-member LLM token share, request-hash idempotency); `main` protected by a ruleset (PR + api, web-and-packages, e2e, GitGuardian)

Accepted limitations: push-up cues (`depth.shallow` 100°, `hips.sag` 25°) uncalibrated, and no fired push-up cue is proven end to end; push-up thresholds tuned on the gate set (no held-out set); nutrition values transcribed, not yet verified against FDC; the HTTP status of some coach and nutrition responses still hints at the outcome (ADR-0013/0014 notes); chat purge exists but is not scheduled; message limiter, replay cache and budget are per process; weekly progress windows are UTC.
Deferred to M5: live curl tracking (ADR-0015) · schedule the 90-day chat purge and add a delete path for saved nutrition allergies (before real members) · a CI check that fails while `values_source` still says "transcribed" · trainer review, escalation and re-consent (from M3) · pin `ci.yml` actions by SHA · contact-sheet destination in a private repo (`SHEETS_REPO`) · ask GitHub Support to garbage-collect the deleted `fixtures/*` commits (contact sheets reachable by SHA) · Next.js 16.4.3 security advisory upgrade (owner decision) · Nutrition and Progress in the top nav (owner decision).

### M5 — Gym operations + hardening (wk 11–12)

**Exit (§11, verbatim):** "an administrator can manage the demo gym, a trainer can review assigned members, and the core system is deployed with observable operational behavior."

Already there (checked in code, 2026-12-14): roles enum and `require_role` (ADR-0007), `gyms` and `gym_memberships` tables only (no assignments, audit or escalations), `/app/trainer` and `/app/admin` are placeholders, a Dockerfile that can't see `data/`, `/health` only, plan `needs_review` status with no human queue, chat purge code not scheduled. Access model: **ADR-0016**. Hosting: **ADR-0005 accepted** (Render free for the API, Vercel Hobby for web).

Riskiest unknown: whether the API runs as a production container at all (the image doesn't contain `data/exercise-catalog` or `data/nutrition`, and nothing has ever booted it). S0 answers it first, in CI.

- [ ] **S0 spike: production container in CI** (NFR-Portability, FR-13) — Docker build from the repo root with catalogue and nutrition data, `alembic upgrade head` on an empty Postgres, boot, `/health` and new `/health/ready` (DB reachable, migrations at head) pass; CI job `container-smoke`. backend-engineer · S
- [ ] **S1 gym data model and access** (FR-11, FR-01; ADR-0016) — migration 0011 (`trainer_assignments`, append-only `audit_events`, `escalations`, `gyms.join_code`, membership `display_name` and `sharing_consented_at`, `plan_source.trainer`); `services/gym_operations/access.py` (scope checks, 404 on no access); audit writer; zod contracts plus parity; demo gym seed script. Tests: scope matrix (member, unrelated trainer, other gym's admin all 404), audit rows append-only, migration up and down. backend-engineer · M · after S0
- [ ] **S2 admin API** (FR-11) — join and leave a gym by code with sharing consent; admin: members with status and engagement (sessions last 30 days, last workout), set membership status, assign and unassign trainers, make a member a trainer, rotate the join code, read the audit trail; `GET /admin/analytics` (gym aggregates). Every action audited. Tests: each action works for its gym's admin and 404s for another gym's admin, a trainer and a member. backend-engineer · M · after S1
- [ ] **S3 trainer API** (FR-11, FR-10, FR-02) — `GET /trainer/members`, member detail (plan versions, workout summaries, progress), trainer plan change (`source=trainer`, `apply=True`, reason, audit). Tests: assigned trainer reads and changes, the change is a new version with an audit row, unrelated trainer 404, consent withdrawn (member left) 404, no nutrition or chat fields in responses. backend-engineer · M · after S1
- [ ] **S4 escalations** (FR-11, FR-06, FR-02) — raised by a gym member's `needs_review` plan, by the member ("ask my trainer") and by the trainer; trainer queue, acknowledge, resolve; notes never logged, removed with the membership. Tests: each source creates one escalation, only the assigned trainer sees it, idempotent member request, resolve audited. backend-engineer · M · after S3
- [ ] **S5 web: admin, trainer and member screens** (FR-11) — `/app/admin` (members table, status, trainer assignment, make trainer, join code, audit trail, analytics), `/app/trainer` (assigned members, member detail with plan, sessions and progress, change plan, escalation queue), member side (join a gym, see your trainer, "changed by your trainer" note, ask my trainer, leave the gym); role-aware nav, Nutrition and Progress added to the nav. Component tests, axe, keyboard, phone width. test-engineer · L · after S2–S4
- [ ] **S6 operational visibility** (FR-13) — rolling in-process counters: requests and errors per route with p50/p95 latency, LLM calls, failures, tokens and estimated cost per feature, tracking reliability from saved sessions; `GET /admin/system-health` for platform admins (no member data); `/app/admin/system` page. Tests: counters, privacy (no ids or text), role gate. backend-engineer · M · after S0
- [ ] **S7 hardening and M4 deferrals** (FR-01, FR-08, FR-09, NFR-Security) — account export (`GET /users/me/export`) and deletion (`DELETE /users/me`, our rows, tombstone so provisioning never resurrects the user); 90-day chat purge run at API start and daily; delete path for saved nutrition allergies; `ci.yml` actions pinned by SHA; dependency audit job (pnpm and pip-audit); Next.js upgrade past the 16.4.3 advisory. backend-engineer · M · after S1
- [ ] **S8 deployment pipeline** (NFR-Portability, FR-13; ADR-0005) — `render.yaml`, Vercel settings for `apps/web`, `deploy.yml` (gate: nutrition `values_source` must not say "transcribed"; migrations, deploy hook, smoke `/health/ready`; skips with a notice while secrets are missing), `ops-smoke.yml` scheduled check, `docs/runbooks/deploy.md` (owner steps for Mac and iPhone). backend-engineer · M · after S0, S6
- [ ] **S9 EXIT e2e and reviews** — `gym-operations.spec.ts` EXIT: platform admin seeds the demo gym and its admin → two members join by code → admin sees them, assigns trainer A to member 1, pauses member 2, audit trail lists every action → trainer A sees only member 1, opens plan and progress, changes the plan (new version, audited) → member 1 sees "changed by your trainer", asks for review → trainer A resolves it → trainer B sees nothing and gets 404 → member 2 sees nothing of member 1. Milestone code review and security audit. test-engineer · M · last
- [ ] **S10 curl tracking retry with the full pose model** (FR-05, ADR-0015 follow-up, ADR-0010) — timeboxed: re-run the curl gate on branch `feat/fr-05-curl-analyzer` with `pose_landmarker_full`; ship only if counting P and R ≥ 0.95 and refusal ≥ 0.8, and only behind a phone benchmark (owner). vision-engineer · M · independent

Out of scope for M5: per-gym exercise approval and coaching policies (FR-11, P1), FR-12 notifications, payments and bookings (P2), Sentry and Langfuse accounts (optional, ADR-0005).

## Open decisions

- Trainer changes apply at once (ADR-0016 §4); confirm-first is one flag if the owner prefers it

## Session log (newest first, 1 line each)

- 2026-12-14 — M5 planned (S0–S10), ADR-0016 (gym access model), ADR-0005 accepted (Render + Vercel).

- 2026-12-14 — M4 done (#75–#92): nutrition, plan changes, progress + adjustments, coaching assistant, push-up analyzer, live tracking by exercise, EXIT e2e; curl tracking deferred to M5 (ADR-0015); milestone reviews fixed; main protected. Blocked on owner: Groq ZDR + live evals, FDC spot-check.

- 2026-12-11 — M4 planned (S0–S9); S0 spike first because capture must run in CI from cloud sessions.

- 2026-11-03 — M3 done (#43–#70): plans via Groq (ADR-0006 accepted), sessions + outbox + consent (ADR-0011), cue engine + live cues, runner + summary, eval suite, EXIT e2e; milestone reviews fixed; hosted DB at 0007.
- 2026-10-28 — M1 planned and done (#26–#32): generated avatar (ADR-0009), contract timeline, viewer + library, exit e2e; reviews fixed; racy M0 cross-member e2e fixed.
- 2026-10-28 — M0 merged (#15–#24), hosted migrations applied, spike test user removed.
- 2026-10-28 — M0 S2–S8: DB+RLS, JWKS auth, profiles API, logging, web auth, shell/onboarding/profile; reviews fixed.

- 2026-10-27 — Scaffold + Claude Code setup created.

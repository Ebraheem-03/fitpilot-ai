# Progress

Current milestone: **M5 — Gym operations + hardening**: built and merged (#94–#106); the admin and trainer parts of the exit are proven by the EXIT e2e. **Not done until deployed**: going live needs the owner's Render and Vercel accounts (`docs/runbooks/deploy.md`).
Next up: (1) owner creates Render and Vercel accounts, adds the GitHub secrets `HOSTED_DATABASE_URL` (in the `production` environment) and `RENDER_DEPLOY_HOOK_URL` and the variables `RENDER_API_URL` and `WEB_URL` and runs Actions › Deploy; the run applies migrations 0008–0012 to the hosted DB; (2) green `deploy.yml` and `ops-smoke.yml` runs against the live URLs close M5; (3) then the MVP release checklist (blueprint §16). Your actions also: Groq **Zero Data Retention** then the live evals (`make eval-ai`, `make eval-ai-nutrition`, `make eval-ai-assistant`); verify `data/nutrition/ingredients.json` against USDA FDC (the deploy gate refuses "transcribed" unless you override it knowingly); `make bench-phone` for lite **and full** model (curl tracking waits on it, ADR-0015); squat recordings for cue calibration.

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

Squat and push-up tracked live, curl as 3D demo with manual sets (ADR-0015); nutrition (ADR-0013), plan versions and controlled changes, progress and rule-based adjustments, coaching assistant (ADR-0014); `workout-journey.spec.ts` M4 EXIT (#89); reviews fixed (#90–#92); #75–#93. Accepted limitations still open: push-up cues uncalibrated and tuned in-sample; nutrition values transcribed (owner to verify); some coach and nutrition status codes hint at the outcome; message limiter, replay cache and budget per process; weekly windows UTC. M4 deferrals handled in M5 except: contact-sheet destination in a private repo (`SHEETS_REPO`), GitHub Support garbage-collecting the deleted `fixtures/*` commits.

### M5 — Gym operations + hardening (wk 11–12)

**Exit (§11, verbatim):** "an administrator can manage the demo gym, a trainer can review assigned members, and the core system is deployed with observable operational behavior."

Already there (checked in code, 2026-12-14): roles enum and `require_role` (ADR-0007), `gyms` and `gym_memberships` tables only (no assignments, audit or escalations), `/app/trainer` and `/app/admin` are placeholders, a Dockerfile that can't see `data/`, `/health` only, plan `needs_review` status with no human queue, chat purge code not scheduled. Access model: **ADR-0016**. Hosting: **ADR-0005 accepted** (Render free for the API, Vercel Hobby for web).

Riskiest unknown: whether the API runs as a production container at all (the image doesn't contain `data/exercise-catalog` or `data/nutrition`, and nothing has ever booted it). S0 answers it first, in CI.

- [x] **S0 spike: production container in CI** (NFR-Portability, FR-13) — Docker build from the repo root with catalogue and nutrition data, `alembic upgrade head` on an empty Postgres, boot, `/health` and new `/health/ready` (DB reachable, migrations at head) pass; CI job `container-smoke`. backend-engineer · S
- [x] **S1 gym data model and access** (FR-11, FR-01; ADR-0016) — migration 0011 (`trainer_assignments`, append-only `audit_events`, `escalations`, `gyms.join_code`, membership `display_name` and `sharing_consented_at`, `plan_source.trainer`); `services/gym_operations/access.py` (scope checks, 404 on no access); audit writer; zod contracts plus parity; demo gym seed script. Tests: scope matrix (member, unrelated trainer, other gym's admin all 404), audit rows append-only, migration up and down. backend-engineer · M · after S0
- [x] **S2 admin API** (FR-11) — join and leave a gym by code with sharing consent; admin: members with status and engagement (sessions last 30 days, last workout), set membership status, assign and unassign trainers, make a member a trainer, rotate the join code, read the audit trail; `GET /admin/analytics` (gym aggregates). Every action audited. Tests: each action works for its gym's admin and 404s for another gym's admin, a trainer and a member. backend-engineer · M · after S1
- [x] **S3 trainer API** (FR-11, FR-10, FR-02) — `GET /trainer/members`, member detail (plan versions, workout summaries, progress), trainer plan change (`source=trainer`, `apply=True`, reason, audit). Tests: assigned trainer reads and changes, the change is a new version with an audit row, unrelated trainer 404, consent withdrawn (member left) 404, no nutrition or chat fields in responses. backend-engineer · M · after S1
- [x] **S4 escalations** (FR-11, FR-06, FR-02) — raised by a gym member's `needs_review` plan, by the member ("ask my trainer") and by the trainer; trainer queue, acknowledge, resolve; notes never logged, removed with the membership. Tests: each source creates one escalation, only the assigned trainer sees it, idempotent member request, resolve audited. backend-engineer · M · after S3
- [x] **S5 web: admin, trainer and member screens** (FR-11) — `/app/admin` (members table, status, trainer assignment, make trainer, join code, audit trail, analytics), `/app/trainer` (assigned members, member detail with plan, sessions and progress, change plan, escalation queue), member side (join a gym, see your trainer, "changed by your trainer" note, ask my trainer, leave the gym); role-aware nav, Nutrition and Progress added to the nav. Component tests, axe, keyboard, phone width. test-engineer · L · after S2–S4
- [x] **S6 operational visibility** (FR-13) — rolling in-process counters: requests and errors per route with p50/p95 latency, LLM calls, failures, tokens and estimated cost per feature, tracking reliability from saved sessions; `GET /admin/system-health` for platform admins (no member data); `/app/admin/system` page. Tests: counters, privacy (no ids or text), role gate. backend-engineer · M · after S0
- [x] **S7 hardening and M4 deferrals** (FR-01, FR-08, FR-09, NFR-Security) — account export (`GET /users/me/export`) and deletion (`DELETE /users/me`, our rows, tombstone so provisioning never resurrects the user); 90-day chat purge run at API start and daily; delete path for saved nutrition allergies; `ci.yml` actions pinned by SHA; dependency audit job (pnpm and pip-audit); Next.js upgrade past the 16.4.3 advisory. backend-engineer · M · after S1
- [x] **S8 deployment pipeline** (NFR-Portability, FR-13; ADR-0005) — `render.yaml`, Vercel settings for `apps/web`, `deploy.yml` (gate: nutrition `values_source` must not say "transcribed"; migrations, deploy hook, smoke `/health/ready`; skips with a notice while secrets are missing), `ops-smoke.yml` scheduled check, `docs/runbooks/deploy.md` (owner steps for Mac and iPhone). backend-engineer · M · after S0, S6
- [x] **S9 EXIT e2e and reviews** — `gym-operations.spec.ts` EXIT: platform admin seeds the demo gym and its admin → two members join by code → admin sees them, assigns trainer A to member 1, pauses member 2, audit trail lists every action → trainer A sees only member 1, opens plan and progress, changes the plan (new version, audited) → member 1 sees "changed by your trainer", asks for review → trainer A resolves it → trainer B sees nothing and gets 404 → member 2 sees nothing of member 1. Milestone code review and security audit. test-engineer · M · last
- [x] **S10 curl tracking retry with the full pose model** (FR-05, ADR-0015 follow-up, ADR-0010) — timeboxed: re-run the curl gate on branch `feat/fr-05-curl-analyzer` with `pose_landmarker_full`; ship only if counting P and R ≥ 0.95 and refusal ≥ 0.8, and only behind a phone benchmark (owner). vision-engineer · M · independent

**Done (2026-12-14):** S0 #95 (image builds from the repo root with its data, non-root, `/health/ready`, CI `container-smoke`) · S1 #96 (migration 0011, `access.py`, append-only audit with DB triggers) · S2–S4 #99 (join by code with sharing consent, admin API and audit trail, analytics, trainer API with audited plan changes, escalations; #100 folded in) · S5 #103 (admin, trainer and member screens, role nav with Nutrition and Progress) · S6 #98 (`/admin/system-health`, route and LLM counters, tracking reliability) · S7 #101 (export, deletion with tombstones and migration 0012, chat purge scheduled, nutrition delete, actions pinned by SHA, dependency audit, Next 16.4.6) · S8 #104 (`render.yaml`, `deploy.yml`, `ops-smoke.yml`, `hosted-admin.yml`, runbook) · S10 #97 (curl analyzer v1 passes the gate only on the **full** model: P 0.99 / R 0.95 (76/80), refusal 22/24, in-sample with no margin; lite R 0.887; curl stays manual until a full-model phone benchmark and held-out recordings, ADR-0015 amendment).
**EXIT proven by** `gym-operations.spec.ts` (#105, CI run 49238336284, 74/74, no retries): platform admin creates the demo gym and appoints its admin → trainers and members join by code with consent → admin assigns trainer A, pauses member 2, audit trail lists every action → trainer A sees only member 1, changes the plan (new version, audited) → member 1 sees "Changed by your trainer", asks for review → trainer A resolves it from the keyboard at phone width → trainer B and member 2 get 404; axe on every new page; `system-health.spec.ts`. Reviews: code review and security audit found no Blockers; all Majors and Minors fixed in #106 (hosted seed can't add members or consent, privacy counts flushed off-request, trainer queue shows open items first, trainer sees no member notes, export holds no other person's id, separate trainer change cap, pipefail, DB secret in the `production` environment).
**Open for the exit:** the deploy itself (owner accounts). Accepted limitations: counters are per process and reset on restart; Render free sleeps after 15 min (about 1 min cold start); the Python base image is pinned by tag, not digest (Docker Hub unreachable from the build session); analytics of a very small gym can reveal one person's numbers; the trainer's change applies at once (ADR-0016 §4).

Out of scope for M5: per-gym exercise approval and coaching policies (FR-11, P1), FR-12 notifications, payments and bookings (P2), Sentry and Langfuse accounts (optional, ADR-0005).

## Open decisions

- Trainer changes apply at once (ADR-0016 §4); confirm-first is one flag if the owner prefers it

## Session log (newest first, 1 line each)

- 2026-12-14 — M5 built and merged (#94–#106): gym ops, trainer and admin screens, escalations, system health, export and deletion, deploy pipeline, curl full-model gate; EXIT e2e green; reviews fixed. Blocked on owner: Render and Vercel accounts to deploy, FDC spot-check, phone benchmark.

- 2026-12-14 — M4 done (#75–#92): nutrition, plan changes, progress + adjustments, coaching assistant, push-up analyzer, live tracking by exercise, EXIT e2e; curl tracking deferred to M5 (ADR-0015); milestone reviews fixed; main protected. Blocked on owner: Groq ZDR + live evals, FDC spot-check.

- 2026-12-11 — M4 planned (S0–S9); S0 spike first because capture must run in CI from cloud sessions.

- 2026-11-03 — M3 done (#43–#70): plans via Groq (ADR-0006 accepted), sessions + outbox + consent (ADR-0011), cue engine + live cues, runner + summary, eval suite, EXIT e2e; milestone reviews fixed; hosted DB at 0007.
- 2026-10-28 — M1 planned and done (#26–#32): generated avatar (ADR-0009), contract timeline, viewer + library, exit e2e; reviews fixed; racy M0 cross-member e2e fixed.
- 2026-10-28 — M0 merged (#15–#24), hosted migrations applied, spike test user removed.
- 2026-10-28 — M0 S2–S8: DB+RLS, JWKS auth, profiles API, logging, web auth, shell/onboarding/profile; reviews fixed.

- 2026-10-27 — Scaffold + Claude Code setup created.

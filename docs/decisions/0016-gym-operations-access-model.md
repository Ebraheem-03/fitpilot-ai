# ADR-0016: Gym operations: who sees which member, and what is recorded

- **Status:** accepted (2026-12-14, decided by Claude during the M5 one-shot under the owner's delegation; owner to confirm at review)
- **Date:** 2026-12-14
- **Requirements:** FR-11 (trainer and admin dashboard, audit trail), FR-01 (members can't see each other; deletion), FR-06 (human escalation path), principle 4 (human oversight), principle 5 (privacy)
- **Builds on:** ADR-0007 (roles in `users`, scope from `gym_memberships` / `trainer_assignments`, no names or emails in our DB), ADR-0004 amendment (plan versions and `propose_modification`), ADR-0011 and ADR-0014 (consent)

## Context

M5's exit needs "an administrator can manage the demo gym, a trainer can review assigned members". Today a gym has members (`gym_memberships`) and nothing else: no trainer assignments, no audit trail, no escalations, and no way for an admin to recognise a member, because ADR-0007 keeps names and emails out of our database. A trainer reading a member's plan and progress is a new flow of personal data to another person, so it needs a clear basis that the member can see and end.

## Options considered

| Question                     | Option                                                                                                 | Pros                                                                        | Cons                                                                   |
| ---------------------------- | ------------------------------------------------------------------------------------------------------ | --------------------------------------------------------------------------- | ---------------------------------------------------------------------- |
| How a member joins a gym     | Admin adds by email                                                                                    | Familiar                                                                    | Needs emails in our DB or a Supabase admin lookup; member never agrees |
|                              | **Member enters the gym's join code** (chosen)                                                         | Member acts and agrees; no email needed; code can rotate                    | One more step for the member                                           |
| How the gym recognises them  | Copy the auth email/name                                                                               | No input                                                                    | Breaks ADR-0007 data minimisation                                      |
|                              | **Member picks a display name shown to that gym** (chosen)                                             | Member controls it; per gym; deletable with the membership                  | Can be anything (admins see what the member typed)                     |
| What a trainer may see       | Everything the member has                                                                              | Simple                                                                      | Nutrition preferences, allergies and chats are health-adjacent         |
|                              | **Plan (all versions), workout summaries and progress only** (chosen)                                  | Enough to review and adjust training                                        | Trainer can't see nutrition or chats (by design)                       |
| How a trainer changes a plan | Proposal the member must confirm (like rules and the assistant)                                        | Member always in control                                                    | Principle 4 says trainers can _override_; a review that waits is weak  |
|                              | **Trainer change applies at once as a new version, with a reason, an audit event and a note** (chosen) | Human oversight that works; full history kept; member sees who changed what | Member can't veto, only ask for another review or leave the gym        |
| Who manages a gym            | Any `gym_admin` everywhere                                                                             | Simple                                                                      | Breaks tenant scoping                                                  |
|                              | **`gym_admin` acts only in gyms where they hold an active membership** (chosen)                        | Tenant-scoped like everything else                                          | A platform admin seeds the first gym admin                             |

## Decision

1. **Joining.** A gym has a `join_code` (rotatable by its admin). A member joins with the code and a `display_name` (1–40 characters) and ticks an agreement that the gym's trainers can see their plan, workout summaries and progress. The membership row records `display_name` and `sharing_consented_at`. Leaving the gym deletes the membership and ends any trainer assignment; the trainer loses access at once.
2. **Roles and scope.** `users.role` stays the authority (ADR-0007). A `trainer` or `gym_admin` acts only inside gyms where they hold an `active` membership. A trainer reads a member only through an **active** `trainer_assignments` row in the same gym, while the member's membership is `active` and has `sharing_consented_at`. Anything else answers **404**, not 403, so a trainer can't probe who exists. Platform admins manage gyms and gym admins, and read system health; they get no member data through these endpoints.
3. **What a trainer sees.** Plan versions (with source and reason), workout session summaries and the progress view. Never nutrition preferences, allergies, meal plans, chats or consent records.
4. **Trainer plan changes.** A trainer change goes through `propose_modification` with `source=trainer` and `apply=True` (allowed only for this source and the member's own edits), so it is validated like every other change and saved as a new version with the trainer's reason. It supersedes the active version and writes an audit event. The member's plan page says the plan was changed by their trainer and shows the reason.
5. **Escalations.** One table for human review: raised by the system when a gym member's plan lands in `needs_review` (issue codes only), by the member ("ask my trainer", a fixed reason and an optional note of up to 280 characters), or by the trainer. Assigned trainers see and resolve them (resolution code and an optional note). Escalation notes are never logged and are deleted with the membership. The member's account export (`GET /users/me/export`) is their full record under the right of access, so it keeps the member's own notes, the trainer's resolution notes and the notes on escalations a trainer raised about them, but no other person's identifier (no `resolved_by`; M5 review, 2026-12-14).
6. **Audit trail.** `audit_events` is append-only (no UPDATE or DELETE grant for the app role; the API has no endpoint to change it). Each row: actor id, actor role, action, target type and id, gym id, a small metadata object of ids and codes, time. No display names, notes or reasons in metadata. Gym admins read their gym's events; members' own data deletion removes their display name from memberships, but audit rows keep only ids.
7. **Out of scope for M5:** per-gym exercise approval and coaching policies (FR-11 bullet, P1), payments, bookings and notifications (FR-12, P2).

## Consequences

- Migration 0011 adds `trainer_assignments`, `audit_events`, `escalations`, `gyms.join_code`, `gym_memberships.display_name` and `sharing_consented_at`, and the `trainer` value of `plan_source`.
- Every new endpoint ships a test proving an unrelated trainer, another gym's admin and a member get 404.
- A member can't veto a trainer change; they can ask for another review or leave the gym. The owner may prefer confirm-first; changing that is one flag in `propose_modification`.

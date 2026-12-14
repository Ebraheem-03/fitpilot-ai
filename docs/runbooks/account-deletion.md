# Runbook: account deletion (FR-01, M5 S7)

A member deletes their account from **Profile → Delete my account** (typing `DELETE`), which calls
`DELETE /api/v1/users/me`. In one transaction the API:

1. writes an `account.deleted` audit event (actor and target = the member's id, no other data);
2. records a tombstone (`account_tombstones.sub_hash = sha256(sub)`), so a token for that account
   is never provisioned again: every request with it gets **403 `account_deleted`**;
3. deletes the `users` row; everything we hold for the member cascades from it (profile, consents,
   plans, sessions and events, performance records, nutrition preferences and meal plans, chats,
   gym memberships, trainer assignments, escalations and their notes).

Audit events stay, with ids only (ADR-0016 §6). The web then signs the member out.

## Before deleting: the export

**Profile → Download my data** (`GET /api/v1/users/me/export`) gives the member everything we hold
about them as one JSON file. The export is the member's full record under the right of access, so
it keeps the member's own notes, the trainer's resolution notes and the notes on escalations a
trainer raised about them, but no other person's identifier (no trainer ids, no `resolved_by`;
ADR-0016 §5).

## What the owner still has to do: remove the Supabase Auth user

The API holds **no Supabase service-role key** (by design: it only verifies tokens against the
project's JWKS, ADR-0003), so it cannot delete the sign-in identity (email, password hash) that
Supabase Auth keeps. Until you remove it the person can still sign in to Supabase, but our API
refuses them with `account_deleted`, and nothing of theirs is left in our tables.

Do this within 30 days of a deletion (GDPR Art. 12(3) and 17):

1. Find the ids of deleted accounts (SQL editor in the Supabase dashboard, or `psql`):

   ```sql
   SELECT actor_id, created_at FROM audit_events
   WHERE action = 'account.deleted' ORDER BY created_at DESC;
   ```

2. **On a Mac:** open <https://supabase.com/dashboard> in Safari or Chrome → your FitPilot project
   → **Authentication → Users** → paste the `actor_id` into the search box → open the user → **⋯ →
   Delete user** → confirm.
3. **On an iPhone:** open the same URL in Safari (the dashboard works on a phone; turn the phone
   sideways for the users table) → project → **Authentication → Users** → search the id → tap the
   user → **Delete user** → confirm.
4. Check: the search for that id finds nothing.

If one day the API should do this itself, add a `SUPABASE_SERVICE_ROLE_KEY` setting (a
`SecretStr`, only on the API host) and call the Auth admin API
(`DELETE /auth/v1/admin/users/{id}`) after the commit; that is a new secret with full project
access, so it needs an ADR first.

## Restoring an account

There is none: the rows are gone. If someone deleted their account by mistake, they can't sign up
again with the same Supabase user (the tombstone refuses it); once the Auth user is removed
(above) they can sign up afresh and get a new id.

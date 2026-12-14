import { execFileSync } from "node:child_process";
import { join } from "node:path";
import { expect, type APIRequestContext, type Page } from "@playwright/test";
import { signUp, type Credentials } from "./helpers";

/** The API the e2e web server talks to (playwright.config.ts `API_PORT`). */
export const API = "http://localhost:8100/api/v1";
const API_DIR = join(__dirname, "../../../../services/api");

export type Account = Credentials & { userId: string; token: string };

/**
 * Sign up through the UI, then sign the same user in against the local Supabase Auth REST API to
 * learn their user id and get a bearer token for API-level denial checks. The first API call
 * (`/users/me`) also provisions the user in our database, as the app does on first visit.
 */
export async function signUpAccount(page: Page, request: APIRequestContext): Promise<Account> {
  const creds = await signUp(page);
  const url = process.env.NEXT_PUBLIC_SUPABASE_URL;
  const key = process.env.NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY;
  expect(url && key, "scripts/e2e.sh exports the local Supabase URL and key").toBeTruthy();
  const res = await request.post(`${url}/auth/v1/token?grant_type=password`, {
    headers: { apikey: key! },
    data: creds,
  });
  expect(res.status(), "Supabase password sign-in for an API token").toBe(200);
  const body = (await res.json()) as { access_token: string; user: { id: string } };
  const account = { ...creds, userId: body.user.id, token: body.access_token };
  const me = await apiGet(request, account, "/users/me");
  expect(me.status(), "GET /users/me provisions the user").toBe(200);
  return account;
}

export function apiGet(request: APIRequestContext, who: Account, path: string) {
  return request.get(`${API}${path}`, { headers: { Authorization: `Bearer ${who.token}` } });
}

/**
 * Platform admin has no UI by design (ADR-0007): the owner runs the grant script against the
 * database. The e2e runs the same script against the local stack (FITPILOT_ENV=local, DATABASE_URL
 * from scripts/e2e.sh).
 */
export function grantPlatformAdmin(userId: string) {
  const out = execFileSync(
    "uv",
    ["run", "python", "-m", "app.scripts.grant_platform_admin", "--user", userId],
    { cwd: API_DIR, encoding: "utf8", env: process.env },
  );
  expect(out, "grant_platform_admin output").toContain("platform admin granted");
}

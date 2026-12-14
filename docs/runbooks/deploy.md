# Deploying FitPilot (Render + Vercel + Supabase)

How the live demo is hosted (ADR-0005): the **API** runs on a free **Render** web service (Docker, Frankfurt), the **web app** on **Vercel Hobby**, and the database and sign-in on the hosted **Supabase** project. GitHub Actions moves code there:

| Workflow                            | When                                  | What it does                                                                                                                                                       |
| ----------------------------------- | ------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| `Deploy` (`deploy.yml`)             | after CI passes on `main`, or by hand | nutrition check → `alembic upgrade head` on the hosted DB → Render deploy of that exact commit → waits until it is live and `/health/ready` → checks the catalogue |
| `Ops smoke` (`ops-smoke.yml`)       | every 6 hours, or by hand             | API `/health/ready` is 200, the web home page is 200, `/dev/pose-bench` is 404                                                                                     |
| `Hosted admin` (`hosted-admin.yml`) | by hand                               | make an account platform admin, or create the demo gym                                                                                                             |

Until the secrets below exist, `Deploy` and `Ops smoke` finish green with a note saying they skipped. Vercel deploys the web app by itself on every push to `main` (its own GitHub connection).

Everything below is done in a browser on your **MacBook**. It takes about 45 minutes. At the end there is a list of what you can check from your **iPhone**. Facts about the hosts were checked against their docs on 2026-12-14; anything marked _(not verified)_ couldn't be.

## 0. Before you start

- **Nutrition values.** `data/nutrition/ingredients.json` still says its values were _transcribed_, not checked against USDA FoodData Central. `Deploy` refuses to run while it says that. Either check them first (`data/nutrition/README.md` says how) and merge the fix, or tick **allow_unverified_nutrition** each time you run `Deploy` by hand. The override is written into the run's summary. Automatic deploys after CI never override it.
- **Groq key.** Sign in at <https://console.groq.com>, open **API Keys**, create one (starts with `gsk_`). Turn on Zero Data Retention in the Groq console first (ADR-0006).
- Pick your two names now, you'll type them before they exist:
  - Render service: `fitpilot-api` → its address will be `https://fitpilot-api.onrender.com` if that name is free (Render shows the real one after creation).
  - Vercel project: e.g. `fitpilot-ai` → `https://fitpilot-ai.vercel.app` if free.

## 1. Collect the Supabase values

Open <https://supabase.com/dashboard>, pick the FitPilot project (ref `jpotdwvedljsablnzlot`, region eu-west-1).

| Value                             | Where                                                                                                                                 | Looks like                                                                                                |
| --------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------- | --------------------------------------------------------------------------------------------------------- |
| Project URL                       | **Connect** button (top of the project page), or **Settings > API Keys**                                                              | `https://jpotdwvedljsablnzlot.supabase.co`                                                                |
| Publishable key                   | **Settings > API Keys** (`sb_publishable_…`; not the secret key, not the legacy anon key)                                             | `sb_publishable_…`                                                                                        |
| Database URL (**session pooler**) | **Connect** > connection string > method **Session pooler** (port **5432**). Put your database password in place of `[YOUR-PASSWORD]` | `postgresql://postgres.jpotdwvedljsablnzlot:<password>@aws-0-eu-west-1.pooler.supabase.com:5432/postgres` |

Use the **session pooler**, not "Direct connection" (IPv6 only on free projects; Render and GitHub runners have no outbound IPv6) and not the transaction pooler on port 6543 (it doesn't support the prepared statements our database driver uses). Forgot the password? **Reset database password** is in the same Connect dialog. If the password has characters like `@ : / ? #`, reset it to letters and digits only, so the URL stays valid.

For the API, write the same URL a second time with `+psycopg` after `postgresql`:

```
postgresql+psycopg://postgres.jpotdwvedljsablnzlot:<password>@aws-0-eu-west-1.pooler.supabase.com:5432/postgres
```

## 2. Prepare the database from GitHub

1. GitHub repo > **Settings > Environments**: open **production** (or **New environment**, name `production`) > **Environment secrets > Add environment secret**:
   `HOSTED_DATABASE_URL` = the session pooler URL (either form; the workflow adds `+psycopg`).
   It must be an **environment** secret, not a repository secret: only the jobs that run in the `production` environment (`Deploy`'s preflight, migrate and deploy jobs, and `Hosted admin`) can read it, so no other workflow or job, such as CI on a pull request, ever sees the database password. Leave the environment without required reviewers, or every automatic deploy waits for your approval.
2. **Actions > Deploy > Run workflow**, branch `main`, tick **allow_unverified_nutrition** only if you haven't verified the values, **Run workflow**.
3. Open the run. `migrate` prints `revision before` and `revision after` (it never prints the URL). The summary says the Render deploy was skipped: expected, Render doesn't exist yet.

Doing this first means the API's very first start on Render already meets a database at the right version, so its health check passes.

## 3. Render (the API)

1. <https://render.com> > **Get Started** > **GitHub**. Allow Render access to `Ebraheem-03/fitpilot-ai` (only that repo is enough). No card is needed for the free plan.
2. Dashboard > **New** > **Blueprint**. Pick the repo, branch `main`. Render reads `render.yaml` and shows one web service, `fitpilot-api` (free, Frankfurt, Docker).
3. It asks for four values (the `sync: false` ones):

   | Key            | Value                                                                                  |
   | -------------- | -------------------------------------------------------------------------------------- |
   | `DATABASE_URL` | the **`postgresql+psycopg://…`** session pooler URL from step 1                        |
   | `SUPABASE_URL` | the Project URL, `https://jpotdwvedljsablnzlot.supabase.co`                            |
   | `CORS_ORIGINS` | your planned Vercel address, e.g. `https://fitpilot-ai.vercel.app` (no trailing slash) |
   | `GROQ_API_KEY` | the `gsk_…` key                                                                        |

4. **Apply** (or **Deploy Blueprint**). The first build takes several minutes. When it says **Live**, copy the service address at the top (e.g. `https://fitpilot-api.onrender.com`) and open `<address>/health/ready` in a new tab: it should show `{"status":"ready","migrations":"head"}`.
5. Service > **Settings** > **Deploy Hook**: copy the URL. It is a secret (anyone with it can redeploy); if it ever leaks, click **Regenerate hook** there and update the GitHub secret.

Automatic deploys are off on purpose (`autoDeployTrigger: off` in `render.yaml`): the `Deploy` workflow deploys only after CI is green and the database is migrated.

## 4. Vercel (the web app)

1. <https://vercel.com/signup> > **Hobby** > **Continue with GitHub**. Allow access to the repo.
2. **Add New… > Project** > **Import** next to `fitpilot-ai`.
3. **Root Directory** > **Edit** > `apps/web`. Framework Preset should say **Next.js** by itself. Leave Build and Install commands at their defaults (Vercel detects pnpm from the lockfile at the repo root; the app also needs files outside `apps/web`, which new projects include by default: "Include files outside the root directory in the Build Step").
4. **Environment Variables** (all environments):

   | Name                                   | Value                                                                                          |
   | -------------------------------------- | ---------------------------------------------------------------------------------------------- |
   | `NEXT_PUBLIC_SUPABASE_URL`             | the Project URL                                                                                |
   | `NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY` | the `sb_publishable_…` key                                                                     |
   | `API_BASE_URL`                         | the Render address, e.g. `https://fitpilot-api.onrender.com` (no `/api/v1`, no trailing slash) |

   Do **not** add `NEXT_PUBLIC_DEV_TOOLS`: without it, every `/dev` page answers 404 in production (`apps/web/src/app/dev/layout.tsx`, tested in `layout.test.tsx`; `Ops smoke` checks it on the live site). Never put the database URL or Groq key into Vercel: the web app talks only to Supabase (public key) and to the API.

5. **Deploy**. When it's done, note the production address (**Domains** on the project page).
6. After the project exists: **Settings > Build and Deployment > Node.js Version** → **22.x** (what CI uses; Vercel's default is newer).
7. If the address differs from what you typed into `CORS_ORIGINS`, fix it in Render: service > **Environment** > edit `CORS_ORIGINS` > **Save, rebuild and deploy**.

## 5. Supabase sign-in addresses

Supabase dashboard > **Authentication > URL Configuration**:

- **Site URL**: your Vercel address, e.g. `https://fitpilot-ai.vercel.app`. Confirmation and password-reset emails link here.
- **Redirect URLs** > **Add URL**: `https://fitpilot-ai.vercel.app/**`. Keep `http://localhost:3000/**` if you still sign in to the hosted project from local dev.

Email confirmation is off in the local stack but may be on in the hosted project (**Authentication > Sign In / Providers > Email**) _(not verified for this project)_. If it's on, new accounts must click the email link before signing in.

## 6. The remaining GitHub secrets

Repo > **Settings > Secrets and variables > Actions** (repository secrets; they may also live in the `production` environment):

| Secret                   | Value                                                        |
| ------------------------ | ------------------------------------------------------------ |
| `HOSTED_DATABASE_URL`    | (done in step 2, as a `production` **environment** secret)   |
| `RENDER_DEPLOY_HOOK_URL` | the deploy hook from step 3.5                                |
| `RENDER_API_URL`         | the Render address, e.g. `https://fitpilot-api.onrender.com` |
| `WEB_URL`                | the Vercel address                                           |

## 7. First full deploy

**Actions > Deploy > Run workflow** on `main` (tick **allow_unverified_nutrition** if the values are still unverified). It takes 5–15 minutes: Render builds the image, then the job waits until `/health` reports that commit (Render sets `RENDER_GIT_COMMIT`; the API returns it as `release`) and `/health/ready` is 200. From then on every green CI run on `main` deploys by itself, as long as the nutrition values are verified.

If the wait times out but Render shows the deploy as **Live**, open `<render address>/health`: if `release` is `null`, Render didn't pass the commit to the container _(Render documents it for all runtimes; not yet seen on this service)_. Tell Claude; the check can fall back to readiness only.

## 8. Check it works

On the Mac:

1. `<render address>/health/ready` → `{"status":"ready","migrations":"head"}`.
2. Vercel address → home page loads. **Sign up** with a new email, finish onboarding, open an exercise demo, generate a plan.
3. `<vercel address>/dev/pose-bench` → 404 page.
4. **Actions > Ops smoke > Run workflow** → green.

On the iPhone (Safari):

- Open the Vercel address, sign in, open an exercise, start a workout: the camera works because Vercel serves HTTPS.
- Open `<render address>/health/ready` to see the API is up (the first visit after 15 idle minutes takes about a minute, see below).
- GitHub app > the repo > **Actions** shows the latest `Deploy` and `Ops smoke` runs. You can also start `Deploy` and `Hosted admin` there with **Run workflow** _(GitHub mobile's workflow-dispatch button: not verified)_; the GitHub website in Safari works for certain.

## 9. Make yourself platform admin and create the demo gym

A platform admin manages gyms and their admins and sees **System health** (`/app/admin/system`), but never member data (ADR-0016). Roles are changed by audited scripts, never by editing rows in the Supabase dashboard.

1. Sign in to the deployed app once with the account that should be platform admin.
2. Supabase dashboard > **Authentication > Users**: copy that account's **UID**.
3. **Actions > Hosted admin > Run workflow**: task `grant_platform_admin`, `user_id` = the UID. Summary: `platform admin granted`.
4. Reload the app: **System health** is reachable.

Demo gym: the platform admin can't also be the gym's admin (the seed never demotes a platform admin), so use a second account (a second email address).

1. Sign in once with each staff demo account (gym admin, optional trainers); copy their UIDs. Each must be a plain member that belongs to no other gym: the seed refuses anyone already in another gym, and anyone whose role isn't `member` unless the seed itself gave them that role in the demo gym before.
2. **Hosted admin > Run workflow**: task `seed_demo_gym`, `user_id` = the gym admin's UID, `trainer_ids` = UIDs separated by spaces. Running it again changes nothing.
3. **Members join by code.** The seed takes no members on the hosted database (`--member` is refused there): each demo member signs in, opens **Gym** in the app and joins with the gym's join code, which is also where they agree to share their training with the gym's trainers. The seed never gives that consent for anyone. Then the gym admin assigns them to a trainer in `/app/admin`.
4. The join code is **not** printed in the Actions log, because this repo is public and so are its logs. The gym admin reads it in the app's admin screen. If you need it before that screen exists, run the same script from the Mac terminal instead:

   ```bash
   cd services/api
   DATABASE_URL='postgresql+psycopg://…session pooler…' \
     uv run python -m app.scripts.seed_demo_gym --admin <uid> --allow-hosted
   ```

   (Same for `app.scripts.grant_platform_admin --user <uid> --allow-hosted`.)

## Cold starts

The free Render service sleeps after 15 minutes without requests and takes about a minute to wake. The first page that calls the API after a quiet spell is slow, which is acceptable for a portfolio demo (ADR-0005). `Ops smoke` wakes it four times a day and waits up to 4 minutes. Free instance hours: 750 a month per workspace; sleeping time doesn't count.

## Rollback

- **API, no database change involved**: Render service > **Deploys** > a previous successful deploy > **Rollback** > **Rollback to this deploy**. Render then turns automatic deploys off, which they already are here.
- **API across a migration**: the older code would see a database newer than its own head, report `migrations_not_at_head` and never pass the health check, so a plain rollback fails safe. Either fix forward (revert the PR on `main`; CI and `Deploy` ship it), or first downgrade the database from the Mac (`cd services/api && DATABASE_URL='…' uv run alembic downgrade <revision>`; every migration is reversible, but a downgrade can drop data, so prefer fixing forward).
- **Web**: Vercel project > **Deployments** > a previous production deployment > **⋯** > **Promote to Production** / **Instant Rollback** _(button names not verified)_.

## Known gaps

- Vercel deploys the web app on every push to `main` straight away, while the API waits for CI and the migration. A change that needs a new API endpoint can briefly reach the web before the API has it. For such changes, check the `Deploy` run finished before trying the new screen.
- Scheduled workflows stop after 60 days without repository activity (GitHub's rule); a push or a manual run re-enables them.
- Render's free instance can be restarted by Render at any time; logs are in the Render dashboard (**Logs**), JSON, without member data.

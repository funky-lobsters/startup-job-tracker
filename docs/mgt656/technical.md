# Technical challenge

Team funky-lobsters · Staging: https://funky-lobsters-staging.onrender.com · Production: https://funky-lobsters.onrender.com

Items are grouped by the categories in Kyle's requirements. **Our headline items** (the deepest work, each tested, live
on production and built to handle failure) are **7** (the startup scout: AI web search plus outside data on a schedule),
**5** (importing real job boards) together with **4** (structured AI output), and **8** (browser tests and accessibility
checks in CI). Items 1–3 and 6 are supporting delivery and performance work.

## Delivery

### 1. CI: tests and secret scanning on every pull request, merge blocked on failure
- **What:** GitHub Actions runs our Django tests and [Gitleaks](https://github.com/gitleaks/gitleaks) (scans the whole git
  history for leaked API keys or passwords) on every pull request and every push to `main`. Branch protection on `main`
  requires `tests` and `secrets` to pass before a PR can be merged. A third check, `e2e` (item 8), also runs on every pull
  request; it is not a required check yet.
- **Files / PRs:** `.github/workflows/checks.yml`, `.gitleaks.toml`; issue #42, PR #47.
- **See it working:** open any pull request and scroll to the bottom: "Checks / tests", "Checks / secrets" and
  "Checks / e2e" with green ticks. The Merge button stays disabled until `tests` and `secrets` are green.
- **Tested by:** not with unit tests; the workflow proves itself on every PR (all recent runs green).

### 2. CD: staging deploys automatically, production is promoted on purpose
- **What:** two Render services from one `render.yaml` blueprint, each with its own Neon Postgres database. Every merge to
  `main` redeploys staging automatically; production only changes when someone promotes it on purpose, after checking
  staging: either **Manual Deploy** in Render, or the **Deploy production** button in GitHub Actions, which any teammate
  can use without a Render login. That button only deploys from `main`, refuses a commit whose `tests` check didn't pass,
  deploys exactly that commit through Render's deploy hook (kept as a GitHub secret), and waits until production's
  `/health/` reports the new commit. Each start runs migrations and the idempotent seed command.
- **Files / PRs:** `render.yaml`, `.github/workflows/deploy-production.yml`, README "Deploy"; issues #41 and #106, PRs #48, #50 and #107.
- **See it working:** compare the `commit` on staging's and production's `/health/` (item 3): after a merge, staging shows
  the new commit and production keeps the old one until it is promoted.

### 3. Health check: which version is live, and is the database reachable?
- **What:** a public `/health/` page returning JSON like
  `{"status": "ok", "commit": "8610813", "service": "funky-lobsters", "database": "ok", "real_jobs": 283}`
  (`real_jobs`: open jobs from the real job import, item 5, so anyone can check the import worked without logging in).
  `commit` is the short id of the running code (from Render's `RENDER_GIT_COMMIT`; `unknown` locally), `service` is the
  Render service name (`local` locally). If the database can't be reached it answers **503** with `"database": "error"`
  instead of crashing (the app gives up connecting after 10 seconds rather than hanging), and logs only the kind of error
  (never connection details). No login needed, no secrets shown, never cached.
- **Files / PRs:** `core/views.py` (`health`), `config/urls.py`, database `connect_timeout` in `config/settings.py`,
  tests in `core/tests.py`; issue #43, PR #51.
- **See it working:** https://funky-lobsters-staging.onrender.com/health/ and https://funky-lobsters.onrender.com/health/.
  The first visit after a quiet period can take up to a minute (free Render sites sleep).

## AI

### 4. Structured LLM output that drives app behaviour
- **What:** "Recommended for you" sends the user's profile (their one- or two-sentence search plus the preferences they
  picked) and up to 100 best-matching open jobs (picked in `recommendations/candidates.py`) to an LLM through OpenRouter (server-side only)
  and asks for JSON that must follow a schema (`job_id` + one-sentence `reason`). The app checks every answer against the
  database: unknown or duplicate job ids are dropped, at most 5 are kept, and any failure (no key, timeout, bad JSON)
  shows a friendly message instead of an error page.
- **Files / PRs:** `recommendations/ai.py`, `recommendations/candidates.py`, `recommendations/views.py`,
  `templates/recommendations/list.html`, tests in `recommendations/tests.py` (64 tests, OpenRouter always faked);
  issues #29, #32, #91 and #113, PRs #40, #114 and #151.
- **See it working:** log in on staging, describe your search in a sentence on **Profile**, then click **For you**.
  Logged out, For you explains what it does instead of a login wall (#129).

## Backend

### 5. Importing external data: real startup jobs from Greenhouse, Lever and Ashby
- **What:** `python manage.py import_jobs` reads the public job feeds of real startups (8 to start: Ramp, Linear,
  Hex, Watershed, Modal, Mercury, Faire, Outreach) and keeps our job list in sync: new jobs are added, changed ones
  updated (matched by posting link, so no duplicates), and jobs taken down are marked closed and hidden everywhere.
  A keyword classifier keeps only business roles and sorts them into our role types. If one board fails, the others
  still import and the failed company's jobs are left untouched. This answers Kyle's Sprint 1 question: we get the
  fields we need, can tell when a listing goes stale, and send students to the original posting.
- **Files / PRs:** `jobs/job_boards.py`, `jobs/management/commands/import_jobs.py`, `jobs/data/startups.csv`,
  tests in `jobs/test_import_jobs.py` (saved sample feeds, never the real websites); issue #34, PR #66;
  seed runs the import: issue #67, PR #68.
- **Runs by itself:** Render runs `manage.py seed` on every start, and seed now also loads `jobs/data/startups.csv` and
  runs the import (issue #67), so staging picks up new and closed jobs on each deploy or wake-up, and production at its
  next deploy. An import problem is only a warning and never stops the site from starting.
- **See it working:** `real_jobs` on https://funky-lobsters-staging.onrender.com/health/ shows how many imported jobs are open.
  Then log in on staging, open **Jobs**, and filter by Strategy or Product: real roles at real
  startups, each with an **Apply** button that opens the company's own posting.

## Frontend and quality

### 6. Measured performance: Jobs page pagination
- **What:** the Jobs page shows 30 jobs at a time instead of every open job, with before/after timings below.
- **Files / PRs:** `jobs/views.py` (`job_list`), `templates/jobs/job_list.html`, `templates/includes/logo.html`,
  `static/css/prospect.css` (section 18, the pager), tests in `jobs/test_pagination.py`; issue #99, PR #138.
- **See it working:** open https://funky-lobsters-staging.onrender.com/jobs/, scroll to the bottom and click **Next**
  or a page number; pick a filter and see the page links keep it.
- **Problem:** `/jobs/` drew every open job on one page (302 on staging on Dec 7), so each visit built and sent about half a
  megabyte of HTML. The database side was already fine (jobs and companies in one query).
- **What we changed:** the Jobs page shows 30 jobs at a time with numbered pages (Previous · 1 2 3 … 11 · Next; on phones
  "Page 2 of 11"). Search, filters and the For you / All jobs tab are applied to *all* jobs first (For you ranks all of
  them), then the page is cut, so the counts ("302 open roles") still cover every match. The page links keep the search
  and filters, and Save brings you back to the same page and job. The list query also skips each job's long description
  and AI summary, which only the job's own page shows. Logo images keep `loading="lazy"` and now say their size.
- **Measured (logged-out `/jobs/`, time until the first byte of the page arrives):**

  | Where | Before | After |
  |---|---|---|
  | Staging (Render free plan + Neon), Dec 7, 6 warm requests | 1.09–1.31 s, 540 KB HTML (22 KB compressed) | 0.19–0.75 s, 70 KB HTML (Dec 10, 6 warm requests; production 0.19–0.28 s; re-measured Dec 11 from another network: 0.33–0.50 s, ~71 KB) |
  | Laptop, scratch SQLite copy with 330 jobs, median of 15 | 44 ms, 568 KB HTML | 7.5 ms, 64 KB HTML |

  Command used on staging (read-only):
  `curl -s -o /dev/null -w '%{time_starttransfer} %{size_download}\n' https://funky-lobsters-staging.onrender.com/jobs/`
  (run several times, ignoring the first request, which may be waking the site up).
- **Queries:** still 3 for a logged-out visitor and 7 when logged in, whether there are 3 jobs or 90, on any page.
  A test checks this (`jobs/test_pagination.py`, `JobsPageQueryCountTests`).
- **Not done, and why:** caching the logged-out page. After pagination the page is cheap to build. A cached copy is
  shared between visitors, so we'd have to make sure no per-visitor part (one-time messages, anything for a logged-in
  person) could ever end up in it, for a small gain: on Render's free plan each server process has its own small
  memory cache that empties whenever the site sleeps.
- **Waking up (#69):** on Render, `seed` (including the job import over the network for every company with a careers
  page, and fetching logos to pick house colours for companies that don't have one yet) runs *before* the web server
  starts, so the first visitor after a sleep waits for it. Since #69 (PR #150) the import inside seed stops after
  30 seconds, and the daily **Refresh startups** Action (item 7) does the full refresh instead.

### 7. AI web search + external data on a schedule: the startup scout
- **What:** instead of a hand-made list, `python manage.py scout_companies` keeps finding young startups that are hiring.
  It reads YC's public directory of hiring companies and asks an LLM (OpenRouter, with web search) for startups that just
  raised a pre-seed, seed or Series A round. Our code then checks every lead: it must have a job board we can read
  (Ashby, Greenhouse or Lever links found on its website, or its YC jobs page, read from the JSON inside the page) with
  at least one open business role. Only then does the LLM look up stage, industry and city, with a fixed JSON answer
  format; made-up values are dropped and the LLM can never add a company or a job by itself. Every decision is saved
  with its reason (admin → Scout leads). Startups without a job board get their own careers page read by the LLM
  (in an invisible browser, Playwright, in the daily Action): structured output of title / location / link per job, and
  our code keeps a job only if its title is really on the page and its link is one of the page's links; the LLM is only
  called again when the page's fingerprint changes. A GitHub Action runs it once a day (scheduled for 6am New Haven time; GitHub sometimes starts scheduled runs hours
  late) against staging and production, using the
  code version each site runs, and refreshes all jobs. It is polite (robots.txt, 2 s between YC pages, backs off on
  HTTP 429), and the import that runs at app start-up now has a 30-second budget (issue #69).
- **Files / PRs:** `jobs/scout.py`, `jobs/scout_ai.py`, `jobs/page_reader.py` (careers pages), `jobs/job_boards.py` (YC board, polite downloads),
  `jobs/management/commands/scout_companies.py`, `.github/workflows/refresh-startups.yml`; tests in `jobs/test_scout.py`
  and `jobs/test_page_reader.py`;
  issue #108, PRs #143 and #148; 30-second start-up budget: issue #69, PR #150.
- **See it working:** on staging, **Companies** and **Jobs** show startups with an orange **YC W26**-style tag (and their
  stage); filter Jobs by **Strategy** to see roles like Founder's Associate or Chief of Staff at seed-stage startups. On
  GitHub: Actions → **Refresh startups** → the latest run's Summary lists the startups it added.

### 8. End-to-end browser tests and accessibility checks in CI
- **What:** Playwright drives a real Chromium through the site on a throwaway test server with made-up jobs, at phone
  (375px) and laptop (1280px) size: every public page, the filters (role chips, location, search, Clear), a job's
  Apply link, then a full student journey (sign up, save a job and stay in place, move it on the Tracker, set up the
  profile, open For you, log out). On every page it also checks that nothing scrolls sideways, that the browser logs
  no errors, and that axe-core finds **no serious or critical accessibility problems**. Outside websites are blocked,
  the AI key is blank, and the graded A/B page is never opened. These checks came out of the Dec 6 bug hunt, which
  found #116 and #117 by hand; we confirmed the tests fail when the #116 fix is removed.
- **Files / PRs:** `e2e/e2e_flows.py`, `requirements-e2e.txt`, the `e2e` job in `.github/workflows/checks.yml`; issue #125, PR #133.
- **See it working:** open any pull request: the **Checks / e2e** line at the bottom (about 2 minutes). Locally: README,
  "End-to-end browser tests".

## Testing strategy

- **Where, at two levels:** fast tests with Django's test runner (`python manage.py test`, ~670 tests in under two minutes),
  and slower end-to-end tests in a real browser (item 8, `python manage.py test e2e --pattern="e2e_*.py"`). CI runs
  both on every pull request. Both use a throwaway SQLite database, so they need no real database.
- **What we test:**
  - Each page's behaviour through Django's test client: status codes, what the page shows, login requirements.
  - The graded A/B page in detail: impressions and clicks counted once per visitor, 50/50 assignment, traffic source taken
    from the first visit's `Referer`, and the `/stats` JSON including `preferred`.
  - The AI feature's parsing and safety rules: unknown, duplicate or extra job ids dropped; bad JSON and timeouts handled.
  - The health check's ok and database-error cases (the database error is simulated).
  - The job import and the startup scout, including the careers-page checks (`jobs/test_import_jobs.py`,
    `jobs/test_scout.py`, `jobs/test_page_reader.py`), pagination and its fixed number of database queries
    (`jobs/test_pagination.py`), and the seed command (`accounts/test_seed.py`).
  - Accounts: password reset by email (`accounts/test_password_reset.py`, #118) and the wrong-password limit
    (`accounts/test_login_limit.py`, #120).
  - In the browser (item 8): the main student journey end to end, every control on the Jobs page, and on every page at
    phone and laptop size: no sideways scrolling, no browser errors, no serious accessibility problems (axe-core).
- **What we mock:** OpenRouter. Tests replace the network call with a fake answer, and the settings blank the API key during
  tests, so a test can never reach the real AI. Job boards, YC and startup websites are replaced by a fake web (saved
  sample feeds and made-up pages), including "too many requests" answers. Email uses Django's in-memory test outbox, so
  password-reset tests read the email without sending it. Logo downloads and the invisible browser used for careers pages
  are replaced by fakes, and waits between downloads are skipped. In the browser tests (item 8), outside websites are
  blocked and the AI key is blank.
- **What we don't test automatically, and why:** the real OpenRouter model's answers (they vary and cost money; we check them
  by hand on staging), real web-search and careers-page results from the live AI (checked in each **Refresh startups** run
  log), real email delivery through the email provider (checked by hand), the GitHub Actions workflows themselves (checked
  by their green runs), Render and Neon themselves (checked after each deploy through `/health/` and by clicking through
  staging), and whether pages *look* right (layout breakage and accessibility are tested automatically, but colours, spacing and
  overall design are judged by eye on phone and desktop).

# Funky Lobsters: Startup & VC Job Tracker

MGT 656 team project. A two-sided startup jobs platform: job seekers track opportunities,
founders find candidates. Built with Django + Postgres, hosted on Render + Neon.

- Product idea: [docs/context/product-idea.md](docs/context/product-idea.md)
- Course requirements (source of truth, kept up to date by Kyle): [yale-mgt-656-fall-2026/project-requirements](https://github.com/yale-mgt-656-fall-2026/project-requirements)
- Our notes on the requirements: [docs/context/course-requirements.md](docs/context/course-requirements.md) and [docs/context/course-sprints.md](docs/context/course-sprints.md)
- AI agent instructions: [CLAUDE.md](CLAUDE.md)

## Folder layout

| Path | What's there |
|---|---|
| `config/` | Django settings (reads environment variables), URL routes |
| `accounts/` | User accounts: email login, sign up / log in / log out |
| `core/` | Home page and general pages |
| `abtest/` | A/B test page `/26fd193`, stats `/26fd193/stats`, traffic-source tracking |
| `templates/` | HTML pages; `base.html` is the shared layout (Pico CSS) |
| `docs/context/` | **Locked in**: course requirements, sprint checklists, our product decisions |
| `docs/notes/` | **Drafts**: shared team memory, meeting notes, brainstorming |
| `docs/mgt656/` | **Graded** course docs (team.yaml, sprint reports, technical.md); names fixed |
| `render.yaml` | Render hosting setup (staging and production) |
| `.env.example` | Template for your local `.env` secrets file |
| `scripts/cloud-setup.sh` | Installs the Python packages at the start of a cloud session (Claude runs it) |

## Getting started: Claude Code in the cloud (recommended for everyone)

You don't install anything. Each Claude Code session runs on a fresh computer in the cloud with the latest copy of our
GitHub project. Claude makes the changes there, then sends them back to GitHub as a branch and a pull request (PR).
**Nothing is saved on your laptop**, and you never deal with Python, folders or passwords.

**You need:** a GitHub account, and a **paid Claude plan (Pro or higher)**. Cloud sessions aren't included in the free plan.

### One-time setup (about 5 minutes)

1. **Accept the GitHub invite** to `funky-lobsters`: open the email from GitHub, or go to
   https://github.com/orgs/funky-lobsters/invitation and click **Join funky-lobsters**.
2. **Open Claude Code:** the Claude desktop app → **Code** tab, or https://claude.ai/code in your browser (both work the same).
3. **Switch to the cloud.** Below the message box, bottom left, is the environment button. Click it and choose the cloud
   option, **Anthropic-hosted Default** (cloud icon), not **Local**.
4. **Connect GitHub** (first time only). When Claude asks you to connect GitHub, click it, sign in to GitHub and click
   **Authorize** (or **Install & Authorize**). You're sent back to Claude.
5. **Pick our project.** Click **Repo** (next to the environment button), type `startup` in **Search repositories…**
   and click **funky-lobsters/startup-job-tracker**.

**Repo not in the list?**
- Make sure you accepted the GitHub invite (step 1).
- Click the **refresh** icon (⟳) in the search box.
- Click the **gear** icon (⚙) next to it, and make sure Claude has access to the **funky-lobsters** organization on GitHub.
  If GitHub says the request was sent to an owner, message Ben to approve it.

### Every time you work

1. Claude Code → **Code** tab. Check the environment says **Anthropic-hosted Default** and **Repo** says
   **funky-lobsters/startup-job-tracker**.
2. In **Describe a task or ask a question**, type **`/next`** and press Enter. Claude gets ready (about a minute the first
   time), then tells you what's waiting for you: PRs to review, your issues, and what's missing for this sprint.
3. Work on **one story per session**: say which issue to work on (e.g. "work on issue #14"). Claude builds it, runs the
   tests, and opens a PR that says `Closes #14`. If you see a **Create PR** button instead, click it.
4. Type **`/review-pr 14`**. A separate agent (not the one that wrote the code) reviews the PR and tells you its verdict.
   Nothing is posted or merged until you say yes. After the merge, staging updates on its own, and the PR says what to
   click there to see your change. Post the PR link in the team chat so everyone knows.

**Good to know**
- You **can't open the app running inside the cloud computer**. Claude shows it works through automated tests, and
  you see the real thing on **staging** after the merge.
- Each session is its own computer. If you close a session before Claude has pushed and opened the PR, ask it to do that first.
- **Never paste passwords, API keys or database addresses into a chat.**

## Day to day in Claude Code

- Type **`/next`** (or "what's next?"). Claude checks GitHub and tells you which PRs are waiting for a review,
  the state of your own PRs, issues to pick up, and what's missing for this sprint. It recommends one step.
- Type **`/review-pr 14`** to review PR #14 (yours or a teammate's). A separate agent reviews it: it explains the PR in
  plain language, runs the tests and checks it against the issue. Then it asks you; it posts the review and merges only
  after you say yes. If GitHub refuses from the cloud, Claude tells you which buttons to click on GitHub instead.

## Working on your own laptop (optional, more setup)

Only needed if you want to run the app on your own computer (e.g. to click around before a PR is merged).
Most teammates should use the cloud instead.

### One-time laptop setup

About 15–20 minutes, once per laptop. Claude does almost all of it for you.

**How syncing works:** your laptop holds its own full copy of the project, and GitHub holds the shared
master copy. Nothing syncs automatically like Google Drive: your changes reach GitHub when Claude uploads
them (push, then a PR), and teammates' changes reach you when Claude downloads them (pull). `/next` downloads
the latest version at the start of every session.

1. **Accept the GitHub invite** to the `funky-lobsters` organization: open the email from GitHub, or go to
   https://github.com/orgs/funky-lobsters/invitation and click **Join funky-lobsters**.
2. **Make a folder for your projects.** Any name works (e.g. `Developer`, `Projects`, `MGT656`), but:
   - put it directly in your home folder (in Finder press **Cmd+Shift+H**, then **File → New Folder**)
   - **not** in iCloud Drive, Dropbox, OneDrive, Google Drive, or Desktop/Documents if iCloud syncs them
     (their syncing clashes with GitHub's and can corrupt files)
   - no spaces or special characters in the name (`MGT656`, not `MGT 656 Project!`)
3. In the **Claude app → Code tab**, open that folder and paste:
   > *Clone https://github.com/funky-lobsters/startup-job-tracker into this folder with git, then do the one-time setup from its README.*

   Claude downloads the project, installs everything it needs (no admin password) and logs you into GitHub.
   Along the way:
   - when Claude asks to run a command, click **Allow**
   - if a Mac popup asks to install "command line developer tools", click **Install** and wait (5–10 minutes),
     then tell Claude it's done
   - when GitHub opens in your browser, enter the code Claude shows you and click **Authorize**
4. **When it's done, start a new Claude Code session and choose the `startup-job-tracker` folder** (inside the
   folder you made). Always use that folder from now on when working locally.
5. **Ask Ben privately for the Neon dev database address** (never in a group chat). Claude will show you where
   to paste it in your `.env` file.

<details><summary>For Claude: how to do the one-time setup</summary>

Do these in order, explaining each step in one plain sentence. The teammate has never used a terminal.

1. **Git:** `xcode-select -p` succeeds if it's installed. If not, run `xcode-select --install`, tell the teammate
   to click **Install** in the popup, and wait until they say it finished.
2. **GitHub CLI (`gh`)**, without admin rights or Homebrew, if `command -v gh` finds nothing: download the official
   release zip for this Mac (`uname -m`: `arm64` → `macOS_arm64`, `x86_64` → `macOS_amd64`) from
   https://github.com/cli/cli/releases/latest into a temporary folder, unzip it, copy `bin/gh` to `~/.local/bin/`,
   and make sure `~/.local/bin` is on `PATH` in `~/.zshrc`.
3. **Log in to GitHub:** `gh auth login --hostname github.com --git-protocol https --web`. It needs a real terminal,
   so run it where the teammate can see it (e.g. the app's Terminal panel) and walk them through it.
   Then `gh auth setup-git` so pushing works. Check with `gh auth status`.
4. Follow "Run it on your computer" below (create `.env`; leave `DATABASE_URL` for the teammate to paste).
5. Run `python manage.py test` to confirm it works, then tell them to reopen Claude in the `startup-job-tracker` folder.
</details>

### Run it on your computer (first time)

1. Install `uv` (a Python manager; installs Python for you, no admin password):
   ```bash
   curl -LsSf https://astral.sh/uv/install.sh | sh
   ```
   Then close and reopen your terminal.
2. In this folder, create the Python environment and install packages:
   ```bash
   uv venv --python 3.13
   ```
   ```bash
   uv pip install -r requirements.txt
   ```
3. Create your secrets file: copy `.env.example` to `.env`, then paste the Neon **dev**
   connection string into `DATABASE_URL` (ask a teammate for it, never commit it):
   ```bash
   cp .env.example .env
   ```
4. Create the database tables and start the app:
   ```bash
   source .venv/bin/activate
   ```
   ```bash
   python manage.py migrate
   ```
   ```bash
   python manage.py runserver
   ```
   Open http://127.0.0.1:8000.

Every later time, only `source .venv/bin/activate` and `python manage.py runserver` are needed.

## Seed command (grader accounts)

```bash
python manage.py seed
```

Creates or updates `admin@example.com` and `member@example.com` with the passwords in
`GRADER_ADMIN_PASSWORD` / `GRADER_MEMBER_PASSWORD` (from `.env` locally, Render settings on staging and production).
Safe to run any number of times. Render runs it automatically on every start.

It no longer adds the 10 fake demo companies (issue #90): staging and production show real startups only. On a laptop
with no internet, set `SEED_DEMO_DATA=true` in `.env` and run `seed` to get them back.

## Locked out of logging in (wrong-password limit)

To slow down password guessing, after **5 wrong passwords for one email within 15 minutes**, the log in page says
*"Too many failed log-in attempts..."* and refuses further tries for that email, **even with the right password**, for
up to 15 minutes. A separate, much higher limit of **50 wrong passwords from one internet connection** (any emails) in
15 minutes pauses that connection; it's high so a shared network like Yale Wi-Fi isn't locked by a few people's typos.
Logging in successfully clears that email's count (not the connection's). The `/admin/` log in page has the same limits.

If a teammate (or a grader account) locks themselves out, any one of these unlocks it:

- **Wait 15 minutes**, then log in with the right password. Easiest, works everywhere.
  **If the locked account is `admin@example.com` itself, this is the only way on staging and production**
  (the admin page below needs that account, and Render's free plan has no command line).
- **On staging or production, from the Django admin** (for any other account): log in at `/admin/` as
  `admin@example.com` → **Failed logins** (under "Accounts") → type the locked email in the search box → **Search** →
  tick the box at the top of the list to select all rows → **Action: Delete selected failed logins** → **Go** → **Yes, I'm sure**.
  If a whole connection is paused (50 failures), search for its internet address (the **Ip** column) instead of an email.
- **On your own laptop** (local database): `python manage.py unlock_login their@email.com`, or `--all` for everyone.

The count lives in the database table `FailedLogin`, so it's shared by every web server process.
The limits are `LOGIN_FAILURE_LIMIT`, `LOGIN_FAILURE_IP_LIMIT` and `LOGIN_FAILURE_WINDOW_MINUTES` in `config/settings.py`.

## Importing companies

```bash
python manage.py import_companies path/to/companies.csv
```

Loads startups from a CSV file (for example a Crunchbase export) into whichever database `DATABASE_URL`
points to. On your laptop that is the Neon **dev** database, so run it there first and check the result.

- **Columns:** the first row must name the columns. `name` and `website` are required; `description`,
  `location` and `stage` are optional. Capitals and extra spaces don't matter, and other columns are ignored,
  so rename Crunchbase's headers (e.g. "Organization Name" → `name`) before importing.
- **Matching:** companies are matched by website (`https://www.acme.com/` and `acme.com` count as the same),
  so running the same file twice creates no duplicates. A blank cell never erases what we already have.
- **Websites** must be web addresses: `acme.com` is saved as `https://acme.com`, but anything that isn't
  `http://` or `https://` (e.g. `ftp://...`, `javascript:...`) is skipped, because websites are shown as clickable links.
- **Skipped rows:** rows with no name, no website, a bad website, or a name already used by a different company are skipped.
  At the end it prints a summary like `Imported 40, updated 3, unchanged 0, skipped 2.` and why each row was skipped.
- **Stage:** "Pre-seed"/"Angel", "Seed", "Series A" and "Series B", "Series C"... ("Series B+") are understood;
  anything else is left blank.
- **Try it safely:** `jobs/sample_data/companies_sample.csv` holds made-up companies.
- **Never commit real Crunchbase exports to git.** Keep them outside this folder (e.g. in Downloads) and
  pass the full path (git is also set to ignore `.csv` files outside `jobs/sample_data/`). Importing into staging or production is a separate step the team agrees on first.

## Importing real jobs (Greenhouse, Lever, Ashby, YC)

```bash
python manage.py import_companies jobs/data/startups.csv   # real startups + their careers pages
python manage.py import_jobs                                # pull their open jobs
```

- **Where the jobs come from:** many startups list jobs on Greenhouse, Lever or Ashby, which publish each company's
  open jobs as a free public feed (the same list their careers page shows). A company's board is set in its
  **careers page** field, e.g. `https://jobs.ashbyhq.com/linear`: in the admin, or from a `careers_url` column in the
  CSV. `jobs/data/startups.csv` is our hand-picked list of real startups (public information only).
- **What gets imported:** by default only roles that fit MBA students (product, strategy, operations, VC / investing
  and other business roles); engineering, design and research roles are skipped. `--all-roles` imports everything.
- **Keeping it current:** run it again any time. Jobs are matched by their posting link, so nothing is duplicated;
  jobs the company has taken down are marked **closed** and disappear from the site (a saved one shows
  "No longer listed" in the tracker). Jobs added by hand (or demo jobs, see `SEED_DEMO_DATA`) are never closed.
- **Safe:** if one company's board can't be read, the rest still import and that company's jobs are left alone.
  `--dry-run` shows what would change without saving; `--company "Ramp"` imports one company.
- **Staging / production:** you don't need to run it there by hand. `seed` runs on every start on Render and also
  imports the startups in `jobs/data/startups.csv` (turn off with `SEED_IMPORTS_REAL_JOBS=false` or `seed --skip-real-jobs`).
  So a slow job board can't keep a sleeping site from waking up, that import and the logo colours share a **30-second
  limit** (change it with the `SEED_IMPORT_SECONDS` environment variable in Render; `0` skips them at start-up), each
  web request gives up after 8 seconds, and logos that couldn't be read aren't retried on every start. Whatever is
  left over is listed in the Render log and done on the next start or by the daily "Refresh startups" action (issue #69).
  Most startups now come from the scout (next section); the CSV is for companies we want to add by hand.

## Startup scout: finding new startups by itself (issue #108)

No hand-made list: the scout keeps finding young startups that are hiring business roles.

```bash
python manage.py scout_companies              # find + check up to 40 startups (YC directory and AI web search)
python manage.py scout_companies --no-ai      # YC only, no OpenRouter needed (stage/industry from YC's data)
python manage.py scout_companies --limit 150  # a bigger first run
```

- **Where it looks:** YC's public directory of companies that say they're hiring (newest batches first, last 2 years),
  and the AI's web search (OpenRouter) for startups that announced a pre-seed, seed or Series A round in the last 60
  days, a couple of topics per day (fintech, climate, health, AI, VC funds, ...).
- **What it checks (our code, not the AI):** each startup must have a job board we can read (Ashby, Greenhouse, Lever
  links on its website or careers page, or its YC jobs page) with **at least one open business role**. Engineering-only
  startups are skipped. The AI then looks up stage, industry and city for the ones we keep; it never adds a company or
  a job by itself, and made-up values (unknown stage, a fake link) are dropped.
- **Startups without a job board:** if a startup has no Ashby / Greenhouse / Lever / YC board, the AI reads its own
  careers page (its website, a Notion page, ...). In the daily Action this happens in an invisible browser
  (Playwright), so pages that only show jobs after JavaScript runs work too. Our code checks every job the AI returns:
  the title must really be on one line of the page (a one-word title also needs its own job link), the link must be one
  of the page's links (otherwise the job links to the careers page), the location must be written next to the title. One
  read that finds no jobs doesn't close a startup's jobs; two in a row do. The AI only re-reads a page when it changed. These jobs say "Our AI read this
  job from …'s own careers page" on their job page. Switch it off with `SCOUT_READS_CAREERS_PAGES=false` (or
  `--no-page-reading`); when it's off or the app is starting up, those jobs are left as they are, never closed.
- **Polite:** it follows each site's `robots.txt`, waits 2 seconds between pages on ycombinator.com, and backs off when a
  site says "too many requests" (those startups are simply checked on the next run).
- **What it decided and why:** Django admin → **Scout leads** (every startup found, added or not, with the reason), and
  the log of each daily run on GitHub (Actions → **Refresh startups** → a run).
- **"Check by hand" leads:** a startup with the same name as one we list but another website might be the same company
  on a second domain, so the scout doesn't add it (that would show its jobs twice). Look at it in **Scout leads**: if
  it's really a different startup, add it by hand under **Companies** (with its careers page); otherwise ignore it.
- **Cost:** each AI look-up with web search is about a cent; reading a careers page is one AI call without web search
  (a fraction of a cent), only when the page changed (a page where it found no jobs is read again each run, cheaply). A daily run is well under $1.

### Runs every day by itself (one-time setup)

The **Refresh startups** GitHub Action runs every morning (6am New Haven time) for staging and production: it runs the
scout, refreshes every company's jobs and closes filled ones. It needs three secrets, added once by someone with admin
access to the repo:

1. Get the two database addresses: in **Render**, open the **funky-lobsters-staging** service → **Environment** →
   next to `DATABASE_URL` click the eye icon and copy the value. Do the same in the **funky-lobsters** (production) service.
   (Or in **Neon**: your project → **Connect** → pick the staging or production branch → copy the connection string.)
2. On GitHub, open the repo → **Settings** → **Secrets and variables** → **Actions** → **New repository secret**, three
   times:
   - Name `STAGING_DATABASE_URL`, value: the staging address → **Add secret**
   - Name `PRODUCTION_DATABASE_URL`, value: the production address → **Add secret**
   - Name `OPENROUTER_API_KEY`, value: the same OpenRouter key Render uses (Render → service → Environment) → **Add secret**
3. Try it: **Actions** → **Refresh startups** (left list) → **Run workflow** → for a bigger first run set the number to
   `150` → **Run workflow**. It takes about 5 to 15 minutes per 60 startups; the run's **Summary** lists what was added.
   Staging checks a third as many startups and does one AI search a day (it only needs to show it working);
   production does the real daily search.

A site whose database secret is missing is skipped, not an error. The Action always uses the code version that site is
running (from `/health/`), so it never touches a database that's on an older version. When the app starts on Render,
`seed` also refreshes jobs, but with a 30-second limit (issue #69) so a slow job board can never stop the site waking up.

## Run the tests

```bash
source .venv/bin/activate
```
```bash
python manage.py test
```

Tests use a throwaway SQLite database (no internet needed, no clash between teammates).
To run them against Postgres instead, set `TEST_DATABASE_URL` in `.env`.
Tests must never call OpenRouter or other external services: mock them.

### End-to-end browser tests (Playwright + axe)

A real browser clicks through the site like a student would, at phone and laptop size, and axe-core checks
accessibility (`e2e/e2e_flows.py`, issue #125). GitHub runs them on every pull request as the **e2e** check.
They are kept out of `python manage.py test` so that stays fast and needs no browser. To run them yourself:

```bash
pip install -r requirements-e2e.txt && python -m playwright install chromium
```
```bash
python manage.py test e2e --pattern="e2e_*.py"
```

They use made-up jobs, block every outside website except the page's fonts and CSS, and never open the graded A/B page.

## Automatic checks on GitHub

Every pull request (and every merge to `main`) runs three checks on GitHub, defined in
`.github/workflows/checks.yml`:

- **tests**: runs `python manage.py test`.
- **e2e**: a real browser clicks through the site at phone and laptop size and checks accessibility
  (see "End-to-end browser tests" above; about 1 minute).
- **secrets**: runs [Gitleaks](https://github.com/gitleaks/gitleaks), which looks for API keys or passwords
  committed by mistake. Fake example values in `.env.example` and test files are ignored (see `.gitleaks.toml`).

A green check on the pull request means all of them passed. A red X means one failed: click **Details** next to it to
see why, then ask Claude Code to fix it on the same branch. If Gitleaks finds a **real** key, don't just delete it:
create a new key in that service (the old one stays in git history) and update it in Render.

## Deploy

- **Staging** (Render, free plan): https://funky-lobsters-staging.onrender.com. Deploys automatically on every merge to `main`.
  Config is in `render.yaml`; secrets (`DATABASE_URL`, `SECRET_KEY`, grader passwords, `OPENROUTER_API_KEY`) live only in the Render dashboard.
  Migrations and the seed command run automatically when the app starts. Seed also loads the real startups and imports
  their jobs (`jobs/data/startups.csv`, see "Importing real jobs"); `real_jobs` on `/health/` shows how many are open.
- **Production** (Render, free plan): https://funky-lobsters.onrender.com, with its **own** Neon database
  (separate from staging). It does **not** update on merge. Check staging first; production is what graders and the
  A/B bot see. **Never deploy during Kyle's announced A/B bot window.** Two ways to promote what's on `main`:
  - **Anyone on the team, from GitHub (no Render login needed):** GitHub repo → **Actions** tab → **Deploy production**
    in the left list → **Run workflow** → green **Run workflow**. One click, no confirmation box.
    It refuses commits whose `tests` check didn't pass, then waits until `/health/` shows the new commit
    (a few minutes; a green tick means production is live). File: `.github/workflows/deploy-production.yml`.
  - **Benjamin, in Render:** Render dashboard → **funky-lobsters** → **Manual Deploy** → **Deploy latest commit**.
    (Render's free plan allows only one workspace member, so teammates can't be added in Render.)
- **One-time setup for the GitHub button** (Benjamin, since it needs Render):
  1. Render dashboard → **funky-lobsters** (production, not `-staging`) → **Settings** → scroll to **Deploy Hook** → copy the link.
     Treat it like a password: anyone with it can redeploy production.
  2. GitHub repo → **Settings** → **Secrets and variables** → **Actions** → **New repository secret**.
     Name: `RENDER_PRODUCTION_DEPLOY_HOOK`, Secret: paste the link → **Add secret**.
  If the link ever leaks: in Render, click **Regenerate** next to the Deploy Hook and paste the new one into the same GitHub secret.
- **Which version is live?** Open `/health/` on either site, e.g. https://funky-lobsters.onrender.com/health/. It shows the
  short `commit` id of the running code and whether the database works (`"database": "ok"`; 503 and `"error"` if not).
- Free Render sites sleep after about 15 minutes without visitors. The first visit shows Render's "waking up"
  screen for up to a minute or two; that's normal.

**Current setup (updated 2026-11-16):**

| | Staging | Production |
|---|---|---|
| Address | https://funky-lobsters-staging.onrender.com | https://funky-lobsters.onrender.com |
| Database | its own Neon project (the older one) | its own, separate Neon project (created 2026-11-16) |
| Updates | automatically on merge to `main` | only on purpose: **Deploy production** button in GitHub Actions, or **Manual Deploy** in Render |
| Grader accounts | `admin@example.com`, `member@example.com` | same emails and passwords as staging |
| `OPENROUTER_API_KEY` | set | set |

The OpenRouter key on both sites is currently **Benjamin's own key, with a spending limit**, added 2026-11-16 because the
course key from Kyle hadn't arrived yet. When Kyle's key arrives: in Render, for **both** sites open **Environment** →
**Edit**, replace the `OPENROUTER_API_KEY` value, click **Save, rebuild, and deploy**, and tell Benjamin so he can delete his key.

Environment variables: `DATABASE_URL`, `SECRET_KEY`, `DEBUG`, optional `ALLOWED_HOSTS`,
`CSRF_TRUSTED_ORIGINS`, `LOG_LEVEL`, and for the AI recommendations `OPENROUTER_API_KEY` (secret, Render dashboard only)
and optional `OPENROUTER_MODEL` (default `openai/gpt-4o-mini`), and for password reset emails the `EMAIL_*` variables below.
Render's own hostname is allowed automatically.

### Email (password reset)

"Forgot password?" on the log in page emails a one-time link (Django's built-in password reset). The site sends email
through **SMTP** (the standard way to hand an email to an email service) using six environment variables, so any
provider works (Resend, Postmark, Brevo...). **Until `EMAIL_HOST` is set on Render, no reset email is sent at all:**
the page still says "Check your email", but the student gets nothing, and Render → the site → **Logs** shows
`EMAIL_HOST not set: password reset emails are NOT being sent` each time the site starts. (The email is deliberately
not written to the logs: the link in it would let anyone who can read the logs take over the account.)
On your own computer (`DEBUG=true`) without `EMAIL_HOST`, the email is printed in the terminal running `runserver`.

Two things to know first:
- **Render's free plan blocks the usual email ports (25, 465, 587).** Use the provider's alternative port:
  Resend `2587`, Brevo and Postmark `2525`.
- **Resend only emails your own address until you verify a domain** you own (Resend → **Domains** → **Add Domain**,
  then add the DNS records it shows). Without a domain, Brevo lets you verify a single sender email address instead.

Example with Resend (free plan, 3,000 emails a month):
1. Sign up at https://resend.com → **API Keys** → **Create API Key** → name it `funky-lobsters-staging`,
   permission **Sending access** → **Add**. Copy the key (starts with `re_`); it's shown only once. Treat it like a password.
2. Render dashboard → **funky-lobsters-staging** → **Environment** → **Edit** → **Add** for each row:

   | Key | Value |
   |---|---|
   | `EMAIL_HOST` | `smtp.resend.com` |
   | `EMAIL_PORT` | `2587` |
   | `EMAIL_HOST_USER` | `resend` |
   | `EMAIL_HOST_PASSWORD` | the `re_...` key from step 1 |
   | `EMAIL_USE_TLS` | `true` |
   | `DEFAULT_FROM_EMAIL` | `Prospect <no-reply@your-verified-domain.com>` (before a domain is verified: `Prospect <onboarding@resend.dev>`) |

3. Click **Save, rebuild, and deploy**. When it's live, open `/login/` → **Forgot password?**, enter your email, and check your inbox.
   Nothing arrived? Render → **Logs**, search for `Failed to send password reset email`.
4. For production, repeat step 2 on **funky-lobsters** (ideally with its own API key).

## How we work

Branch per story → PR with `Closes #<issue>` → automatic checks go green → a separate agent reviews it (`/review-pr`) and you say yes → merge → staging redeploys. See [CLAUDE.md](CLAUDE.md).

## Job page "At a glance" (AI summaries)

`python manage.py import_jobs` now also saves each job's description, employment type, work type, department and pay.
Job pages summarise the description with the AI into short sections (What you'll do, Must-haves, Nice to have,
Pay & perks, Good fit if…). A page makes its own summary in the background on the first visit; to fill them in ahead
of time (e.g. after an import) run:

```bash
python manage.py summarize_jobs --limit 50   # at most 50 jobs per run; each job costs one small AI call, once
```

Summaries are saved and only redone when a job's description (or the AI model) changes. Descriptions are cleaned
before they are shown (`jobs/html_clean.py`): only paragraphs, headings, lists, bold and italic survive.

## Personalised job board ("My search")

The Profile page asks one question: *"In a sentence or two, what are you looking for?"*. The AI reads the answer once
(`profiles/understand.py`) and turns it into preferences the site already knows: role types, industries, stages,
locations and up to six keywords. It can only pick from our own lists, so it can't invent values. The student sees them
as chips they can remove (✕) or add to, and can rewrite the sentence at any time.

The Jobs page then opens on a **For you** tab: every job, with the best matches first and a green line saying why
("Matches you: Product · Fintech · New York"). Ranking is plain arithmetic in `jobs/matching.py` (role and industry
count most, then stage and location, then keywords), so it is instant and costs no AI calls. **All jobs** shows the
normal newest-first list. Without an AI key the sentence is still saved and the student picks chips by hand.

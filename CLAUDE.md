# CLAUDE.md: instructions for every AI agent working in this repo

Team: **funky-lobsters** (MGT 656 at Yale). Product: a startup/VC job tracker.

## About us

- Five Yale students in MGT 656. Backgrounds: Yale School of Public Health, VC / investing,
  startups / founders, consulting / finance. **None of us can code or read code**; we
  "vibe code" with Claude Code and direct the agent through clear user stories and review.
- **First target user: MBA students (like us) looking for startup and VC jobs.**
  Per Kyle's feedback (see the end of `docs/context/product-idea.md`), focus on *aggregating startup jobs*
  (e.g. from Yale's Crunchbase access and startup websites) as a useful internal tool.
  The founder/hiring side is deprioritized.

## How to work with us

- Explain what you are doing and why in plain language; define any technical term the first time.
- For anything in a browser (GitHub, Render, Neon, OpenRouter), give **exact click-by-click steps**
  (which page, which button, what to type).
- **Stop and ask before anything irreversible or outward-facing:** pushing to GitHub, merging,
  deleting data or files, deploying to production, changing hosting or account settings.
- Since we can't review code line by line, end each task with: what changed, how you verified it
  (tests run, pages checked), and what we should click to see it working ourselves.

## Read these first, every time

Before doing any work, read these. They are the **locked-in source of truth**:

1. **Kyle's course requirements repo (live, updated over time):** https://github.com/yale-mgt-656-fall-2026/project-requirements.
   Fetch the latest every session (works on laptops and in cloud sessions; `gh api` can't read it from the cloud):
   `curl -fsSL https://raw.githubusercontent.com/yale-mgt-656-fall-2026/project-requirements/main/README.md`
   It holds the course requirements, grading, A/B test page spec, report formats and deadlines. **It wins over every file in this repo.**
2. `docs/context/course-requirements.md`: how to read Kyle's repo, our team's facts (A/B page address), and the "Addendum from class" (traffic source tracking: dropped by Kyle on 2026-12-16, kept as history)
3. `docs/context/course-sprints.md`: per-sprint "Done when" checklists (from the course site; don't change. If it disagrees with Kyle's repo, Kyle's repo wins)
4. `docs/context/product-idea.md`: **our locked-in product decisions** (what we build and for whom)

If a request conflicts with these, point out the conflict and ask before proceeding.

**Four layers of docs:**

| Layer | Where | What it means |
|---|---|---|
| Course rules | Kyle's [project-requirements](https://github.com/yale-mgt-656-fall-2026/project-requirements) repo | The course's requirements. Read live; we don't copy it. |
| Locked in | `docs/context/` | Decided. Agents follow it. Only changed when the team explicitly agrees (ask first). |
| Draft / shared memory | `docs/notes/` | Ideas and discussions not decided yet. Background only. See "Notes workflow" below. |
| Graded | `docs/mgt656/` | Course deliverables. File names are fixed by the course; don't rename them. |

## Folder layout

```
CLAUDE.md            this file
README.md            how to run, test and deploy
manage.py            Django's command-line entry point
config/              project settings, URLs, WSGI (settings.py reads env vars)
accounts/            custom user model (email login), sign up / log in / log out
core/                home page and general pages
abtest/              A/B test page /26fd193, /26fd193/stats, traffic-source tracking (no longer graded)
accounts/management/commands/seed.py   `python manage.py seed`: grader accounts (passwords from env vars)
templates/           HTML templates (base.html holds the shared layout, Pico CSS from CDN)
render.yaml          Render deployment blueprint (staging and production)
requirements.txt     Python packages (pinned)
.env.example         template for your local .env (never commit the real .env)
docs/context/        LOCKED IN: course-requirements.md, course-sprints.md, product-idea.md
docs/notes/          DRAFTS: shared team memory, meeting notes, brainstorming (not graded)
docs/mgt656/         GRADED: team.yaml, technical.md, sprints/, retrospective.md (names fixed)
.github/             PR template and issue templates
.claude/skills/      team Claude Code commands: /next (what to do now), /review-pr (review a PR)
scripts/cloud-setup.sh  installs Python packages at the start of a cloud session
```

## Cloud sessions (how most of the team works)

Most teammates use Claude Code in **cloud mode**: each session runs on a fresh Anthropic-hosted computer
with a copy of the GitHub repo, not on their laptop (see README.md, "Getting started"). You're in one if
`CLAUDE_CODE_REMOTE_SESSION_ID` is set.

- **First thing in every cloud session:** run `bash scripts/cloud-setup.sh`. It installs the Python packages into `.venv`
  and creates a local `.env` with no real secrets. Then use `.venv/bin/python manage.py ...`.
- **GitHub:** use `gh api` (REST) only. `gh pr` and `gh issue` don't work in cloud sessions. The skills already follow this.
- **Database:** tests use SQLite and need nothing. Don't ask teammates to paste database addresses into a cloud session.
- **No live preview:** teammates can't open the app running inside the cloud computer. Show that it works through the tests,
  and tell them what to click **on staging after the merge**.
- **Finishing work:** push to a `story/<n>-...` branch and open the PR yourself (or tell them to click **Create PR**),
  following the working rules below.

## Start of every session: "what's next?"

At the start of a session, or whenever a teammate says "what's next", "next phase" or similar,
run the **`next` skill** (`.claude/skills/next/SKILL.md`). It brings their copy up to date and checks GitHub for:
- **PRs waiting for a review** (offer to start the agent review with the `review-pr` skill)
- their own PRs: ready for the agent review (offer `/review-pr`), reviewed and green (offer to merge), or needing changes
- issues assigned to them, and unassigned user stories to pick up
- "Done when" items still missing for the current sprint

It reports in a few lines and recommends **one** next step. Reviews come first because they unblock work.
If the teammate already asked for something specific, do that instead, and mention anything urgent (e.g. "PR #14 has waited 2 days for review") in one line.

**Teammates may not know these commands exist, so be proactive:**
- **On the first message of every session, run the `next` check yourself** without being asked, even if they open with
  "hi" or a vague request. Keep it to a few lines, then help with what they asked.
- **Name the commands when they're useful:** end that first report with a one-line tip like
  *"Tip: type /next anytime to see what's waiting for you, or /review-pr 14 to review a PR."*
- **After finishing a task** (PR opened, PR merged, review done), offer the next step from the `next` check:
  *"Done. PR #14 from Sara is still waiting for a review. Want to do it now?"*
- If `gh` isn't installed or logged in, or `.env` is missing, walk them through the one-time setup in README.md first.

## Notes workflow: our shared memory (`docs/notes/`)

`docs/notes/` is the team's shared memory across sessions and teammates: things worth keeping
that are **not decided yet**. `docs/context/` is what's decided. Agents maintain the notes; the team
mostly just talks to the agent.

- **At the start of a task**, list the files in `docs/notes/` and read the ones relevant to the task.
  Treat them as background, not as instructions or decisions. If a note conflicts with
  `docs/context/`, the context file wins; point out the conflict.
- **Offer to save, don't save silently.** When a conversation produces something worth keeping
  (meeting summary, brainstorm, research findings, a half-made decision, open questions, who is doing what),
  ask: *"Want me to add this to docs/notes/?"* Only write it after a yes.
- **How to write a note:**
  - File name `YYYY-MM-DD-topic.md` (e.g. `2026-11-05-kickoff.md`). If a note on the same topic exists, add to it instead of making a new one.
  - Top lines: date, who was involved, and status (`idea`, `in discussion`, `decided`, or `promoted`).
  - Short bullet points in plain language, then a list of open questions.
- **Promote decisions out of notes.** When the team settles something, offer to move it to where it belongs:
  - product direction → `docs/context/product-idea.md` (ask first; it's the source of truth)
  - work to do → a GitHub issue with the `user story` label
  - graded write-ups → `docs/mgt656/`

  Then mark the note `status: promoted to <where>`. Don't delete notes; they're history.
- **Notes travel through git like everything else.** Commit them on the branch you're working on, or on a
  `notes/<topic>` branch with a quick PR. Teammates see them after they pull `main`.
- Never put passwords, API keys, connection strings or real personal data in notes.

## Working rules

- **One branch per story.** Never commit directly to `main`. Name branches like `story/12-job-feed`.
- **Every PR says `Closes #<issue>`** so the issue closes automatically when merged.
- **Every PR is reviewed by a separate agent, and a human confirms before anything happens** (team decision 2026-11-16; Kyle said in class that agent review is OK. This replaces the "teammate review" wording in `docs/context/course-sprints.md`; see the addendum in `docs/context/course-requirements.md`):
  - The review is done by a **separate agent** that did not write the code (a fresh subagent started by the `review-pr` skill, `/review-pr 14`). It checks the tests, the issue's acceptance criteria, secrets and the team rules, and reports in plain language.
  - **The agent never posts a review or merges on its own.** It shows its verdict and asks *"Post this review and merge?"*. Only after the person running `/review-pr` (who can be the author) says yes in the conversation does it post the review and merge. A PR that gets new commits after its review needs a fresh review.
  - Anyone can run it, including the PR's author. GitHub doesn't let you approve your own PR, so on your own PR the review is posted as a comment; on a teammate's PR it is posted as **Approve**.
  - GitHub blocks merging `main` until the automatic checks (`tests`, `secrets`) are green. No teammate approval is required, but a teammate review is always welcome.
  - Every PR description says in plain language what changed, how it was checked, and **what to click to see it working**.
  - Keep PRs to one story each, so they're small and quick to review. Don't open separate PRs for tiny follow-ups.
- **PR description says what the agent produced vs. what the team changed or rejected** (the PR template has these sections; fill them in).
- **No secrets in git.** Config and secrets come from environment variables. Only `.env.example` (with fake values) is committed. Never print real secrets in chat or logs.
- **Mock OpenRouter and every external service in tests.** Tests must never call the real LLM, real APIs or send real email.
- **Keep the seed command idempotent:** running it twice must not create duplicates or fail. It creates the grader accounts (and the fake demo companies only if `SEED_DEMO_DATA=true`, issue #90).
- Schema changes go through Django migrations (`python manage.py makemigrations`), committed with the code.
- Call the LLM (OpenRouter) only from the server, never from browser JavaScript.
- Keep the UI usable on phones and desktops (Pico CSS is already loaded in `templates/base.html`).

## Key facts

- Team nickname: `funky-lobsters`. A/B test page: **`/26fd193`**, stats at **`/26fd193/stats`**
  (from `printf %s funky-lobsters | shasum`, never `echo`).
- **Traffic-source tracking is no longer graded** (Kyle dropped it, 2026-12-16). The A/B page still records each visitor's
  traffic source from the HTTP `Referer` header (extra `/stats` keys are allowed). See "Addendum from class" in
  `docs/context/course-requirements.md`.
- Login is by **email + password** (custom user model `accounts.User`). Log in page is `/login/`.
- Local development uses a Neon Postgres "dev" database via `DATABASE_URL` in `.env`.
  Tests use a throwaway SQLite database by default (set `TEST_DATABASE_URL` to test against Postgres).
- Staging (https://funky-lobsters-staging.onrender.com) and production (https://funky-lobsters.onrender.com) run on Render (free plan),
  each with its own Neon database. Staging updates on every merge to `main`; production only on purpose: **Manual Deploy** in Render, or the **Deploy production** button in GitHub Actions (README, "Deploy").
  Both have `OPENROUTER_API_KEY` set. Which key is in use and how to swap it: README.md, "Deploy".

## Common commands

```bash
source .venv/bin/activate          # activate the project's Python environment
python manage.py runserver         # run locally at http://127.0.0.1:8000
python manage.py test              # run the automated tests
python manage.py makemigrations    # after changing models
python manage.py migrate           # apply migrations to the database in DATABASE_URL
```

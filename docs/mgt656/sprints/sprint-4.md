# Sprint 4: Final sprint

**Team:** funky-lobsters · **Dates:** Dec 3 to Dec 11, 2026 ·
**Staging:** https://funky-lobsters-staging.onrender.com · **Production:** https://funky-lobsters.onrender.com

## Sprint goal

Turn Prospect into the tool Kyle suggested in his Sprint 1 feedback: one place that **aggregates jobs at young startups**
that MBA students wouldn't find on their own, keeps them current every day, and makes them quick to judge, save and
track. Fix what Sprint 3 left broken ("For you", the slow Jobs page), finish the design follow-ups, and put everything
on production before the A/B run.

## What shipped

30 pull requests merged, 26 issues closed.

- **A startup scout instead of a hand-made list** ([#108](https://github.com/funky-lobsters/startup-job-tracker/issues/108); PRs [#143](https://github.com/funky-lobsters/startup-job-tracker/pull/143), [#148](https://github.com/funky-lobsters/startup-job-tracker/pull/148)). Every morning a GitHub Action reads YC's directory of
  hiring startups and asks the AI (with web search) for startups that just raised a pre-seed, seed or Series A round.
  Our code keeps a startup only if it has at least one open business role on a job board we can read, or on its own
  careers page, which the AI reads in an invisible browser and our code checks line by line. Production went from
  8 real startups to 79 in three days (89 listed, of which 10 are the old demo companies, [#90](https://github.com/funky-lobsters/startup-job-tracker/issues/90)).
- **"For you" works and recommends real jobs** that fit the student's own description of their search
  ([#91](https://github.com/funky-lobsters/startup-job-tracker/issues/91), [#113](https://github.com/funky-lobsters/startup-job-tracker/issues/113); PRs [#151](https://github.com/funky-lobsters/startup-job-tracker/pull/151), [#114](https://github.com/funky-lobsters/startup-job-tracker/pull/114)), with one-tap edits to "My search" ([#140](https://github.com/funky-lobsters/startup-job-tracker/issues/140), PR [#142](https://github.com/funky-lobsters/startup-job-tracker/pull/142)) and a guided
  first step after sign-up ([#131](https://github.com/funky-lobsters/startup-job-tracker/issues/131), PR [#147](https://github.com/funky-lobsters/startup-job-tracker/pull/147)).
- **Faster, clearer job pages:** 30 jobs per page, the Jobs page went from about 1.2 s and 540 KB to about 0.2 s and
  70 KB ([#99](https://github.com/funky-lobsters/startup-job-tracker/issues/99), PR [#138](https://github.com/funky-lobsters/startup-job-tracker/pull/138)); "At a glance" AI summaries ([#111](https://github.com/funky-lobsters/startup-job-tracker/issues/111), PR [#112](https://github.com/funky-lobsters/startup-job-tracker/pull/112)); better role sorting with
  Finance, Growth / Marketing and Sales / BD ([#95](https://github.com/funky-lobsters/startup-job-tracker/issues/95), PR [#152](https://github.com/funky-lobsters/startup-job-tracker/pull/152)); an Industry filter and the mood-board design on
  every page ([#109](https://github.com/funky-lobsters/startup-job-tracker/issues/109), PR [#110](https://github.com/funky-lobsters/startup-job-tracker/pull/110); [#92](https://github.com/funky-lobsters/startup-job-tracker/issues/92), PRs [#156](https://github.com/funky-lobsters/startup-job-tracker/pull/156), [#157](https://github.com/funky-lobsters/startup-job-tracker/pull/157)).
- **Bugs found in our Dec 6 click-through, fixed:** Save keeps your place ([#116](https://github.com/funky-lobsters/startup-job-tracker/issues/116), PR [#126](https://github.com/funky-lobsters/startup-job-tracker/pull/126)), the
  Location filter groups every spelling of a city and skips words that aren't places ([#117](https://github.com/funky-lobsters/startup-job-tracker/issues/117), [#132](https://github.com/funky-lobsters/startup-job-tracker/issues/132); PRs [#127](https://github.com/funky-lobsters/startup-job-tracker/pull/127), [#135](https://github.com/funky-lobsters/startup-job-tracker/pull/135)), "All jobs" keeps your filters ([#130](https://github.com/funky-lobsters/startup-job-tracker/issues/130), PR [#145](https://github.com/funky-lobsters/startup-job-tracker/pull/145)),
  logged-out pages explain themselves ([#129](https://github.com/funky-lobsters/startup-job-tracker/issues/129), PR [#146](https://github.com/funky-lobsters/startup-job-tracker/pull/146)), Saved jobs is easy to find ([#139](https://github.com/funky-lobsters/startup-job-tracker/issues/139), [#158](https://github.com/funky-lobsters/startup-job-tracker/issues/158); PRs [#141](https://github.com/funky-lobsters/startup-job-tracker/pull/141), [#159](https://github.com/funky-lobsters/startup-job-tracker/pull/159)),
  and small visual fixes ([#96](https://github.com/funky-lobsters/startup-job-tracker/issues/96), [#97](https://github.com/funky-lobsters/startup-job-tracker/issues/97), [#128](https://github.com/funky-lobsters/startup-job-tracker/issues/128); PRs [#153](https://github.com/funky-lobsters/startup-job-tracker/pull/153), [#122](https://github.com/funky-lobsters/startup-job-tracker/pull/122), [#144](https://github.com/funky-lobsters/startup-job-tracker/pull/144)).
- **Accounts and reliability:** forgot password by email ([#118](https://github.com/funky-lobsters/startup-job-tracker/issues/118), PR [#124](https://github.com/funky-lobsters/startup-job-tracker/pull/124)), a limit on wrong-password attempts plus
  HSTS ([#120](https://github.com/funky-lobsters/startup-job-tracker/issues/120), PR [#123](https://github.com/funky-lobsters/startup-job-tracker/pull/123)), custom 404 / 500 pages ([#119](https://github.com/funky-lobsters/startup-job-tracker/issues/119), PR [#121](https://github.com/funky-lobsters/startup-job-tracker/pull/121)), and a 30-second limit on the job import when the site
  wakes up ([#69](https://github.com/funky-lobsters/startup-job-tracker/issues/69), PR [#150](https://github.com/funky-lobsters/startup-job-tracker/pull/150)).
- **Technical challenge:** items 6 (measured performance), 7 (the scout: AI web search and outside data on a schedule)
  and 8 (browser tests and accessibility checks in CI, [#125](https://github.com/funky-lobsters/startup-job-tracker/issues/125), PR [#133](https://github.com/funky-lobsters/startup-job-tracker/pull/133)) in [`technical.md`](../technical.md).

Production gets the final build of `main` (this report included) before Kyle's A/B window and then stays on it;
`commit` on [`/health/`](https://funky-lobsters.onrender.com/health/) shows which build is live.

## What works on staging now

No login needed:
- **[Jobs](https://funky-lobsters-staging.onrender.com/jobs/):** real jobs at young startups, 30 per page, with search and Industry / Role / Stage / Location
  filters. Filter by **Strategy** for roles like Founder's Associate or Chief of Staff; the orange **YC S26 / F26** tags
  mark startups from YC's latest batches. A job page shows "At a glance" and **Apply** opens the original posting.
- **[Companies](https://funky-lobsters-staging.onrender.com/companies/):** every startup with its stage, industry and open jobs. A job read from a startup's own
  careers page says so, e.g. [COUNT](https://funky-lobsters-staging.onrender.com/companies/39/).
- [`/26fd193`](https://funky-lobsters-staging.onrender.com/26fd193) and [`/26fd193/stats`](https://funky-lobsters-staging.onrender.com/26fd193/stats) work, now with a per-day breakdown (`days`).

After logging in (grader accounts: see the submission notes): describe your search in a sentence on
**[Profile](https://funky-lobsters-staging.onrender.com/profile/)**, see matches first on Jobs and in **[For you](https://funky-lobsters-staging.onrender.com/recommendations/)**, **Save** jobs and track them in
**[Saved jobs](https://funky-lobsters-staging.onrender.com/tracker/)**.

**Known problems:** the 10 fake demo companies still show next to the real ones ([#90](https://github.com/funky-lobsters/startup-job-tracker/issues/90)), and some YC startups list long
location strings like "CA, US / TX, US / Remote (US)" ([#149](https://github.com/funky-lobsters/startup-job-tracker/issues/149)).

## A/B test: Kyle's daily traffic

Kyle's bot visits our production A/B page ([`/26fd193`](https://funky-lobsters.onrender.com/26fd193)) daily. We cleaned our own test visits out of it on
Dec 2; the first bot visits arrived on Dec 5. Live numbers are on [`/26fd193/stats`](https://funky-lobsters.onrender.com/26fd193/stats): totals, a breakdown by
traffic source (`sources`) and by day (`days`, the day of each visitor's first visit, New Haven time).

**By day (as of Dec 10):**

| Day | kudos: clicks / visitors | thanks: clicks / visitors |
|---|---|---|
| Dec 5 | 42 / 52 (81%) | 5 / 48 (10%) |
| Dec 6 | 50 / 61 (82%) | 6 / 39 (15%) |
| Dec 7 | 38 / 46 (83%) | 8 / 54 (15%) |
| Dec 8 | 38 / 48 (79%) | 0 / 52 (0%) |
| Dec 9 | 44 / 48 (92%) | 6 / 52 (12%) |
| Dec 10 (so far) | 35 / 44 (80%) | 4 / 42 (10%) |
| **Total** | **247 / 299 (83%)** | **29 / 287 (10%)** |

`preferred` is **kudos**, by a wide and steady margin every day. The 50/50 assignment holds (299 vs 287 visitors).

**Traffic sources:** every visit so far arrived without a `Referer` header, so all are counted as `direct`. Our source
tracking itself works: on staging, visits from `law.yale.edu` and `som.yale.edu` are recorded correctly.

**Our own test visits:** we haven't opened the production A/B page since the Dec 2 cleanup, so there are none of our
own test visits to delete; we keep all of Kyle's bot data. Production stays on this build through the A/B window.

## Working with agents

- **A separate review agent on every PR found real bugs we would have shipped.** The scout's PRs went through three
  reviews each. They caught a startup that could be listed under another company's job board (so its jobs showed
  twice), a slow careers page that would have closed all of a startup's jobs for good, and a "same title in two cities"
  case that lost a job. Each fix came with a test that was shown to fail on the old code.
- **What didn't work: two PRs merged 30 seconds apart.** Role sorting (#152) and the scout's second part (#148) each
  passed their own checks but both added a database change numbered `0009`, so the staging deploy failed. A teammate
  fixed `main` within the hour (#155). What we changed: before merging a PR that changes the database, we update it with
  `main` and rerun the tests, and we check Render after every merge.
- **We gave the agent the "why", not a spec.** Asking for "the startups you can't find normally, looked up through
  OpenRouter, not a hard-coded list" led to a different design (YC + news search + careers pages) than the issue we had
  written, and a better one for our users.

## Backlog changes

- **For the final submission (Dec 18):** remove the fake demo companies ([#90](https://github.com/funky-lobsters/startup-job-tracker/issues/90)) and tidy long location labels
  ([#149](https://github.com/funky-lobsters/startup-job-tracker/issues/149)), both after the A/B window, plus `retrospective.md`.
- **Covered by the scout, to close:** [#94](https://github.com/funky-lobsters/startup-job-tracker/issues/94) (more early-stage startups, refreshed daily) and most of [#30](https://github.com/funky-lobsters/startup-job-tracker/issues/30) (real
  startups from lists and careers pages); a Crunchbase export can still be added with `import_companies`.
- **Not started, to decide:** the Profile and Tracker makeovers ([#98](https://github.com/funky-lobsters/startup-job-tracker/issues/98), [#93](https://github.com/funky-lobsters/startup-job-tracker/issues/93)); both pages already work in the new design.
- **Small scout follow-ups** (from its last review): catch one-word job titles on Notion / Workable pages, and close the
  jobs of a careers page that has been gone for several days.

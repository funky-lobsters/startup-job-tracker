# Kyle's daily A/B traffic

- **Date:** 2026-12-07
- **Who:** Benjamin (with Claude Code)
- **Status:** decided by Benjamin, waiting for the team's OK before it goes into `docs/context/course-requirements.md`

## What we know

- Kyle sends bot traffic to our **production** A/B page every day, and it clicks the buttons.
  Kyle's requirements repo still only mentions one run after Sprint 4, so this came from class.
- We collect that data and **report it to Kyle in the sprint report** (`docs/mgt656/sprints/sprint-4.md`).
- **We don't delete production A/B data any more.** The old plan (Sprint 3 report, and the addendum in
  `docs/context/course-requirements.md`) said to delete test visits before the run. That would also delete Kyle's data.
  Instead: none of us opens the production A/B page.
- On Dec 7, production had 225 visitors since the Dec 2 cleanup: kudos 100 clicks out of 124 (81%), thanks 13 out of 101 (13%).
- All of them are counted as `direct` (no `Referer` header). Source tracking works on staging, so the bot
  probably isn't sending a referrer yet.
- `/26fd193/stats` now also has a `days` key with the counts per day (branch `story/ab-daily-stats`).

## Open questions

1. Ask Kyle: is the bot supposed to send a referrer (Law School, SOM, third site)? So far we see none.
2. Does Kyle want the numbers in a specific format, or is the sprint report enough?
3. The addendum in `docs/context/course-requirements.md` still says to purge test visits. Does the team agree to change it?

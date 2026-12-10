# Kyle's daily A/B traffic

- **Date:** 2026-12-07
- **Who:** Benjamin (with Claude Code)
- **Status:** decided by Benjamin, waiting for the team's OK before it goes into `docs/context/course-requirements.md`

## What we know

- Kyle sends bot traffic to our **production** A/B page every day, and it clicks the buttons.
  Kyle's requirements repo still only mentions one run after Sprint 4, so this came from class.
- We collect that data and **report it to Kyle in the sprint report** (`docs/mgt656/sprints/sprint-4.md`).
- **We keep Kyle's bot data.** Kyle's rules say to delete *our own* test visits before the run. We haven't opened the
  production A/B page since the Dec 2 cleanup, so there are none to delete. Don't wipe production A/B data wholesale:
  that would also delete Kyle's data. Keep staying off the production A/B page.
- On Dec 7, production had 225 visitors since the Dec 2 cleanup: kudos 100 clicks out of 124 (81%), thanks 13 out of 101 (13%).
- All of them are counted as `direct` (no `Referer` header). Source tracking works on staging, so the bot
  probably isn't sending a referrer yet.
- `/26fd193/stats` now also has a `days` key with the counts per day (PR #137, branch `story/136-ab-daily-stats`).

## Open questions

1. Ask Kyle: is the bot supposed to send a referrer (Law School, SOM, third site)? So far we see none.
2. Does Kyle want the numbers in a specific format, or is the sprint report enough?
3. Ask Kyle: should the daily traffic stay in our data for his reading of `preferred` after the final run (after
   Sprint 4), or should we clear it before that run? Daily traffic so far mostly prefers kudos (about 240 visitors), so
   if the final run prefers thanks, the old data could outvote it and show the wrong answer.
4. The addendum in `docs/context/course-requirements.md` still says to purge test visits. Does the team agree to
   reword it to "delete only our own test visits; keep Kyle's bot data"?

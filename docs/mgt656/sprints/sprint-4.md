# Sprint 4: Final sprint

**Team:** funky-lobsters · **Dates:** Dec 3 to Dec 11, 2026 ·
**Staging:** https://funky-lobsters-staging.onrender.com · **Production:** https://funky-lobsters.onrender.com

> Draft. The A/B section is started; the other sections are filled in before the Dec 11 deadline.

## Sprint goal

_To fill in._

## What shipped

_To fill in._

## What works on staging now

_To fill in._

## A/B test: Kyle's daily traffic

Kyle's bot has visited our production A/B page ([`/26fd193`](https://funky-lobsters.onrender.com/26fd193)) every day
since we cleaned our own test visits out of it on Dec 2. Live numbers are on
[`/26fd193/stats`](https://funky-lobsters.onrender.com/26fd193/stats): totals, a breakdown by traffic source
(`sources`) and, new this sprint, a breakdown by day (`days`, the day of each visitor's first visit in New Haven time).

**Totals as of Dec 7, 2026:**

| Button | Visitors (impressions) | Clicks | Click rate |
|---|---|---|---|
| kudos | 124 | 100 | 81% |
| thanks | 101 | 13 | 13% |

`preferred` is **kudos**, by a wide margin.

**Traffic sources:** so far every visit arrived without a `Referer` header, so all of them are counted as `direct`.
Our source tracking itself works: on staging, visits from `law.yale.edu` and `som.yale.edu` are recorded correctly.

**By day:** _to fill in from the `days` key once it is live on production._

**We no longer delete A/B data before the final run.** Our Sprint 3 plan was to delete test visits from production
before the run. Because Kyle's bot visits every day and we report that data, we keep all of it and stay off the
production A/B page ourselves.

## Working with agents

_To fill in._

## Backlog changes

_To fill in._

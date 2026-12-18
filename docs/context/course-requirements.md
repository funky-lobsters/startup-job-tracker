# MGT 656 Team Project: Course Requirements

## Source of truth: Kyle's requirements repo

The course requirements live in Kyle's repo, which he updates over time:

**https://github.com/yale-mgt-656-fall-2026/project-requirements** (the `README.md` file)

We don't keep a copy here, so there's nothing to go stale. **Every agent must read the live version before doing any work:**

```bash
curl -fsSL https://raw.githubusercontent.com/yale-mgt-656-fall-2026/project-requirements/main/README.md
```

(This works on laptops and in cloud sessions. `gh api` can't read that repo from a cloud session, so use `curl`.)

It covers: timeline and deadlines, the required items, the technical challenge, how we work (project board, backlog, sprints, PRs),
the `docs/mgt656/` folder and report formats, the A/B test page spec, hosting, what to submit, and grading.

Rules for agents:
- Treat its Required list and A/B test spec as hard acceptance criteria. Verify each against the running app, not just the code.
- If it conflicts with anything in this repo (including `course-sprints.md` or the addendum below), **Kyle's repo wins**.
  Point out the conflict to the teammate and offer to update our files.
- If you can't fetch it (no network), say so and don't guess the requirements from memory.
- Questions for Kyle go in the course's GitHub Discussions: https://github.com/orgs/yale-mgt-656-fall-2026/discussions

## Our team's facts (not in Kyle's repo)

- **Team nickname: `funky-lobsters` → A/B page at `/26fd193`, stats at `/26fd193/stats`.**
  Computed with `printf %s funky-lobsters | shasum` (never `echo`). Spelling confirmed from the course site.

## Addendum from class: traffic source tracking (DROPPED by Kyle, no longer graded)

> **Update 2026-12-16:** Kyle has removed traffic-source tracking from the requirements (told to the team by Benjamin;
> it is not in Kyle's repo). Only the A/B rules in Kyle's repo are graded now. Our page still records the source and
> `/stats` still shows `sources`; extra keys are allowed, so we left the code as it is. Kept below as history.

*Added by the team on 2026-11-04 from Kyle's announcement in class. It is not in Kyle's requirements repo yet. When Kyle adds it there, his version wins and this section should be updated or removed.*

Kyle will send bot traffic to our A/B page from **three sources**: the Law School, SOM, and a third one (name not remembered; confirm with Kyle). It is **graded**: we must work out where each visitor came from, using the HTTP **`Referer`** header (the address of the page that linked to us; the header name is misspelled in the HTTP standard). Kyle said to ask our AI how to do it, and that it should be fairly easy.

Our interpretation (acceptance criteria for the A/B page story):

- On a visitor's **first** visit to `/26fd193` (the same moment the impression is counted), store with the impression:
  - the raw `Referer` header value (empty if missing), and
  - the derived **source**: the referrer's host name, e.g. `law.yale.edu`, `som.yale.edu`, or `direct` if there was no Referer.
  - Don't hard-code a list of three: record whatever host arrives, so the unknown third source is counted automatically.
- A visitor's click belongs to that visitor's source. **Never** take the source from the click request: its Referer is our own page.
- Reloads and the redirect after a click must not overwrite the stored source (same rule as impressions).
- `/26fd193/stats` keeps the `preferred` key exactly as specified and adds a breakdown by source (extra keys are allowed), e.g.:

```json
{"preferred": "kudos",
 "kudos": {"impressions": 212, "clicks": 63},
 "thanks": {"impressions": 207, "clicks": 21},
 "sources": {
   "law.yale.edu": {"kudos": {"impressions": 80, "clicks": 30}, "thanks": {"impressions": 78, "clicks": 9}},
   "som.yale.edu": {"kudos": {"impressions": 70, "clicks": 20}, "thanks": {"impressions": 69, "clicks": 7}},
   "direct":       {"kudos": {"impressions": 62, "clicks": 13}, "thanks": {"impressions": 60, "clicks": 5}}
 }}
```

- Tests cover: Referer from two different sites, a missing Referer (`direct`), a reload with a different Referer (source unchanged), and a click (source unchanged).
- Test visits count here too: purge them from production before the run.

Open questions to confirm with Kyle (update this addendum when answered):
1. Exactly how is it graded? Does he read a key from `/stats` (and what name/format), or something else?
2. What is the third source (besides the Law School and SOM)?
3. Is it the same bot run as the A/B run after Sprint 4, or a separate one? When?
4. Should the source be the host name (`law.yale.edu`) or a school label (`Law School`)?

## Addendum from class: agent review instead of teammate review

*Added by the team on 2026-11-16 (Benjamin) from what Kyle said in class. It is not in Kyle's requirements repo or on the course site yet.*

- The course site (`course-sprints.md`) says every PR gets a **teammate review**. Kyle's requirements repo calls teammate review
  "the very best practice" and allows a change to skip review with a short note. Kyle said in class that it's fine for our
  **agents to do the review**.
- **Our rule** (see CLAUDE.md, "Working rules"): every PR is reviewed by a **separate agent** that did not write the code
  (`/review-pr`), and the **person running it (can be the author) confirms with a yes** before the review is posted and the PR merged. GitHub requires the
  automatic checks (`tests`, `secrets`) to pass before merging; it no longer requires a teammate approval.
- Each such PR's review says *"Reviewed by a separate agent, confirmed by <name>"*, which also covers Kyle's "leave a short note" rule.
- PRs merged before 2026-11-16 (#37, #38, #40, #47) each have a real teammate approval, so Sprint 2's "teammate review" item is met.

Open question: get Kyle's OK in writing (course GitHub Discussions) and update this addendum with the link.

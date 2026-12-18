# Retrospective

**Team:** funky-lobsters (Prospect, a job board for jobs at young startups) · **Nov 3 to Dec 18, 2026**

## What went well

- **We shipped a real product by directing AI agents.** We wrote the user stories, made the product decisions and
  reviewed every change, and the agents wrote the code. Prospect lists real jobs at 107 young startups
  and funds, refreshed every day by our startup scout (YC's directory plus AI web search). Students describe their
  search in a sentence and see their best matches first. Every change went through a pull request, 667 automated tests,
  a secrets scan and browser tests before it reached staging.
- **A separate review agent on every PR caught real bugs before users did:** closed jobs still showing in "For you",
  jobs listed twice, and a slow careers page that would have closed all of a startup's jobs. Each fix came with a test.
- **Kyle's Sprint 1 feedback gave us focus.** Narrowing to "collect the startup jobs MBA students can't find on their own"
  shaped every later sprint, and the scout replaced our hand-made list of 8 startups.
- **The A/B page was right on the first try.** We wrote Kyle's spec into the agent's instructions before building it,
  and it never needed fixing.

## What we would do differently

- **Show it to real students earlier.** We judged Prospect ourselves until our final class presentation, where
  classmates suggested our best idea yet: show the Yale alumni who work at each startup on its job page, and let
  students reach out to them. For an MBA student, a warm introduction is often worth more than the listing itself.
  Showing it to classmates in Sprint 2 would have given us that idea while there was still time to build it.
- **Put job quality first.** For a job board, trust in the listings matters most. We would spend more time making sure
  every listing is a real startup with a current posting before adding new features.
- **Fewer features, more polish.** We would pick the few things students need most and finish them fully, rather than
  adding more near the end.

## How our way of working with AI agents changed

- **From "write the code" to "here's the problem and who it's for."** Early on we gave the agent detailed specs. By
  Sprint 4 we explained the why ("startups students can't find on their own, not a hand-made list"), and the agent
  proposed a better design than the one we had written.
- **From trusting the agent to checking it.** We moved from teammate approvals to a separate review agent plus a human
  "yes", asked for screenshots at phone and laptop size before approving anything visual, and had the AI answer in a
  fixed format that our code checks, so it can never show a job that doesn't exist.
- **The agent became our project manager too.** `/next` told each of us what was waiting, what was due and what to do
  first, which kept five busy people in step without extra meetings.

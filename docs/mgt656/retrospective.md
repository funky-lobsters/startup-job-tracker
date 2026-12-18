# Retrospective

**Team:** funky-lobsters (Prospect, jobs at young startups for MBA students) · **Nov 3 to Dec 18, 2026**

## What went well

- **We shipped a real product by directing AI agents.** We wrote the user stories, made the product decisions and
  reviewed every change; the agents wrote the code. By Dec 11 our daily startup scout listed jobs at 107 young startups
  and funds, up from a hand-made list of 8.
- **From Sprint 2 on, a separate review agent checked every PR and caught real bugs before users did,** such as
  closed jobs still showing in "For you" and jobs listed twice. Every change also had to pass automated tests and a
  secrets scan (667 tests and browser tests by the end).
- **The A/B page was right on the first try,** because we wrote Kyle's spec into the agent's instructions first.

## What we would do differently

- **Show it to real students earlier.** At our final presentation, classmates suggested our best idea yet: show the
  Yale alumni who work at each startup and let students reach out to them. Showing it in Sprint 2 would have left time
  to build it.
- **Put job quality first.** For a job board, trust matters most: every listing should be a real startup with a
  current posting before we add features.
- **Fewer features, more polish.** Finish the few things students need most, rather than adding more near the end.

## How our way of working with AI agents changed

- **From specs to the "why".** Once we explained the problem and who it was for, the agent proposed a better design
  than the one we had written.
- **From trusting to checking.** We added a separate review agent plus a human "yes", phone and laptop screenshots
  before approving anything visual, and AI answers in a fixed format our code checks.
- **The agent became our project manager.** `/next` showed each of us what was waiting and what to do first.

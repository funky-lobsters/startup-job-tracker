# Retrospective

**Team:** funky-lobsters (Prospect, jobs at young startups for MBA students) · **Nov 5 to Dec 18, 2026**

## What went well

- **We shipped a real product by directing AI agents.** We wrote the user stories, made the product decisions and
  reviewed every change; the agents wrote the code. By Dec 11 our daily startup scout listed jobs at 107 young startups
  and funds, up from a hand-made list of 8.
- **From Sprint 2 on, a separate review agent checked every PR and caught real bugs before users did,** such as
  closed jobs still showing in "For you" and jobs listed twice. Every change also had to pass automated tests and a
  secrets scan (667 tests and browser tests by the end).
- **The A/B page was right on the first try,** because we wrote Kyle's spec into the agent's instructions first.

## What we would do differently

- **Talk to customers before building.** We started from an idea we liked and built what we pictured. We should have
  interviewed MBA students about their pain points first, tested rough versions with them, and run design sprints, not
  just build sprints. The proof: at our final presentation, classmates suggested our best idea yet, showing the Yale
  alumni who work at each startup so students can reach out to them. We could have heard that in week one.
- **Put job quality first.** For a job board, trust matters most: every listing should be a real startup with a
  current posting before we add features.
- **Fewer features, more polish.** Finish the few things students need most, rather than adding more near the end.

## How our way of working with AI agents changed

- **From specs to the "why".** Once we explained the problem and who it was for, the agent proposed a better design
  than the one we had written.
- **From human approvals to layered agent checks.** At first a teammate had to approve every pull request. Once we saw
  how capable the agents were, a separate agent reviewed each one instead, with a human "yes" before merging, on top of
  automated tests, a secrets scan, browser tests, and phone and laptop screenshots for anything visual. We kept several
  independent checks and moved much faster.
- **From one person's bottleneck to continuous delivery.** Early on, only one teammate could deploy production, because
  Render's free plan allows one account, so every release waited on them. We added a **Deploy production** job in
  GitHub (PR #107) that our agents could run themselves once staging checked out. Changes then flowed from merge to
  staging to production without waiting on anyone.
- **The agent became our project manager.** `/next` showed each of us what was waiting and what to do first.

# Handoff: Prospect visual redesign (direction 2a)

## Overview
Prospect is a job board and application tracker for Yale MBA students looking for jobs at startups and VC funds. The app's functionality and Django templates already exist. This handoff is the **visual layer only**: home page (logged out), job list, job page and phone layouts.

The chosen direction is **2a, "The view, with house colours"**:
- **Home:** a full-width Golden Gate photo with a white sheet (28px top corners) rising over it.
- **Job list:** a New York skyline photo as a full-bleed background layer behind the same white sheet, with one job per row.
- **Job page:** a banner tinted in the company's own logo colour.
- **Accent:** Yale blue marks selection and links. Main buttons are black.

## About the design files
`Prospect Directions.dc.html` is a **design reference built in HTML**, not production code. Open it in a browser. The section titled **"2a: the view, with house colours"** (top of the file) is the spec. Ignore "Turn 1" (1a/1b/1c, earlier explorations) and "Job list, option 2".

Recreate the designs in the existing **Django templates + Pico CSS** codebase. Use plain HTML and CSS, with no React and no heavy JS. The reference file uses inline styles and a small JS runtime only because of how it was authored. In the app, move styles into a project stylesheet that overrides Pico's CSS variables and adds a few component classes.

## Fidelity
**High fidelity.** Colours, type, spacing, radii and layout are final. Recreate them closely. Job data, logos and copy in the file are sample content.

## Design tokens

### Colours
| Token | Hex | Use |
|---|---|---|
| ink | `#0B0D10` | Text, primary buttons, icons |
| grey | `#5F646B` | Secondary text (5.9:1 on white) |
| border | `#E3E6EA` | Card and input borders, dividers |
| border-strong | `#D5D9DE` | Secondary button and phone search borders |
| well | `#F4F6F9` | Sidebar background, neutral tag fill, search well |
| filter-panel | `#EEF3F8` | Background of filter panel on job list |
| filter-divider | `#CFD9E5` | Vertical dividers inside filter panel |
| yale-blue | `#00356B` | Selected filter chips, filter group labels, links, active nav item, "Saved" state |
| up-green | `#1A7F4B` | "▲ n open" in the Hiring now ticker |
| live-dot | `#1E9E5A` | 8px dot before "Hiring now" |
| white | `#FFFFFF` | Page and card background |

**Company tints** (house colours): each company has one light tint taken from its logo, stored per company. Use it for the logo block on job rows and cards, the job page banner and the ticker logo tiles. Never use it for text or tags. Sample values:
Ramp `#F1F7C9` · Mercury `#E8EDF3` · Lerer Hippeau `#FDEDE6` · Plaid `#EEEEEE` · Notion `#F3F2EF` · Hebbia `#E6EFFC` · Linear `#ECEFF5` · Retool `#F4F0EA`.
Rule: lightness of about 93–97% and low saturation, so that `#0B0D10` text always passes 4.5:1 on top. Add a `brand_tint` field to the Company model (hex string) with a fallback of `#F4F6F9`.

Application status pills (Saved, Applied, Interviewing, Offer, Rejected) are the only other coloured pills. Keep these from the existing draft.

### Typography
- Headlines: **Inter Tight** 700, negative tracking. Body text: **Inter** 400/500/600. Load both from Google Fonts with weights Inter Tight 500/600/700 and Inter 400/500/600.

| Role | Font | Size / line-height | Tracking |
|---|---|---|---|
| Home hero (desktop) | Inter Tight 700 | 88px / 0.94, centred, max-width 900px | -0.05em |
| Home hero (phone) | Inter Tight 700 | 38px / 0.98 | -0.045em |
| Page title ("Startup jobs") | Inter Tight 700 | 48px / 1 | -0.045em |
| Job page title | Inter Tight 700 | 56px / 0.98 (phone 32px / 1.02) | -0.045em |
| Section title ("Latest jobs", "About the job") | Inter Tight 700 | 36px / 1 (job page 28px) | -0.04em / -0.03em |
| Company name on job page banner | Inter Tight 700 | 30px | -0.03em |
| Job title in rows and cards | Inter Tight 700 | 18–19px / 1.2 | -0.015em |
| Company name in cards | Inter Tight 600–700 | 15px | 0 |
| Wordmark "Prospect" | Inter Tight 700 | 20–22px | -0.04em |
| Body | Inter 400 | 17px / 1.65 (job description), 16–18px / 1.5 (intro) | 0 |
| Secondary / meta | Inter 400 | 13–14px, colour grey | 0 |
| Tags | Inter 500 | 12–13px | 0 |
| Buttons | Inter 600 | 15px | 0 |

Sentence case everywhere. Plain words: "Save job", "Apply on company site", "Search".

### Radii
- Buttons, inputs inside the filter panel, nav items, logo tiles (small): **10px**
- Large search input: 14px; search well: 20px
- Cards, job rows, filter panel, app content panel: **16px**
- Logo tiles: 44px tile → 11px; 52px → 13px; 104px → 26px (about 25% of size)
- Big boxes, job page banner, the white sheet over photos (**top corners only**): **28px**
- Pills and tags: 999px

### Spacing and shadows
- Base unit 4px; common gaps 6, 8, 10, 12, 16, 20, 24, 28, 32, 40, 56, 64.
- Floating top nav (home): `box-shadow: 0 8px 30px rgba(0,0,0,0.15)`.
- No other shadows on cards; borders do the work.

## Photo rules
- Photos are **full-bleed background layers**. They run to the edges of their area, and the photo itself never has visible rounded corners. A white sheet with `border-radius: 28px 28px 0 0` overlaps the bottom of the photo by **28px** (`margin-top: -28px; position: relative`).
- **No text directly on a photo.** Anything over a photo (the top nav on home) sits on a white surface.
- **Home:** Golden Gate Bridge and the Bay. This is the signature photo and appears **only on the home page** (as its big hero), so Home stays unique. Source used: `https://images.unsplash.com/photo-1501594907352-04cda38ebc29` (Unsplash, credit the photographer). Desktop: photo area 640px tall, `background-size: cover; background-position: center 50%`. Phone: photo about 360px tall at the top.
- **Job list:** New York skyline, `https://images.unsplash.com/photo-1496442226666-8d4d0e62e6e9`. Photo area 240px tall, cover, `center 55%`, spanning the main column only (not the sidebar).
- Set a fallback `background-color` behind each photo (home `#B9A58A`, job list `#7F95B0`).
- Self-host the photos at about 2400px wide (WebP) rather than hot-linking Unsplash.
- Small credit under the content: "Photo: Golden Gate Bridge and the Bay, Unsplash" (12px, grey).

### The rule: every page opens with a photo header (issue #92)
Every page keeps its own layout but opens with a photo band, exactly like the Job list: the photo across the main column (240px tall on laptops and tablets, 160px on phones), then the white sheet with 28px top corners rising 28px over it, and the photo credit at the bottom of the sheet. On job and company pages the company header (logo on its house colour, name, tags) sits inside the white sheet, under the photo.

**Exceptions:** Home keeps its own big hero. The A/B test page `/26fd193` keeps its own layout and is never changed (it is graded). The 404 and 500 pages stay plain.

**Where it lives (no copy-paste per page):**
- `core/photos.py`: `PHOTOS` lists the photos we have (files, alt text, credit, framing); `PAGE_PHOTOS` says which page (by URL name) shows which photo.
- `templates/includes/page_photo.html` draws the photo band; `templates/includes/photo_credit.html` the credit line. `templates/base.html` adds both to every page listed in `PAGE_PHOTOS`. The CSS is `.page-photo` in `static/css/prospect.css` (section 11).

**Which page shows which photo today:** the New York skyline on every page with a photo band (Jobs, job pages, Companies, company pages, For you, Saved jobs, Profile / My search, Log in, Sign up and the password-reset pages). The Golden Gate is reserved for the Home hero. New photos can be given to individual pages later (see "To add a new photo" below).

**To add a new photo:**
1. Pick a photo on Unsplash under the free **Unsplash License** (not Unsplash+, which has its own paid licence), or one the team took itself. Wide landscapes work best: the band crops the photo to a strip.
2. Save two WebP files in `static/img/`: the photo at about 2400px wide, and a 1200px-wide copy named `<name>-1200.webp` (phones load only the small one). Never hot-link `images.unsplash.com`.
3. Add one entry to `PHOTOS` in `core/photos.py`: both file names, the alt text (what the photo shows, for screen readers), the photo's title, the photographer's name and Unsplash profile link, the photo's Unsplash page, which part to keep in view (`position`, e.g. `center 55%`) and a background colour close to the photo's main colour (shown while it loads).
4. Point pages at it in `PAGE_PHOTOS`. A new page gets a photo by adding its URL name there.

**Credit:** the Unsplash License doesn't require a credit, but we always show one: "Photo: <title> by <photographer> on Unsplash", linking to the photographer's profile and the photo's page.

## Screens

### 1. Home (logged out), desktop 1280+
Structure, top to bottom:
1. **Photo area** (640px, full width, Golden Gate). Inside, 24px from top and centred: a **floating white nav pill**, radius 16px, padding `8px 8px 8px 20px`, gap 40px, shadow as above. Contents: wordmark "Prospect"; links "Jobs", "Companies", "For you" (Inter 500 14px, gap 24px); "Log in" (text) and "Sign up" (black button, radius 10px, padding `9px 14px`).
2. **White sheet** (margin-top -28px, top radius 28px, padding `64px 64px 56px`, content centred):
   - H1 "Startup and VC jobs for Yale students".
   - Intro (18px, grey, max-width 520px, margin `20px 0 32px`): "Roles at early-stage startups and funds in one place, with a tracker for everything you apply to."
   - **Search**: a 760px well (`#F4F6F9`, 1px border, radius 20px, padding 8px) holding a white input (radius 14px, padding `15px 16px`, search icon 20px, placeholder "Search roles, companies or cities", 17px) and a black "Search" button (padding `17px 26px`, radius 12px).
   - **Role chips** (16px below): Product, Operations, Strategy, VC / Investing. Pills with 1px border, Inter 500 14px, padding `8px 14px`, gap 8px.
   - **Hiring now ticker** (64px below): full width, 1px top and bottom border. Left label "Hiring now" with an 8px green dot, separated by a 1px right border. Right: a continuously scrolling track (see Interactions). Each item: 36px tile in the company tint (radius 10px) with a 22px logo, company name (Inter Tight 600 15px), and "▲ 6 open" (Inter 500 13px, `#1A7F4B`, tabular figures). Items have padding `16px 24px` and 1px right dividers. Fade both edges with a mask gradient (0→6% and 94→100%).
   - **Latest jobs** (56px above): "Latest jobs" H2 on the left, "See all 128 jobs" link (Yale blue) on the right. Below, a 3-column grid (gap 12px) of cards: 1px border, radius 16px. Card top is a tint block (padding 14px) with a white logo tile (44px) plus company name and a one-line description (ellipsis). Card body (padding 16px): job title, then "City · posted" (13px grey) and a save icon on the right.
   - Photo credit line.

### 2. Home, phone (375)
- Photo at the top (about 360px). A white nav bar (radius 14px, 14px side margin): wordmark plus "Sign up" button.
- White sheet starts about 150px below the nav, with top radius 28px and padding 28px top. Contents: centred H1 (38px), search input (radius 14px, padding `13px 14px`), the ticker at full width (smaller: 30px tiles, padding `12px 16px`), then "Latest jobs" as a list (44px tinted logo tile, title in Inter Tight 600 15px, "Company · posted" in 13px grey).
- **Bottom tab bar**: Home, Jobs, Companies, For you, Tracker. 22px icons, labels 11px. Active item is Yale blue, others grey. 1px top border; padding `10px 0 22px`.

### 3. Job list, desktop (use "Job list, option 1")
- **Two columns:** sidebar 220px plus main column (flex 1).
- **Sidebar** (full height, `#F4F6F9`, 1px right border, padding `24px 14px`): wordmark, then nav items (icon 20px plus label, Inter 500 15px, padding 10px, radius 10px). Active item ("Jobs") has a white background and Yale blue text and icon. The sidebar is **not** pushed down by the photo.
- **Main column:** New York photo 240px tall, then a white sheet (margin-top -28px, top radius 28px, padding `32px 36px 28px`, gap 16px) containing:
  - A header row with "Startup jobs" (48px) on the left and "38 roles · Newest first" (14px grey) on the right.
  - **Filter panel** (`#EEF3F8`, radius 16px, padding 8px, gap 8px):
    - A white search input (1px border `#DCE4EE`, radius 10px, padding `11px 14px`).
    - A row of filter groups, each with a label in Inter 600 12px Yale blue: **Role** (chips: Product, Operations, Strategy, VC / Investing), **Stage** (chip or dropdown), **Location** (dropdown chip "Anywhere ▾").
    - Selected chip: Yale blue fill and border, white text. Unselected: white fill, `#E3E6EA` border. Groups are separated by 1px × 20px dividers.
  - **Job rows**: one job per row, a vertical stack with 8px gap. Each row is a CSS grid: `76px | minmax(0,1.15fr) | minmax(0,1fr) | 92px | 38px`, gap 20px, padding-right 14px, 1px border, radius 16px, overflow hidden.
    - Col 1: logo block filling the full row height in the **company tint**, centred white logo tile 44px.
    - Col 2: job title (Inter Tight 700 18px), then "**Company** · description" (14px grey, company in ink 600). The description wraps; don't truncate it.
    - Col 3: tags (stage, role type, location) as neutral pills (`#F4F6F9` fill, Inter 500 12px, padding `4px 10px`). **Tags are never tinted.**
    - Col 4: posted date (13px grey, right-aligned).
    - Col 5: Save button, 38×38, radius 10px, 1px border, bookmark icon. Saved state: Yale blue fill with a white filled icon.
- Below 900px: hide the tags column, and move the posted date under the company line.

### 4. Job page, desktop
- Same sidebar. The main panel is white, radius 20px, 1px border, padding `12px 12px 56px`, inside the grey shell (shell padding `10px 10px 10px 0`).
- **Banner** (company tint fill, radius 28px, padding `28px 32px`, vertical gap 56px):
  - Top row: "← All jobs" on the left, "ramp.com ↗" on the right (Inter 500 14px).
  - Bottom row: a 104px white logo tile (radius 26px, padding 16px), then the company name (Inter Tight 700 30px) and "Description · Stage · Location" (16px).
- **Body** grid `minmax(0,1fr) 300px`, gap 48px, padding `36px 24px 0`:
  - Left: H1 job title (56px), then tags (role type, location, stage, as outline pills) and "Posted 2 days ago" (grey), then "About the job" (H2 28px) and the description (17px / 1.65, max-width 640px).
  - Right: action card (1px border, radius 16px, padding 20px, gap 10px), aligned to the top and **sticky** (`position: sticky; top: 24px`):
    - "Apply on company site ↗": black, full width, padding 14px, radius 10px. Opens the apply link in a new tab.
    - "Save job": outline, full width.
    - Helper text (13px grey): "Saved jobs go to your tracker, so you can move them to Applied once you've sent it." The word "tracker" is a Yale-blue link.

### 5. Job page, phone
- Tint banner card (12px page margin, radius 24px, padding 20px): "← Jobs" and a save icon, a 64px logo tile, company name and description.
- Then the title (32px), tags, posted date and "About the job".
- **Sticky bottom action bar** above the tab bar: square Save button (52×50) plus a black "Apply on company site" button (flex 1, radius 12px).

## Interactions and behaviour
- **Hiring now ticker:** pure CSS marquee. Render the item list twice in a flex track with `width: max-content` and `animation: prospect-ticker 45s linear infinite` (30s on phone), where `@keyframes prospect-ticker { from { transform: translateX(0) } to { transform: translateX(-50%) } }`. Pause on hover (`animation-play-state: paused`). Under `prefers-reduced-motion: reduce`, set `animation: none` and allow horizontal scroll. Items link to the company page. The "▲ n open" number is the count of open jobs for that company.
- **Save:** toggles saved state (icon fills; the row button turns Yale blue). It adds the job to the tracker as "Saved". Logged-out users go to sign up.
- **Filters:** chips toggle on and off (multiple selection within a group). Use plain GET query params so the Django view filters server-side. Clearing filters resets the params.
- **Hover:** job rows and cards get border `#D5D9DE`; black buttons go to `#24272C`; links underline (offset 3px).
- **Focus:** 2px Yale blue outline, 2px offset, on all interactive elements.
- **Links:** default ink with underline offset 3px. Accent links ("See all", "tracker", company name on the job page) are Yale blue.

## Responsive
- Breakpoints: phone up to 640px, tablet 641–1023px, laptop 1024px and up. Must work at 375px and 1280px.
- Below 1024px: the sidebar becomes the bottom tab bar (Home, Jobs, Companies, For you, Tracker).
- Home latest-jobs grid: 3 columns, then 2 (tablet), then a list (phone).
- The photo heights shrink on phone (home about 360px, job list about 160px), keeping the 28px sheet overlap.

## Data used (no new fields except brand_tint)
- Job: title, company, location, role type, posted date, apply link.
- Company: name, website, stage, location, description, logo, **brand_tint** (new).
- Ticker count: number of open jobs per company (computed).
- Don't design around salary, skills or team size.

## Icons
Simple 24×24 stroke icons (stroke width 1.7, round joins): search, bookmark, home, briefcase, building, star (For you), columns (Tracker), arrow up-right. Path data is in the `ic` and `navDef` objects in the logic class of `Prospect Directions.dc.html`. A set like Lucide matches this style.

## Assets
- Logos: the mock uses `https://www.google.com/s2/favicons?domain=<domain>&sz=128` as a stand-in. In production, store a proper square logo file per company.
- Photos: Unsplash URLs listed above; self-host them.
- Fonts: Inter Tight and Inter from Google Fonts.

## Files
- `Prospect Directions.dc.html`: the design reference. Open it in a browser; section "2a" at the top is the spec.
- `support.js`: the runtime needed to open the reference file. Don't port it.

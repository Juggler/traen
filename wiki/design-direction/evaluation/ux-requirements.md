# UI/UX requirements

The requirements a screen is held to; code and tests cite these IDs. They were the redesign's acceptance criteria (milestone
m003, approved 2026-10-03) and were trimmed to the final design on 2026-10-29: the Coach screen,
the coach sheet, the "Ask coach" entries and the held and readiness-rules lines are gone
([decisions](../../decisions.md) D3, D5 for the "Ask coach" entries, and D6's defaults), so UX-012 is retired and its ID is not reused. UX-019 (the
owner's approval gates) retired with the milestone; its open tasks, gate 3 among them, are in
`git show 2167f0f35:WORKLOG.md`, "Open items inherited from deleted docs".

## Experience intent

From the [brief](../traen-design-direction.txt): "the precision of a training instrument with the
photographic character of an endurance field guide."

The app should feel calm and confident. The athlete sees at once what matters now and can open the
detail that supports it. The same language serves tired eyes, brief visits and deeper analysis.

It is designed for the phone first; nearly all traffic is mobile. Numbers carry the hierarchy.
Photographs bring context, never decoration for its own sake. The plan's own words sit beside the
thing they are about.

## Requirements

| ID | Requirement | States or viewports | Evidence expected |
|---|---|---|---|
| UX-001 | **Palette.** Neutrals carry every screen. The orange accent marks only the primary action, selected states and one highlighted mark per chart. No orange background is larger than a primary button. Photographs are black and white with one small item in a muted tone of the accent orange (the image library's style); that item is part of the photograph, not an emphasis, and is exempt from this rule. | All screens | Evaluator; gallery |
| UX-002 | **Typography.** Screen titles are set in the condensed display face; body text and labels in the text face. Numbers use tabular figures, with the unit beside the figure. Module labels are in sentence case, with no all-caps label above each module (owner decision, 2026-10-03). Uppercase is reserved for screen titles and the wordmark. | All screens | Evaluator; a search for `text-transform: uppercase` limited to title and wordmark styles |
| UX-003 | **Numeric hierarchy.** On Session, the duration and the main target, in absolute units when resolved, are set at least as large as the session's title and larger than any other text except the screen title; on Today, whose session cards carry no target (D161), the duration is set as large as the title. The same holds for the summary figures on Activity review and for a Stats chart's headline value. | 390 px | Evaluator; gallery (computed font sizes) |
| UX-004 | **Order and action.** Each of the four redesigned screens (Today, Session, Week, Stats) reads: thing at hand, then target or result, then explanation, then action. Each has exactly one primary action, and secondary actions are visibly subordinate. Activity review was to follow it and keeps its earlier layout (FEAT-002). | 390 px | Evaluator |
| UX-005 | **Photography.** Photos take at most 25 % of the first viewport on Today and Session, and at most 12 % on Week; Activity review and Stats show none (FEAT-006, UX-011). They never sit under or over a figure, target or control, and no text is set on a photo. Decorative photos carry empty alt text, and content photos the catalog's alt text. A screen without a fitting photo still holds its composition. | 390 and 768 px | The gallery measures element box over viewport; evaluator |
| UX-006 | **Intensity profile.** On Session; Today shows none (D161). Segment widths are proportional to duration and heights to intensity. Each segment is labelled with its duration and name, and unresolved steps are marked as such. | 390 px | Gallery |
| UX-007 | **Today** (D161). The day, said once with "N of M done", then each of its sessions as one compact card of the same size in the plan's order (title; duration, sport, key; Done badge or distance and shoe; its photo), which opens the session, where the target, profile and purpose are. Then the day's check-ins (answerable in place), the week, the daily work, recent activities and readiness. The rest day (with the next session one tap away) and the empty state are designed. | 375 to 430 px; normal, rest day, empty, error | Gallery; evaluator |
| UX-008 | **Session.** Title, status, key figures and the profile. A structure table with exact quantities, targets (absolute with relative) and rests. The purpose, and the plan's notes on the session, hidden when empty. The session's existing primary action, and every session feature in the [inventory](feature-inventory.md). | 390 px; run, bike, swim, strength; planned and completed | Gallery; evaluator |
| UX-009 | **Week.** All seven days are visible without scrolling at 375×812, for a week of up to nine sessions. Each row shows the day and date, sport icon, title, duration, and done state by icon and label, never by colour alone. Today is marked. The week's time, session count and completed count show, and the week's role from the plan (its intent, the hours aimed for, its phase), and under it the stored week note when present. | 375×812 | e2e measurement; gallery |
| UX-010 | **Activity review** (Overview). *Planned and not built*: the Overview keeps its earlier layout (FEAT-002), and whether this redesign is still wanted is an open question (the product page `ui/activity-screen/activity-overview`). As planned: title and date. Summary figures: duration, distance, average pace or speed, and average heart rate or power, as the activity has them. The primary chart, with axes, units and a legend. Splits or laps, planned against done. The other six tabs are restyled. | 390 px | Gallery; evaluator |
| UX-011 | **Stats.** The 18 cards in their four chapters (Training, Progress, Body, Years), the index sheet and immersive mode, with no tile above the cards and no photo on them (WP24). Each card reads as [the Stats card](../../ui-ux.md#the-stats-card) says, with at most two rows of chips and a row of ranges, a chip the others rule out disabled in place, and fits one screen at 390×844 with the page not scrolling and its plot at least 180 px tall, on every chip and range; wider than 720 px the same cards are a grid whose size control (Small, Medium, Large, kept by the browser) gives 3, 2 and 1 columns at 1920 px, with taller plots at each size. Charts are monochrome with one orange highlight, labelled axes, units and at most three legend entries, and follow the [chart rules](../../ui-ux.md#charts). No block, race or target is on any card: the season plan is on the Plan screen. | 390×844; landscape; 1280×800; 1920×1080 in each size | e2e measurement; gallery; evaluator |
| UX-012 | *Retired with the Coach screen (2026-10-29).* | — | — |
| UX-013 | **Restyled screens.** Profile and its sub-pages, the activity list, the other activity tabs, Login and the shell use only the tokens and shared components. | 375 and 1280 px | The UI guards; gallery |
| UX-014 | **Accessibility.** Text contrast at least 4.5:1; at least 3:1 for text of 24 px or more, bold text of 18.66 px or more, and non-text UI. Visible focus on every interactive element, and everything operable by keyboard. Colour is never the only carrier of meaning. Reduced motion is respected. Primary actions, navigation items and row actions are at least 44×44 CSS px. | All screens | Contrast guard; screen floor; evaluator |
| UX-015 | **Motion.** Motion only orients: a sheet opening or closing, a selection, a screen change, a change in training. It lasts 150 to 300 ms. No section gets an entrance animation. Under `prefers-reduced-motion`, there is no motion. | All screens | Evaluator; the gallery's reduced-motion pass |
| UX-016 | **Responsive.** Designed at 390 px, verified at 375 and 430 px. At 768 and 1280 px the mobile design adapts, as a centred column or with the side navigation, never as a new composition (owner decision, 2026-10-03); Stats alone lays its cards out in a grid (owner decision, 2026-11-01), sized Small, Medium or Large by the athlete (owner decision, 2026-11-08). No horizontal page scroll at any of these widths. | 375, 390, 430, 768 and 1280 px; Stats also at 1920 px | Screen floor; gallery |
| UX-017 | **States.** Loading shows skeletons shaped like the layouts. Empty: rest day, no activities, no Stats data, no check-ins. Error: a failed read, with retry. Long text: titles and notes wrap without overlap. No threshold: relative targets. No photo. | The redesigned screens | The gallery's state set; evaluator |
| UX-018 | **Copy.** Plain, specific and in the active voice. Labels and buttons in sentence case. An action keeps its name through the flow ("Publish" produces "Published"). No slogans, streaks, emoji or exclamation marks. | All screens | Evaluator; review |

## Interaction states

- **Loading:** a skeleton shaped like the screen's layout. Spinners only inside a control that is
  working.
- **Empty:** says what the screen will show and, where one exists, the action that fills it.
- **Error:** says what failed and offers a retry. A failed read never blanks the shell.
- **Success:** each action confirms in the place it happened, using the action's own name.
- **Disabled:** controls that cannot act look inert and say why when they are focused.
- **Focus:** visible on every interactive element.
- **Keyboard:** every flow is operable without a pointer. A sheet traps focus while it is open and
  returns focus to its opener when it closes.

## Visual references

- **The brief governs:** [traen-design-direction.txt](../traen-design-direction.txt).
- **The image library:** [catalog](../../../scripts/images/catalog.json).
- **The tokens:** `web/src/lib/tokens.css`, chosen at the redesign's first gate ("C tuned",
  2026-10-03; see [UI/UX](../../ui-ux.md)).

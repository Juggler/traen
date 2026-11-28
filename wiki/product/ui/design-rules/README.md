---
summary: "The look and behaviour every screen shares."
intent: active
built: done
---

# Design rules

Every screen follows one design: the precision of a training instrument with the character of an
endurance field guide. Numbers carry the hierarchy. Photography is part of the interface but never sits
under a figure, a target or a control. The plan's words sit beside what they are about. Nothing looks
like an "AI product": no glossy chrome, persona, badges, streaks or slogans. Cool neutrals with one
sparing orange accent; one typeface at two widths; status never by colour alone. Every control works by
keyboard, is labelled and meets the contrast floor. Motion only orients. The phone is the design, and
wider screens adapt it.

The rules themselves are in [the UI/UX page](../../../ui-ux.md) and the requirements list:
[UX-001, UX-002, UX-003, UX-005, UX-014, UX-015, UX-016, UX-018](../../../design-direction/evaluation/ux-requirements.md).

## Open questions

- Is the accessibility floor met everywhere? Stats' chart readouts work by pointer only, and keeping
  focus clear of the bottom bar was asked for once and not seen done.

## Works when

- AC-1: WHEN a screen uses a colour pair THEN, once declared, it meets 4.5:1 for text and 3:1 for large
  text and non-text UI.
  verified: ui-token-contrast
- AC-2: WHEN a state such as done or missed is shown THEN a word or a shape carries it, not colour alone.

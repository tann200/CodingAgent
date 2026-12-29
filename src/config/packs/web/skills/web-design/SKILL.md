---
name: web-design
description: Design and repair web pages that pass a real-browser check — layout, spacing, type, contrast and states.
---

# web-design

The pack check opens the page in a real browser at 390 and 1440 pixels
wide.  Design to that eye: what fails the check is what a user sees.

## Layout

- One column on a phone, a deliberate grid on a desktop; never let the
  page be wider than the window — a fixed-width element is the usual
  cause.  Use `max-width: 100%` and `min-width: 0` on grid children.
- Keep the primary action visible without scrolling at 390x844; what
  needs a scroll is secondary.

## Spacing

- Space by a scale (4, 8, 12, 16, 24 px) and apply it consistently;
  arbitrary margins read as a broken layout.
- Touch targets at least 44x44 px at the phone width; links inside
  text need visible surrounding space, not one pixel of padding.

## Type

- Body text at 16 px or more; nothing visible under 12 px — the check
  names every element it finds.
- One heading hierarchy: `h1` then `h2`, never skipping a level just
  to get a size.  Keep the measure near 60-80 characters.

## Contrast

- Text against its background at 4.5:1 or better, 3:1 for large text;
  grey on white and pale yellow are the usual fails.
- Never carry meaning by colour alone: pair it with text, an icon or
  an underline so the page survives a colour-blind eye.

## States

- Every link, button and field shows its hover, focus and error or
  disabled state; a keyboard user must see where they are.
- Form fields: a visible label, the error message next to the field,
  and an error that is not colour only.

## Pictures and names

- Every `img` carries an `alt`: content images say what they show,
  decorative ones use `alt=""` on purpose.
- Every link and button has a name — visible text, `aria-label`, or a
  labelled icon.  An icon alone with no name fails the check.

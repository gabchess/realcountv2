# RealCount design

The signed-in browser app has one follower overview. Before a list is loaded, it offers an upload; once a list is loaded, it shows counts, activity buckets and a list of likely bots. The header and footer remain available during loading, empty and error states.

## Layout

Use a centered container capped at 72rem, with 2rem desktop gutters and 1rem mobile gutters. White panels sit on a pale canvas. Panels have 1.5rem padding on desktop and 1rem at 48rem and below. The header contains the RealCount home link, the **Private to you** badge and **Sign out** for signed-in users.

Headings and controls wrap. The summary metrics stack on small screens and use two columns from the Tailwind `sm` breakpoint. Flagged account rows wrap, and long handles can break across lines.

## Tokens

`src/index.css` owns HSL values for both root and dark selectors. The app has no theme switch. JSX uses semantic classes.

| Role | Value |
| --- | --- |
| Canvas, card | `#F6F8FC`, `#FFFFFF` |
| Text, supporting text | `#16243A`, `#526078` |
| Primary, hover, pressed | `#185BD8`, `#134DB9`, `#103F96` |
| Neutral hover, pressed | `#EAF1FF`, `#D9E1EE` |
| Decorative border, control boundary | `#D9E1EE`, `#718198` |
| Success text, background | `#176443`, `#E9F7EE` |
| Error text, background | `#A72A32`, `#FFF0F1` |
| Destructive hover, pressed | `#8F242B`, `#741D23` |

Disabled app buttons use supporting text on the muted background at full opacity.

Use the system sans stack. Body text is 1rem, section headings are 1.25rem, page headings are 2rem and the summary counts are 2.5rem. Summary counts use tabular numerals. Body line height is 1.5; page headings use 1.2 and summary counts use 1.1.

Panels use a 0.75rem radius, controls 0.5rem and the header badge 999px. The focus outline is 3px with a 3px offset.

## Controls and state

Buttons, text inputs and selects have a minimum height of 2.75rem. The **Select all** checkbox is 1.25rem, inside a label at least 2.75rem high. Button labels can wrap. App buttons and links rendered as buttons share the same variant styles.

Flagged accounts start unchecked. **Select all** applies to the flagged accounts loaded in the list, not to accounts on pages that have not been loaded. Use **Load more** for the next page. **Unfollow** marks a single record removed; **Unfollow selected** marks the selected records removed. Neither action calls X.

The footer explains how follower records are stored and that scoring is a heuristic. The app stores records in Base44; a refresh requests the current counts and accounts again.

App button colors transition over 120ms. Reduced-motion preferences shorten animations and transitions.

## Contrast

Ratios use the WCAG relative-luminance formula for the listed sRGB values.

| Pair | Ratio |
| --- | ---: |
| Text on canvas | 14.66:1 |
| Supporting text on card | 6.36:1 |
| Disabled text on disabled background | 5.61:1 |
| White on primary | 5.95:1 |
| White on primary hover | 7.53:1 |
| White on primary pressed | 9.66:1 |
| Control boundary on canvas | 3.73:1 |
| Control boundary on card | 3.97:1 |
| Success text on its background | 6.46:1 |
| Error text on its background | 6.29:1 |

---
name: steris-visual-identity
description: STERIS visual brand rules from the February 2026 Corporate Style Guide — logo composition, formats, clear space, misuse, third-party use, identifiers, corporate/secondary/accent colors (Pantone, RGB, CMYK, Hex), approved fonts, and branded promotional items/merchandise. Use when designing or reviewing slides, documents, web pages, CSS/themes, signage, trade-show assets, or merchandise for STERIS.
---

# STERIS Visual Identity

## 1. The logo

The STERIS logo has two combined elements:
1. **Hexawave** — the corporate mark (stacked wave lines in STERIS Blue).
2. **Wordmark** — the name STERIS in its original custom typeface.

These elements **may never be separated** and **may not be altered** in any way — color, dimension, or orientation.

### Formats

| Format | Use |
|---|---|
| **Two-color horizontal** (hexawave in STERIS Blue + wordmark in 100% black) | **Preferred.** Use in most instances. |
| **Stacked** (wordmark above hexawave) | Limited-use alternate only when the horizontal logo won't fit. Not preferred. |
| **One-color** | Single-color applications only; must be **100% black**. |
| **Reversed** | On dark backgrounds (e.g., promotional items, trade-show graphics, facility signage). Shown as an all-white logo, or white wordmark with STERIS Blue hexawave, on a dark background. |

The logo may not appear in any colors other than the approved representations — **no screen tints or transparency treatments**.

### Clear space & size
- Surround the logo with clear space free of other graphics and text.
- **Minimum clear space ≥ the height of the letters in the STERIS wordmark**, on all sides.
- Keep the logo proportionally sized relative to surrounding elements for optimal prominence and impact.

### Don'ts
- ❌ Distort, stretch, or modify the logo
- ❌ Recreate the custom wordmark with a standard font
- ❌ Add text (e.g., taglines) or images adjacent to the logo
- ❌ Separate the hexawave from the wordmark
- ❌ Recolor, tint, or make transparent
- ❌ Add a registered mark (®) — except on product and materials physically included with the product (labels, packaging, IFU). See `steris-trademarks`.

### Where and how to get it
- The logo should appear on most formal STERIS communications, printed and digital.
- Logo files: STERIS Connection intranet → Essentials. High-resolution vector files: request from corporate_communications@steris.com.

### Third-party use
Third parties may **not** use the STERIS logo on websites, marketing materials, presentations, or trade-show assets without consent of Corporate Communications — including showing STERIS as a client/Customer, promotional display, or any use that could be perceived as endorsement. All business-approved third-party use must be routed for **COM-100** approval.

## 2. Logo identifiers

- An identifier is a clear, precise descriptor of a business or function (e.g., "Healthcare"), set small beneath the right end of the wordmark.
- Prefer the **standard STERIS logo**; identifiers are rarely necessary externally — Customers know us as STERIS.
- When needed, use **only standard identifiers**.
- **Do not create your own identifier.** Contact Corporate Communications to have one created.
- An identifier isn't necessarily the name of your business/function; its only purpose is to differentiate STERIS entities.
- **Never use the name of a recently acquired business as an identifier.**

## 3. Colors

**STERIS Blue is the primary color** and visual anchor — it should be the primary color in virtually every printed and digital piece Customers see.

### Primary

| Color | PANTONE | RGB | CMYK | Hex |
|---|---|---|---|---|
| **STERIS Blue** | 279 CP | 99, 144, 198 | 69, 34, 0, 0 | `#6390C6` |

### Secondary (support STERIS Blue)

| Color | PANTONE | RGB | CMYK | Hex |
|---|---|---|---|---|
| Cool Gray | 7 CP | 152, 154, 154 | 38, 29, 24, 5 | `#989A9A` |
| Dark Gray | 425 CP | 90, 99, 95 | 63, 51, 45, 33 | `#5A635F` |
| Black | 100% | 0, 0, 0 | 0, 0, 0, 100 | `#000000` |
| White | — | 255, 255, 255 | 0, 0, 0, 0 | `#FFFFFF` |

### Accent (use sparingly)

Use to differentiate graphic elements and add visual impact. They must **not replace or overpower** primary/secondary colors.

| Color | PANTONE | RGB | CMYK | Hex |
|---|---|---|---|---|
| Blue | 3005 C | 0, 114, 178 | 100, 0, 24, 30 | `#0072B2` |
| Orange | 1375 CP | 230, 159, 0 | 2, 34, 96, 5 | `#E69F00` |
| Teal-Green | 7729 C | 0, 158, 115 | 82, 13, 71, 1 | `#009E73` |
| Purple | 7672 C | 126, 78, 158 | 59, 75, 0, 0 | `#7E4E9E` |

Colors vary between monitors and printers; use the exact formulas above. Source: connect.pantone.com. (Pantone® is a registered trademark of Pantone LLC.)

### Ready-to-use tokens

```css
:root {
  --steris-blue: #6390C6;      /* primary */
  --steris-cool-gray: #989A9A;
  --steris-dark-gray: #5A635F;
  --steris-black: #000000;
  --steris-white: #FFFFFF;
  --steris-accent-blue: #0072B2;   /* accents: use sparingly */
  --steris-accent-orange: #E69F00;
  --steris-accent-teal-green: #009E73;
  --steris-accent-purple: #7E4E9E;
}
```

Accessibility note (not from the guide): STERIS Blue `#6390C6` on white is about 3.3:1 contrast — OK for large text and graphics, but below WCAG AA for small body text. Use Dark Gray or Black for body text.

## 4. Typography

### Office applications (system fonts)
- **Arial** for Word documents and PowerPoint decks (accessibility and consistency). Arial and Arial Narrow: Regular, Bold, Italic, Bold Italic.
- **Calibri** and **Times Roman** are also acceptable for business correspondence.

### Design programs (web, embedded, converted fonts, PDF exports)
Approved families: **Helvetica, Open Sans, Lato, Avenir, Roboto, Bebas**.

```css
font-family: Arial, Helvetica, "Open Sans", sans-serif;
```

## 5. Branded promotional items

- **U.S. ordering:** https://sterislogo.com — the preferred vendor; use as often as possible. Any other vendor must follow this style guide.
- **Preferred logo:** two-color (STERIS Blue + 100% black).
- **All-white logo** may be used on dark colors where STERIS Blue lacks contrast.
- **Wearables sizing/placement:**
  - Upper-left chest: approx. **2.5–3 inches wide**.
  - Also acceptable: upper sleeve, or centered on the back below the neckline.
- **Department/team names:** never within the logo's clear area; may go elsewhere (e.g., sleeve) in a sans serif font such as Arial, Helvetica, Avenir, or Lato.
- Not recommended: names of meetings or events on promotional items — the STERIS logo alone usually suffices.
- The hexawave may **never** be separated from the wordmark.

## 6. Signage
Facility signage creation or installation: contact STERIS Global Facilities and Real Estate (global_facilities@steris.com). The reversed logo is appropriate on dark sign backgrounds.

## Design review checklist
- [ ] Approved logo format, unaltered, hexawave + wordmark together
- [ ] Clear space ≥ wordmark letter height; nothing adjacent
- [ ] No ® on logo (unless product/packaging/IFU)
- [ ] Only standard identifiers; none self-created or from acquired business names
- [ ] STERIS Blue dominant; accents sparing
- [ ] Exact color values; no tints/transparency on logo
- [ ] Arial (or approved font for the medium)
- [ ] Third-party logo use approved via Corporate Communications / COM-100

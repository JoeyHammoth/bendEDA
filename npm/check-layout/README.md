# @bendeda/check-layout

Check a static site's layout at desktop, tablet and phone widths, in dark and
light themes, over the Chrome DevTools protocol.

Every assertion is geometric or from computed style — never a pixel from a
screenshot — because glyph rasterisation differs between operating systems. The
gate checks:

- no horizontal page scroll;
- the `h1` headline is above `.hero-stage`;
- the theme in `data-theme` matches the requested theme, and the two themes
  paint different body backgrounds;
- every `a[href^="#"]` anchor has a target;
- every image has `width` and `height` attributes;
- the `.site-header` and `.header-actions` stay inside the viewport, and no
  visible element extends past the viewport unless it sits in a scroll container.

The assertions name this project's site selectors, so the tool fits sites built
like [bendEDA](https://github.com/JoeyHammoth/bendEDA) (`.site-header`,
`.hero-stage`, `index.html` and `404.html`).

## Install

```bash
npm install -g @bendeda/check-layout
```

Needs Node 22 or newer and a Chrome or Chromium binary. The package has no
dependencies.

## Use

```bash
bendeda-check-layout                  # checks ./site
bendeda-check-layout --site path/to/site
CHROME_PATH=/path/to/chrome bendeda-check-layout --site path/to/site
```

Exit codes: `0` clean, `1` a layout failure, `2` usage, `3` no site directory or
no Chrome binary (a check that could not run is not a pass).

## Test

```bash
npm test
```

The unit tests cover the failure rules and argument handling without Chrome.

## Source

The implementation is `npm/check-layout/` in the
[bendEDA repository](https://github.com/JoeyHammoth/bendEDA/tree/main/npm/check-layout).
Licence: Apache-2.0.

# Bundled fonts and images

Every fixture renders from files in this folder. Neither engine fetches anything
from the network, and the fixture CSS never falls back to a font installed on the
machine for the text it styles. The final `system-ui, sans-serif` fallback only
covers glyphs that no bundled font has.

## Fonts

All fonts are licensed under the SIL Open Font License 1.1. The license text for
each family is in `fonts/OFL-*.txt`. The files come from the npm packages listed
below and are unmodified `.woff2` files.

| Family | npm package (version) | Files | License |
|---|---|---|---|
| Inter (variable) | `@fontsource-variable/inter` 5.3.1 | `inter-latin-wght-{normal,italic}.woff2` | `OFL-Inter.txt` |
| Source Serif 4 | `@fontsource/source-serif-4` 5.3.2 | `source-serif-4-latin-{400,600,700}-normal`, `-400-italic` | `OFL-SourceSerif4.txt` |
| Playfair Display | `@fontsource/playfair-display` 5.3.1 | `playfair-display-latin-700-normal` | `OFL-PlayfairDisplay.txt` |
| JetBrains Mono | `@fontsource/jetbrains-mono` 5.3.1 | `jetbrains-mono-latin-{400,700}-normal` | `OFL-JetBrainsMono.txt` |
| Noto Sans JP | `@fontsource/noto-sans-jp` 5.3.2 | 38 `noto-sans-jp-<n>-{400,700}-normal` unicode-range chunks | `OFL-NotoSansJP.txt` |

`shared/fonts.css` declares the Latin faces. `shared/fonts-jp.css` is generated
and declares only the Noto Sans JP chunks that the fixtures need.
`tools/pick_jp_fonts.py` scans the fixture text for code points at U+3000 and
above, copies the matching chunks, and rewrites `fonts-jp.css`. Re-run it after
you add Japanese text:

```sh
npm pack @fontsource/noto-sans-jp@5.3.2 && tar xzf fontsource-noto-sans-jp-5.3.2.tgz
python3 tools/pick_jp_fonts.py ./package
```

## Images

`tools/gen_images.py` generates the images in `img/` from a fixed seed. They are
PNG, JPEG, WebP, AVIF and SVG files with no third-party content.

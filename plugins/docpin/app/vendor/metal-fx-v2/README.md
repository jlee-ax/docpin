# Search button metal material

`search-metal.js` is a self-contained, production ESM bundle of **metal-fx 2.0.10**
and its React 18.3.1 / ReactDOM 18.3.1 runtime. It mounts one decorative island
inside the existing native Search papers button; the application remains vanilla
JavaScript and requires no build step or external runtime requests.

The material uses the upstream `MetalFx` circle, dark `silver` preset,
strength `0.68`, a `1.8px` ring and glow gain `1.05`. The extra inner shadow and
hairline are removed for a single thin contour. The host applies grayscale so
even residual spectral dispersion and the halo remain strictly achromatic.
The real halo uses brightness(0.72) to stay visible on the white toolbar.
The transparent center and the surrounding button's size are DocPin adaptations.
The native magnifier uses a restrained silver stroke and lens highlight.

Shaders and bend physics still come from the actual v2 package. The
`useMetalBend` pointer spring and fade defaults remain unchanged. `idle-bend.mjs`
extends that same pinned hook with a gentle radial wave (at most 1.05px) while
its pointer envelope is inactive. The idle contribution fades out as the same
envelope brings in pointer deformation, then returns on departure. Both
outline boundaries receive the same radial offset, keeping the rim weight
consistent. Exact source anchors fail the build if the vendored hook changes;
no synthetic input or second deform owner is introduced. Pausing tears down
the hook and clears deformation immediately. Upstream CSS class prefixes and style
element IDs are renamed during bundling to isolate them from the separate brand
renderer. The initial exact chromatic Send settings were superseded by the user's
request for thinner, visually uniform, monochrome silver.

Source: <https://registry.npmjs.org/metal-fx/2.0.10>
and <https://libraries.dev/metal>.
The published package tarball has SHA-1
`9121a67b06f5d5a16b3f302f53c551907f078e3c`.
The original MIT license and Paper Design shader attribution are retained in
`LICENSE` and `NOTICE`; the shader license is in `APACHE-2.0.txt` and runtime
dependency licenses are in `LICENSES.txt`.

Rebuild with `node vendor/metal-fx-v2/build.mjs`. The script installs exact
versions into an automatically removed temporary directory; it does not change
the application's package manifest. Only the committed bundle is loaded by the
browser.

`mountSearchMetal(host, { paused, interactive })` returns `update({ paused,
interactive })` and `destroy()`. Shining runs whenever `paused` is false,
independently of pointer proximity. `interactive` controls the upstream bend
hook. The caller owns open/closed visibility and motion preferences.

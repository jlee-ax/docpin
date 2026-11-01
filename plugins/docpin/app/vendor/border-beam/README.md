# Border Beam Search adaptation

The Search papers control in `index.html` adapts the small Stop example at
https://libraries.dev/beam. The upstream source is MIT licensed; its license is
retained here. Verified revision:
https://github.com/Jakubantalik/Libraries.dev/blob/eb3d33676204c3b3a923a857c4573792a5a9092f/packages/border-beam/src/styles.ts

The material uses the reference’s eight filled, unequal edge ellipses, their
individual inner alpha values and overlapping positions. A broad conic mask
moves illumination across the field; a separate 12-second ±30-degree hue phase
changes the overlapping colors. Only the outer highlight has a 1px rim mask.
The interior has no annular color stops or shared-center caustic arcs. A clipped
8px white bloom and 5px white inset diffusion follow the same light phase.

User-requested adaptations: transparent 36px/44px native button, stationary dark
magnifier, slower 8.4-second orbit, no dark disk or exterior colored halo. The
white surface uses inner opacity .45, rim opacity .6 and brightness1.15 /
saturation1.05. It deliberately retains the dark preset’s white light rather
than the light preset’s black highlight and shadow. This is the upstream CSS
light mechanism, not a calibrated optical simulation. `DESIGN.md` is the
material contract.

Opening search hides all effects immediately, leaving the existing gray circle.
Open state, reduced motion, forced colors, document visibility and page lifecycle
pause both inherited CSS phases without recreating them. Forced colors hides
the decoration. No runtime package or build is required. The DocPin brand retains
only its pointer rotation; no logo MetalFx renderer is mounted.

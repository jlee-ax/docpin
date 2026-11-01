export function idleRingRadius(angle, seconds, pointerMix) {
  return (0.82 * Math.sin(2 * angle + 0.95 * seconds)
    + 0.23 * Math.sin(3 * angle - 0.63 * seconds))
    * (1 - Math.max(0, Math.min(1, pointerMix)));
}

// Extend only the pinned 2.0.10 hook; fail the build if upstream anchors change.
export function withIdleBend(source) {
  const start = source.indexOf('function Bs(');
  const end = source.indexOf('function Ps(', start);
  if (start < 0 || end < 0) throw new Error('Unsupported metal-fx bend source');
  let hook = source.slice(start, end);
  const replace = (before, after) => {
    if (hook.split(before).length !== 2) throw new Error(`Metal bend anchor changed: ${before}`);
    hook = hook.replace(before, after);
  };
  replace('    const Z = (j, R, tt) => {',
    '    let idleWidth = 0, idleHeight = 0, idleTime = 0, idleOn = false;\n    const Z = (j, R, tt) => {');
  replace('      tt.x = nt * At + pt * _ * Ht, tt.y = U * At + ft * _ * Ht;',
    `      tt.x = nt * At + pt * _ * Ht, tt.y = U * At + ft * _ * Ht;
      if (idleOn) {
        const dx = j - idleWidth / 2, dy = R - idleHeight / 2;
        const radius = Math.hypot(dx, dy) || 1;
        const ripple = docpinIdleRadius(Math.atan2(dy, dx), idleTime, y);
        tt.x += dx / radius * ripple;
        tt.y += dy / radius * ripple;
      }`);
  replace('      let Ft = 0, yt = 0;',
    '      idleWidth = ft; idleHeight = wt; idleTime = j / 1000; idleOn = Boolean(R.idle);\n      let Ft = 0, yt = 0;');
  replace('if (R.applyTo === "ring" ? ce() : st(), Qe)',
    'if (R.applyTo === "ring" ? ce() : st(), Qe && !idleOn)');
  replace('      const ee = !(', '      const ee = idleOn || !(');
  replace('    return document.addEventListener("pointermove", ro,',
    '    if (e().idle) Lt();\n    return document.addEventListener("pointermove", ro,');
  return `const docpinIdleRadius = ${idleRingRadius.toString()};\n`
    + source.slice(0, start) + hook + source.slice(end);
}

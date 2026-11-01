import { createElement, useCallback, useRef } from 'react';
import { createRoot } from 'react-dom/client';
import { flushSync } from 'react-dom';
import { BEND_DEFAULTS, MetalFx, useMetalBend } from 'metal-fx';

function SearchMetal({ paused, interactive }) {
  const surface = useRef(null);
  const bend = useRef({ ...BEND_DEFAULTS });
  bend.current.enabled = interactive && !paused;
  bend.current.idle = !paused;
  useMetalBend(surface, useCallback(() => bend.current, [paused]));
  return createElement(MetalFx, {
    ref: surface,
    variant: 'circle',
    preset: 'silver',
    theme: 'dark',
    strength: 0.68,
    ringCssPx: 1.8,
    glowGain: 1.05,
    paused,
    style: {
      width: '100%',
      height: '100%',
      borderRadius: '50%',
      background: 'transparent',
      pointerEvents: 'none',
    },
  }, createElement('span', { 'aria-hidden': true }));
}

export function mountSearchMetal(host, { paused = false, interactive = true } = {}) {
  const root = createRoot(host);
  let state = { paused, interactive };
  host.dataset.metalFx = 'pending';
  const ready = new MutationObserver(() => {
    const surface = host.querySelector('.docpin-mfx2-root');
    if (surface?.style.visibility === 'visible') {
      host.dataset.metalFx = 'ready';
      ready.disconnect();
    } else if (host.querySelector('.docpin-mfx2-fallback')) {
      host.dataset.metalFx = 'unavailable';
      ready.disconnect();
    }
  });
  ready.observe(host, { childList: true, attributes: true, subtree: true, attributeFilter: ['style', 'class'] });
  const update = (next) => {
    state = { ...state, ...next };
    host.dataset.paused = String(state.paused);
    flushSync(() => root.render(createElement(SearchMetal, state)));
  };
  update(state);
  return {
    update,
    destroy() {
      ready.disconnect();
      root.unmount();
      delete host.dataset.metalFx;
      delete host.dataset.paused;
    },
  };
}

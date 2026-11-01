// One display-only summary follows the graph's existing snapshot lifecycle.
export function createHistoryPriorities({root, api, onSelect, onHover, colorFor,
  selectedId, isVisible, onInvalidate, onChange = () => {}, onStale,
  delay = 500, timeout = 45000, pollInterval = 10000}) {
  const list = root.querySelector('ol');
  const status = root.querySelector('[role="status"]');
  const stats = root.querySelector('.history-priority-count');
  const refresh = root.querySelector('button.history-priority-refresh');
  let desired = null, applied = '', attempted = '', timer = 0, active = false, disposed = false;
  let controller = null, retained = new Map();
  let foundations = new Map(), assessedVersion = '', poll = 0, refreshDue = false;
  const element = (tag, className, text) => {
    const node = document.createElement(tag);
    node.className = className;
    if (text !== undefined) node.textContent = text;
    return node;
  };
  function invalidate() {
    root.dataset.state = 'loading';
    root.setAttribute('aria-busy', 'true');
    list.hidden = true;
    stats.textContent = '';
    status.hidden = false;
    status.textContent = 'Updating knowledge overview…';
    refresh.hidden = true;
    foundations.clear();
    onHover('');
    onInvalidate();
  }
  function syncSelection() {
    for (const row of list.querySelectorAll('button')) {
      row.setAttribute('aria-pressed', String(row.dataset.priorityId === selectedId()));
    }
  }
  function render(data) {
    const focused = document.activeElement?.dataset.priorityId;
    const next = new Map();
    foundations = new Map(data.foundations.map(node => [node.id, node]));
    for (const node of foundations.values()) {
      let item = retained.get(node.id);
      if (!item) {
        item = document.createElement('li');
        const button = element('button', 'history-priority-row');
        button.type = 'button';
        button.dataset.priorityId = node.id;
        const copy = element('span', 'history-priority-copy');
        copy.append(element('span', 'history-priority-label'), element('span', 'history-priority-reason'));
        button.append(element('span', 'history-priority-rank'), copy, element('span', 'history-priority-number'));
        button.addEventListener('click', () => {
          if (applied !== desired?.key) return;
          onSelect(item.knowledge);
          syncSelection();
        });
        button.addEventListener('pointerenter', () => onHover(node.id));
        button.addEventListener('focus', () => onHover(node.id));
        button.addEventListener('pointerleave', () => onHover(''));
        button.addEventListener('blur', () => onHover(''));
        item.append(button);
      }
      item.knowledge = node;
      const button = item.firstElementChild;
      const role = node.role === 'formal_prerequisite' ? 'Formal prerequisite' : 'Explanatory principle';
      button.setAttribute('aria-label', `${node.label}. ${role}. ${node.reason}. Show selection evidence.`);
      button.title = node.reason;
      button.querySelector('.history-priority-rank').textContent = String(node.rank).padStart(2, '0');
      button.querySelector('.history-priority-label').textContent = node.label;
      button.querySelector('.history-priority-reason').textContent = node.principle;
      button.querySelector('.history-priority-number').textContent = node.scope === 'shared' ? 'Shared' : 'Local';
      button.querySelector('.history-priority-number').title = role;
      button.style.setProperty('--priority-color', colorFor(node.id) || 'var(--muted)');
      next.set(node.id, item);
    }
    list.replaceChildren(...next.values());
    retained = next;
    list.hidden = data.foundations.length === 0;
    const assessment = data.assessment;
    stats.textContent = `${assessment.reviewed} / ${assessment.candidates} candidates reviewed · ${data.node_count.toLocaleString()} nodes`;
    root.dataset.state = 'ready';
    root.setAttribute('aria-busy', 'false');
    status.hidden = data.foundations.length > 0 && !assessment.pending && !assessment.unavailable;
    status.textContent = assessment.phase === 'scout' ? 'Finding theoretical candidates'
      : assessment.phase === 'author' ? 'Assessing original-source dependencies'
      : assessment.phase === 'review' ? 'Independently reviewing theoretical support'
      : assessment.pending ? 'Source review queued · graph remains available'
      : assessment.unavailable ? `${assessment.unavailable} candidates could not be assessed.`
      : data.foundations.length ? '' : 'No theoretical foundations verified in the reviewed candidates.';
    refresh.hidden = true;
    syncSelection();
    onChange();
    if (focused) retained.get(focused)?.firstElementChild.focus({preventScroll: true});
  }
  function schedule() {
    clearTimeout(timer);
    if (disposed || active || !desired?.digest || !isVisible() || document.hidden ||
        (!refreshDue && desired.key === applied) || desired.key === attempted) return;
    timer = setTimeout(load, delay);
  }
  async function load() {
    if (active || disposed || !isVisible() || document.hidden) return;
    const expected = desired;
    if (!expected?.digest) return;
    attempted = expected.key;
    refreshDue = false;
    active = true;
    controller = new AbortController();
    const deadline = setTimeout(() => controller?.abort(), timeout);
    try {
      const data = await api(`/api/history/priorities?digest=${encodeURIComponent(expected.digest)}`,
        {signal: controller.signal});
      if (disposed || desired.key !== expected.key) return;
      if (data.authority !== 'display_only' || data.canonical_digest !== expected.digest ||
          data.revision !== expected.revision || data.foundation_policy !== 'source-reviewed-foundations-v2' ||
          !Array.isArray(data.foundations) || data.foundations.length > 5) {
        throw new Error('History overview snapshot mismatch');
      }
      applied = expected.key;
      if (assessedVersion !== data.assessment_version || root.dataset.state !== 'ready') {
        assessedVersion = data.assessment_version;
        render(data);
      }
    } catch (_error) {
      if (disposed || desired.key !== expected.key) return;
      if (_error?.message === 'history_lens_stale' && onStale) {
        invalidate();
        try {
          // A changed graph is an update, not a failed assessment. Never retain stale proof.
          await onStale();
          return;
        } catch (_refreshError) {
          if (disposed || desired.key !== expected.key) return;
        }
      }
      root.dataset.state = 'unavailable';
      root.setAttribute('aria-busy', 'false');
      status.hidden = false;
      status.textContent = 'Knowledge overview unavailable.';
      refresh.hidden = false;
    } finally {
      clearTimeout(deadline);
      controller = null;
      active = false;
      schedule();
      clearTimeout(poll);
      if (!disposed) poll = setTimeout(() => { attempted = ''; refreshDue = true; schedule(); }, pollInterval);
    }
  }
  function retry() { attempted = ''; schedule(); }
  refresh.addEventListener('click', retry);
  document.addEventListener('visibilitychange', schedule);
  return {
    update(context, revision, digest) {
      const key = JSON.stringify([context, revision, digest]);
      if (desired?.key !== key) {
        desired = {key, revision, digest};
        invalidate();
        // Drain an obsolete request before calculating the latest snapshot.
      }
      if (!digest) {
        root.dataset.state = 'unavailable';
        root.setAttribute('aria-busy', 'false');
        status.textContent = 'Knowledge overview unavailable.';
      }
      syncSelection();
      schedule();
    },
    syncSelection,
    get(id) { return applied === desired?.key ? foundations.get(id) : undefined; },
    dispose() {
      disposed = true;
      clearTimeout(timer);
      clearTimeout(poll);
      controller?.abort();
      document.removeEventListener('visibilitychange', schedule);
      refresh.removeEventListener('click', retry);
    },
  };
}

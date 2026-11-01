const receiptLists = ["searches", "fetches", "authority_reviews", "fragment_scouts"];

export function mergeExternalReceipt(previous, current) {
  if (!current?.external_research) return previous || current;
  const before = previous?.external_research || {};
  const after = current.external_research;
  const combined = {...after};
  for (const key of receiptLists) {
    const seen = new Set();
    combined[key] = [...(before[key] || []), ...(after[key] || [])].filter(item => {
      const identity = JSON.stringify(item);
      if (seen.has(identity)) return false;
      seen.add(identity); return true;
    }).slice(0, 6);
  }
  for (const key of ["search_attempts", "fetch_attempts"]) {
    combined[key] = Math.max(before[key] || 0, after[key] || 0);
  }
  for (const key of ["search_duration_ms", "fetch_duration_ms", "rejected_fetches"]) {
    combined[key] = (before[key] || 0) + (after[key] || 0);
  }
  combined.metadata_used = before.metadata_used === true || after.metadata_used === true;
  return {...current, external_research: combined};
}

export function externalBudgetExhausted(receipt) {
  const progress = receipt?.external_research;
  return Boolean(progress && (progress.search_attempts >= 6 || progress.fetch_attempts >= 6));
}

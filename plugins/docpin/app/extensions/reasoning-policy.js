const roles = {
  // Source permissions are request planning, not discovery-result scouting.
  external_policy_certifier: "planner",
  evidence_program_planner: "planner", evidence_program_certifier: "planner", late_program_certifier: "planner",
  search_scout: "scout", search_candidate_scout: "scout", external_fragment_scout: "scout", structure_scout: "scout", capability_policy_adjudicator: "scout",
  external_authority_reviewer: "review", semantic_spine_reviewer: "review",
  knowledge_reconciliation_scout: "scout", knowledge_relation_evidence_scout: "scout", knowledge_index_scout: "scout",
  knowledge_relation_certifier: "knowledge", knowledge_coverage_compiler: "knowledge", knowledge_compiler: "knowledge",
  knowledge_connector: "knowledge", knowledge_repairer: "knowledge",
  knowledge_relation_reviewer: "review", knowledge_coverage_reviewer: "review", knowledge_reviewer: "review", knowledge_repair_reviewer: "review",
  parent_composer: "composition", history_answer_revision: "parent", history_semantic_reviewer: "review", semantic_reviewer: "review", math_fidelity_reviewer: "review",
  closure_reviewer: "closure", closure_gap_auditor: "closure", evidence_joiner: "closure", closure_auditor: "closure", closure_certifier: "closure",
  visual_recovery_selector: "visual", visual_scout: "visual", visual_source_reviewer: "visual",
};

export function roleThinking(role, fallback, raw = process.env.DOCPIN_REASONING_POLICY) {
  if (!raw) return fallback;
  const policy = JSON.parse(raw);
  if (!policy || typeof policy !== "object" || Array.isArray(policy) || Object.values(policy).some((v) => !["medium", "high"].includes(v))) throw new Error("invalid_reasoning_policy");
  return policy[roles[role]] || fallback;
}

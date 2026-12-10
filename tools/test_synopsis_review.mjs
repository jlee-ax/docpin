import assert from "node:assert/strict";
import test from "node:test";
import {qualityInputs, qualitySchemas} from "../plugins/docpin/app/extensions/answer-quality.js";
import {sourceCoverageProducer, sourceCoverageReviewer} from "../plugins/docpin/app/extensions/source-coverage.js";

const form = "bounded_conceptual_synopsis";
function fixture(forms) {
  const question = "Briefly explain what the latch stores.", body = "The latch stores one bit.";
  const id = "txt-0001-a0000001", obligation = "unit-0-obligation-0";
  const scopePlan = [{request_span:question, resolution_mode:"direct_evidence_required",
    obligations:[{id:obligation, description:"Stored information"}], derivations:[],
    presentation_requirements:forms, external_requirement:"none", visual_policy:{required_obligation_ids:[]}}];
  const sourceIdentity = {source_id:"synthetic-latch", generation:"v1", input_receipt:"a".repeat(64)};
  const ledger = {[id]:{id,kind:"text", text:body,source_id:sourceIdentity.source_id,generation:"v1"}};
  const ctx = {question,scopePlan,ledger,sourceIdentity,atomicExplanation:true};
  const first = sourceCoverageProducer(ctx).accept({items:[{obligation_id:obligation,description:"Stored value",
    requested_relation:"A latch retains one bit.",pointers:[{section_id:"",evidence_id:id,observation_index:-1,
      start:0,end:body.length,quote:body}]}]});
  assert.equal(first.items.length,1);
  const table = sourceCoverageReviewer(first,ctx).accept({items:{[first.items[0].id]:"needed"},routes:{}});
  const closure = {sourceCoverage:table,closure:{units:[{request_unit:0,state:"closed",unresolved_obligation_ids:[],
    support_joins:[{obligation_id:obligation,document_ids:[id],external_ids:[]}]}]},
    audit:{accepted:true,units:[{valid:true,declared_state:"closed",gap_obligation_ids:[], recovery_action:"none"}]}};
  return {...ctx,body,parts:[{id:0,start:0,end:body.length,text:body}],closure,groundedAuthoring:true,
    sourceReviewMode:2,observedEvidenceIds:[id],observedVisualIds:[],languageReview:true};
}

test("brief synopsis reviews the request, keeps exact sources and retains both substantive reviewer schemas",()=>{
  const source=fixture([form]), full=qualityInputs({...source,answerReviewDepth:"full"}), brief=qualityInputs(source);
  assert.equal(brief.base.answer_review_depth.supplemental_relations_reviewed,false);
  assert.equal(brief.base.answer_review_depth.source_checklist_sha256,full.sourceCoverage.binding_sha256);
  assert.notEqual(brief.input_sha256,full.input_sha256);
  const {source_coverage,...before}=full.base, {answer_review_depth,...after}=brief.base;
  assert.deepEqual(after,before);
  assert.deepEqual(brief.citableIds,["txt-0001-a0000001"]);
  const a=qualitySchemas(full), b=qualitySchemas(brief);
  for(const role of ["semantic","mathematical"]){
    assert.ok(a[role].properties.explanation_items);
    delete a[role].properties.explanation_items;
    a[role].required=a[role].required.filter(key=>key!=="explanation_items");
  }
  assert.deepEqual(a,b);
});
test("legacy plans, math requests, incomplete closure, and stale coverage do not activate synopsis depth",()=>{
  for(const forms of [[],["typeset_math"],[form,"typeset_math"]]){
    const s=fixture(forms);assert.deepEqual(qualityInputs(s),qualityInputs({...s,answerReviewDepth:"full"}));
  }
  const gap=fixture([form]);gap.closure.audit.units[0].gap_obligation_ids.push("unit-0-obligation-0");
  assert.equal(qualityInputs(gap).base.answer_review_depth,undefined);
  const stale=fixture([form]);stale.question+=" Include the costs.";
  assert.equal(qualityInputs(stale).base.answer_review_depth,undefined);
});

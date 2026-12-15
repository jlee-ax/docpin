"""Synthetic bounded-answer checkpoints. No worker process, server, or provider."""
from copy import deepcopy
from pathlib import Path
import stat
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import mock_open, patch

APP = Path(__file__).resolve().parents[1] / "plugins/docpin/app"
sys.path[:0] = [str(APP), str(APP / "scripts")]

import pi_evidence_runner as runner


def body(text, phase):
    return dict(text=text, sha256=runner._hash_body(text), phase=phase, origin="author", source_uses=[])


def fixture():
    contracts = dict(source_review_contract=2, source_literal_contract=1,
                     bounded_answer_contract=1, grounded_authoring_contract=1)
    identity = dict(request_id="qa", claim_id="local", source_id="paper", artifact_generation="g1")
    runtime = dict(package="test", code_revision=runner._hash_body("revision"), **contracts)
    spec = dict(identity=identity, runtime=runtime, input_receipt=runner._hash_body("input"),
                settings=dict(model="offline", modes=dict(evidence=dict(composition="medium"))),
                question="What is the offset?")
    original = body("The unit is m.\n\nThe offset is zero.\n\nThe adjusted sum is two.", "initial")
    later = body("The offset is zero.", "fresh_recovery")
    recovery = dict(base_sha256=original["sha256"], input_receipt=spec["input_receipt"],
                    source_sha256=runner._hash_body("composition"))
    job = dict(**contracts, answer_presentation_version=2, request_id=identity["request_id"],
               claim_id=identity["claim_id"], source_id=identity["source_id"], generation=identity["artifact_generation"],
               question=spec["question"], model=spec["settings"]["model"], package=runtime["package"],
               code_sha256=runtime["code_revision"], input_receipt=spec["input_receipt"],
               composition_source_sha256=recovery["source_sha256"], review_attempt_count=2,
               bodies=[original, later], ledger={}, native_tools=[], audits=[], quality_components=[],
               bounded_recovery=dict(version=1, kind="content", status="dispatched", **recovery),
               fresh_recovery=dict(mode="full", status="dispatched",
                                   binding=dict(model="offline", composition_profile="medium", **recovery)))
    return job, spec


def observations(job, index=1):
    common = dict(role="semantic_reviewer", generation=index + 1, answer_sha256=job["bodies"][index]["sha256"],
                  input_sha256=runner._hash_body("review input"), review_context_sha256=runner._hash_body("context"))
    claim = dict(segment_id=0, verdict="contradicted")
    submission = runner._hash_body("semantic submission")
    raw = dict(**common, rejected=True, submission_sha256=submission, events=[], duration_ms=0,
               value=dict(claims=[claim]))
    events = [dict(role=common["role"], generation=common["generation"], tool="docpin_submit_review", sequence=1,
                   event="tool_execution_start")]
    events.append(dict(events[0], sequence=2, event="tool_execution_end", status="complete"))
    admitted = dict(**common, request_binding=runner._review_binding(job), admitted_submission_sha256=submission,
                    events=events, duration_ms=1,
                    value=dict(claims=[dict(claim, rejected_statement_ids=["0:0"])], evidence_supported=False))
    return raw, admitted


def transition(job, spec, components):
    # Mirror the ordinary frame path, without reserving a terminal deletion.
    previous = runner._validate_job(job, spec, None)
    frame = {"sequence": 2, "base_sequence": 1, "set": {"quality_components": components},
             "remove": [], "order": list(previous)}
    value, _ = runner._checkpoint_delta(frame, previous, 1)
    current = runner._validate_job(value, spec, None)
    runner._validate_bounded_answer_transition(previous, current)
    runner._validate_post_correction_transition(previous, current)
    return current


def restore(job, spec):
    # Leave the verifier's environment and subprocess I/O intact; fake only the checkpoint reader.
    raw = runner._encoded(runner._checkpoint_record(job, spec), canonical=False)
    metadata = SimpleNamespace(st_mode=stat.S_IFREG | 0o600, st_nlink=1, st_uid=0)
    path = SimpleNamespace(lstat=lambda: metadata)
    storage = SimpleNamespace(**vars(runner.os))
    storage.open = lambda *_: 42
    storage.fdopen = mock_open(read_data=raw)
    storage.fstat = lambda _: metadata
    storage.getuid = lambda: metadata.st_uid
    with patch.object(runner, "os", storage):
        restored, _ = runner._load_checkpoint(path, spec, None)
    return restored


def prepare_draft(job, index=0):
    original = job["bodies"][index]
    job["bounded_recovery"]["status"] = job["fresh_recovery"]["status"] = "failed"
    job.update(quality="answer_unreviewed", complete=False, rendered_answer=original["text"],
               retained_presentation_body_index=index,
               retained_public_body=dict(sha256=original["sha256"], origin="stored_draft"))
    trace = dict(mode="evidence", source_id=job["source_id"], artifact_generation=job["generation"],
                 sufficiency="processing_failed", answer_presentation_version=2, finalization_observed=True,
                 selected_evidence_ids=[], citation_ids=[], external_citation_ids=[], external_sources=[],
                 claim_evidence_verified=False, request_fulfillment_verified=False, scope_audit_verified=False,
                 semantic_review=dict(performed=False, request_fulfilled=False, requested_evidence_available=False,
                                      evidence_supported=False, scope_proportionate=False, explanation_complete=False),
                 warnings=["semantic_reviewer_failed"])
    job["prepared_payload"] = dict(request_id=job["request_id"], claim_id=job["claim_id"],
                                   status="processed", message=original["text"], evidence_trace=trace)


def next_draft(offset, total):
    job, spec = fixture()
    initial = body("The offset is zero. The calculation is 2 + 1 = 2.", "initial")
    fresh = body(f"The unit is m.\n\nThe offset is {offset}. The calculation is 2 + 1 = {total}.", "fresh_recovery")
    job["bodies"] = [initial, fresh]
    job["bounded_recovery"].update(base_sha256=initial["sha256"], base_review_generation=1)
    job["fresh_recovery"]["binding"]["base_sha256"] = initial["sha256"]
    # Persist the two independent negative components before the aggregate audit.
    raw, semantic = observations(job, index=0)
    role = "math_fidelity_reviewer"
    negative = dict(faithful=False, negative_basis="contradicted")
    submission = runner._hash_body("arithmetic submission")
    math_raw = dict(raw, role=role, submission_sha256=submission, value=dict(claims={"0:1": negative}))
    math = dict(semantic, role=role, admitted_submission_sha256=submission, statement_ids=["0:0", "0:1"],
                events=[dict(event, role=role, tool="docpin_submit_math_fidelity") for event in semantic["events"]],
                value=dict(claims={"0:0": dict(faithful=True, negative_basis="none"), "0:1": negative},
                           retention_context={"0": []}))
    semantic["value"]["retention_context"] = {"0": []}
    job["quality_components"] = [raw, semantic, math_raw, math]
    prepare_draft(job, index=1)
    return job, spec


class AnswerRetention(unittest.TestCase):
    def test_unreviewed_rewrite_cannot_replay_prior_contradictions(self):
        for offset, total in (("zero", 2), ("zero", 3), ("one", 2)):
            with self.subTest(offset=offset, total=total):
                job, spec = next_draft(offset, total)
                with self.assertRaises(runner.PiExecutionError) as error:
                    restore(job, spec)
                self.assertEqual(error.exception.code, "pi_evidence_binding_lost")

    def test_corrected_rewrite_survives_restart_without_approval(self):
        job, spec = next_draft("one", 3)
        restored = restore(job, spec)
        self.assertEqual(restored["quality"], "answer_unreviewed")
        self.assertEqual(restored["prepared_payload"]["message"], job["bodies"][1]["text"])
        trace = restored["prepared_payload"]["evidence_trace"]
        self.assertFalse(trace["semantic_review"]["performed"])
        self.assertEqual(trace["citation_ids"], [])

    def test_partition_can_advance_at_the_tail_but_not_reset_receipts(self):
        job, _ = fixture()
        raw, admitted = observations(job)
        state = dict(version=3, frame={}, frame_sha256=runner._hash_json({}), status="pending",
                     accepted=[{"id": 1}], dispatches=[1, 2], repairs=[], failures=[])

        def checkpoint(partition):
            return dict(role="quality_math_partition_state", math_partition=partition)

        # Only the transition rule is under test here; full snapshots also validate partition contents.
        old = dict(quality_components=[checkpoint(state), raw])
        advanced = dict(state, accepted=[{"id": 1}, {"id": 2}], status="committed")
        new = dict(quality_components=[raw, admitted, checkpoint(advanced)])
        runner._validate_component_history(old, new)
        for rows in ([raw], [raw, checkpoint(dict(state, accepted=[]))], [checkpoint(state), checkpoint(state), raw]):
            with self.assertRaises(runner.PiExecutionError):
                runner._validate_component_history(old, dict(quality_components=rows))
        with self.assertRaises(runner.PiExecutionError):
            runner._validate_component_history(new, dict(quality_components=[raw, admitted, checkpoint(state)]))

    def test_normal_checkpoint_allows_replay_and_append(self):
        job, spec = fixture()
        raw, admitted = observations(job)
        job["quality_components"] = [raw]
        replay = transition(job, spec, deepcopy([raw]))
        self.assertEqual(replay, job)
        appended = transition(restore(replay, spec), spec, deepcopy([raw, admitted]))
        self.assertEqual(appended["quality_components"], [raw, admitted])

    def test_normal_checkpoint_cannot_lose_or_change_a_veto_before_prepare(self):
        job, spec = fixture()
        raw, admitted = observations(job)
        derivation = dict(raw, role="math_fidelity_reviewer", submission_sha256=runner._hash_body("math submission"),
                          value=dict(derivations={"d1": {"valid_as_written": False}}))
        for name, before, after in (
            ("drop pending raw", [raw], []),
            ("drop both", [raw, admitted], []),
            ("drop raw after admission", [raw, admitted], [admitted]),
            ("drop admitted", [raw, admitted], [raw]),
            ("change raw identity", [raw], [dict(raw, submission_sha256=runner._hash_body("other"))]),
            ("replace verdict", [raw, admitted], [raw, dict(admitted, value=dict(
                claims=[dict(segment_id=0, verdict="supported", rejected_statement_ids=[])], evidence_supported=True))]),
            ("drop invalid derivation", [derivation], []),
            ("reverse derivation", [derivation], [dict(derivation, value=dict(
                derivations={"d1": {"valid_as_written": True}}))]),
        ):
            with self.subTest(name=name):
                prior = dict(job, quality_components=deepcopy(before))
                self.assertNotIn("prepared_payload", prior)
                self.assertNotIn("bounded_terminal_deletion", prior)
                runner._validate_job(prior, spec, None)
                with self.assertRaises(runner.PiExecutionError):
                    transition(prior, spec, deepcopy(after))

    def test_unreviewed_checkpoint_cannot_replay_an_older_contradiction(self):
        job, spec = fixture()
        clean = deepcopy(job)
        prepare_draft(clean)
        self.assertEqual(restore(clean, spec)["prepared_payload"], clean["prepared_payload"])
        job["quality_components"] = list(observations(job))
        prepare_draft(job)
        self.assertIn(job["bodies"][1]["text"], job["prepared_payload"]["message"])
        with self.assertRaises(runner.PiExecutionError):
            restore(job, spec)

    def test_invalid_derivation_is_a_veto_before_the_final_audit(self):
        job, spec = fixture()
        raw, _ = observations(job)
        proof = dict(raw, role="math_fidelity_reviewer",
                     value=dict(derivations={"d1": {"valid_as_written": False}}))
        prepare_draft(job)
        for record in (proof, dict(proof, answer_sha256=job["bodies"][0]["sha256"])):
            with self.assertRaises(runner.PiExecutionError):
                restore(dict(job, quality_components=[record]), spec)

    def test_source_extract_is_not_an_author_draft_or_a_way_to_relabel_one(self):
        job, spec = fixture()
        job["quality_components"] = list(observations(job))
        prepare_draft(job)
        job.pop("retained_public_body")
        job.pop("retained_presentation_body_index")
        job.update(quality="source_boundary_unreviewed", source_boundary_sha256=runner._hash_json({}))
        with self.assertRaises(runner.PiExecutionError):
            restore(job, spec)
        job["rendered_answer"] = job["prepared_payload"]["message"] = "Unreviewed original-source extract."
        result = restore(job, spec)["prepared_payload"]["evidence_trace"]
        self.assertEqual(result["citation_ids"], [])
        self.assertFalse(result["semantic_review"]["performed"])


if __name__ == "__main__":
    unittest.main()

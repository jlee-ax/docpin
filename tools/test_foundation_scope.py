"""Source-bound scope decisions through the author, independent worker and validator."""
import copy
import contextlib
import io
import json
from pathlib import Path
import sys
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import patch


APP = Path(__file__).resolve().parents[1] / "plugins" / "docpin" / "app"
sys.path[:0] = [str(APP), str(APP / "scripts")]

from paper_agent import history_foundations as host
from paper_agent.foundation_scope import bind_scope_review_selections, validate_scope_reviews
import pi_history_foundations as worker


ROWS = [
    ("foundation", "The uniform Lipschitz bound controls the change between two inputs."),
    ("extension", "The boundary extension estimate requires a uniform Lipschitz bound."),
    ("restatement", "The boundary continuation estimate is the same extension estimate and uses the same bound."),
    ("quadrature", "The midpoint quadrature error bound follows by integrating the uniform Lipschitz bound over each cell."),
    ("application", "The software benchmark reports wall time and only mentions Lipschitz continuity in related work."),
]


def packet():
    return {"id": "foundation", "kind": "concept", "label": "Uniform Lipschitz bound", "summary": "",
            "truncated": True,
            "dependencies": [{"id": node, "label": node, "relation": "supports"} for node, _ in ROWS[1:]],
            "evidence": [{"index": i, "source_id": f"paper-{i}", "generation": "gen-a", "evidence_id": f"passage-{i}",
                          "node_ids": [node], "text": text} for i, (node, text) in enumerate(ROWS)]}


def source_use(node, support="supported"):
    i, text = next((i, text) for i, (name, text) in enumerate(ROWS) if name == node)
    return {"node_id": node, "support": support, "explanation": text,
            "references": ["1.1.1", f"1.{i + 1}.1"]}


def comparison(left, right, outcome, reason):
    return {"left": left, "right": right, "outcome": outcome, "reason": reason}


def prior_use(status="current"):
    p = packet()
    fields = ("source_id", "generation", "evidence_id")
    old_refs = [{k: r[k] for k in fields} | {"quote": r["text"]} for r in p["evidence"][:2]]
    # A real old author could select an exact substring within a numbered span.
    old_refs[1]["quote"] = "requires a uniform Lipschitz bound."
    return {"foundation": [{"node_id": "extension", "status": status, "principle": ROWS[0][1],
                            "explanation": ROWS[1][1], "references": old_refs if status == "current" else []}]}


def author(scope, *nodes):
    dependencies = []
    for node in nodes:
        use = source_use(node)
        dependencies.append({"node_id": node, "explanation": use["explanation"], "references": use["references"]})
    return [{"candidate_id": "foundation", "role": "formal_prerequisite" if nodes else "not_foundational",
             "scope": scope, "principle": ROWS[0][1] if nodes else "",
             "reason": "The supplied sources delimit this prerequisite.", "dependencies": dependencies}]


def verdict(approved, uses=(), comparisons=(), assessment=None):
    return [{"candidate_id": "foundation", "approved": approved,
             "reason": "The exact passages determine the scope of the proposed dependence.",
             "review_basis": {"assessment": assessment or ("verified" if approved else "unsupported"),
                              "uses": list(uses), "comparisons": list(comparisons)}}]


class ScopeReview(unittest.TestCase):
    def setUp(self):
        self.packets = [packet()]

    def proposal(self, scope, *nodes):
        bound = host.bind_author_selections(author(scope, *nodes), self.packets)
        return host.normalize_proposal(bound, self.packets, select_spans=True)[0]

    def check(self, proposal, vote, prior=None, requested=None):
        prior = prior if prior is not None else {}
        bound = bind_scope_review_selections(vote, self.packets, proposal, prior, requested)
        basis = validate_scope_reviews(bound, self.packets, proposal, prior, requested)["foundation"]
        return bound, basis

    def test_same_use_remains_local_across_separate_papers(self):
        proposal = self.proposal("local", "restatement")
        uses = [source_use("extension"), source_use("restatement")]
        same = comparison("extension", "restatement", "same", "Both estimate the same boundary extension and identify the same prerequisite.")
        original = verdict(True, uses, [same])
        bound, basis = self.check(proposal, original, prior_use())
        self.assertEqual(basis["version"], 1)
        self.assertEqual(basis["comparisons"], [same])
        self.assertEqual(basis["uses"][1]["references"][1],
                         {"source_id": "paper-2", "generation": "gen-a", "evidence_id": "passage-2",
                          "span_id": bound[0]["review_basis"]["uses"][1]["references"][1]})
        self.assertRegex(basis["uses"][1]["references"][1]["span_id"], r"^1\.3\.1@[a-f0-9]{16}$")
        self.assertEqual(original[0]["review_basis"]["uses"], uses)
        self.assertEqual(proposal, self.proposal("local", "restatement"))
        with self.assertRaisesRegex(ValueError, "decision_invalid"):
            self.check(self.proposal("shared", "extension", "restatement"), original, prior_use())
        _, negative = self.check(self.proposal("shared", "extension", "restatement"),
                                 verdict(False, uses, [same], "scope_conflict"), prior_use())
        self.assertEqual(negative, {**basis, "assessment": "scope_conflict"})

    def test_distinct_scope_is_source_bound_and_omission_rejects_unchanged_local(self):
        uses = [source_use("extension"), source_use("quadrature")]
        different = comparison("extension", "quadrature", "different",
                               "One estimate controls an extension at the boundary, while the other bounds integrated quadrature error within each cell.")
        _, positive = self.check(self.proposal("shared", "extension", "quadrature"), verdict(True, uses, [different]))
        local = self.proposal("local", "extension")
        snapshot = copy.deepcopy(local)
        _, negative = self.check(local, verdict(False, uses, [different], "scope_conflict"), prior_use())
        self.assertEqual(negative, {**positive, "assessment": "scope_conflict"})
        self.assertEqual(local, snapshot)
        self.assertEqual(len(local[0]["dependencies"]), 1)
        with self.assertRaisesRegex(ValueError, "decision_invalid"):
            self.check(local, verdict(True, uses, [different]), prior_use())
        with self.assertRaisesRegex(ValueError, "comparison_missing"):
            self.check(local, verdict(False, uses, assessment="scope_conflict"), prior_use())

    def test_unresolved_material_distinction_cannot_pass_and_extra_neighbors_cannot_veto(self):
        local = self.proposal("local", "extension")
        use = source_use("extension")
        unknown = comparison("extension", "quadrature", "insufficient",
                             "Both claims use the premise, but the excerpts do not identify how the estimates relate.")
        uses = [use, source_use("quadrature")]
        with self.assertRaisesRegex(ValueError, "decision_invalid"):
            self.check(local, verdict(True, uses, [unknown]))
        self.check(local, verdict(False, uses, [unknown], "scope_unresolved"))
        self.check(self.proposal("shared", "extension", "quadrature"), verdict(False, uses, [unknown], "scope_unresolved"))
        with self.assertRaisesRegex(ValueError, "decision_invalid"):
            self.check(local, verdict(False, uses, [unknown], "scope_conflict"))
        for assessment in ("scope_conflict", "scope_unresolved", "unsupported"):
            with self.subTest(assessment=assessment), self.assertRaisesRegex(ValueError, "decision_invalid"):
                self.check(local, verdict(False, [use], assessment=assessment))
        unsupported = source_use("extension", "insufficient")
        self.check(local, verdict(False, [unsupported]))
        with self.assertRaisesRegex(ValueError, "reference_invalid"):
            self.check(local, verdict(False, [{**unsupported, "references": []}]))

    def test_unrelated_neighbor_and_unresolved_prior_are_not_missing_proof(self):
        proposed = self.proposal("local", "extension")
        _, plain = self.check(proposed, verdict(True, [source_use("extension")]))
        self.assertEqual(len(plain["uses"]), 1)
        uses = [source_use("extension"), source_use("application", "insufficient")]
        unsure = comparison("extension", "application", "insufficient", "Timing the software does not depend on the continuity premise.")
        _, negative_evidence = self.check(proposed, verdict(True, uses, [unsure]))
        self.assertEqual(negative_evidence["uses"][1]["support"], "insufficient")
        with self.assertRaisesRegex(ValueError, "comparison_invalid"):
            self.check(proposed, verdict(False, uses, [{**unsure, "outcome": "different"}]))

        other_proposal = self.proposal("local", "quadrature")
        self.packets[0]["evidence"].pop(1)
        stale = {"node_id": "extension", "support": "insufficient", "explanation": "The prior record is missing.",
                 "references": []}
        revised_uses = [source_use("quadrature"), stale]
        declination = comparison("extension", "quadrature", "insufficient", "The original extension passage is unavailable.")
        _, proof = self.check(other_proposal, verdict(True, revised_uses, [declination]), prior_use("stale"))
        self.assertEqual(proof["uses"][1], stale)
        with self.assertRaisesRegex(ValueError, "prior_uses_invalid"):
            self.check(other_proposal, verdict(True, revised_uses, [declination]), prior_use("current"))

    def test_not_foundational_has_no_support_and_missing_prior_is_explicit(self):
        no = self.proposal("local")
        _, basis = self.check(no, verdict(True), prior_use("unavailable"))
        self.assertEqual(basis, {"version": 1, "assessment": "verified", "uses": [], "comparisons": []})
        with self.assertRaisesRegex(ValueError, "use_missing"):
            self.check(no, verdict(True), prior_use())
        uncertain = source_use("extension", "insufficient")
        self.check(no, verdict(True, [uncertain]), prior_use())
        use = source_use("extension")
        self.check(no, verdict(False, [use], assessment="foundational_use"), prior_use())
        with self.assertRaisesRegex(ValueError, "decision_invalid"):
            self.check(no, verdict(True, [use]), prior_use())

    def test_shape_ids_endpoints_and_generation_are_independently_checked(self):
        proposal = self.proposal("local", "extension")
        picked = source_use("extension")
        vote = verdict(True, [picked])
        with self.assertRaisesRegex(ValueError, "reference_invalid"):
            validate_scope_reviews(vote, self.packets, proposal, {})
        for bad, rule in (({**picked, "references": ["1.1.1"]}, "support_invalid"),
                          ({**picked, "references": ["1.1.1", "2.2.1"]}, "reference_invalid"),
                          ({**picked, "references": picked["references"] * 2}, "reference_invalid"),
                          ({**picked, "references": [*picked["references"], "1.4.1"]}, "reference_invalid"),
                          ({**picked, "explanation": "data:image/png;private"}, "private_data"),
                          ({**picked, "node_id": "unknown"}, "use_invalid"),
                          ({**picked, "surplus": "text"}, "use_invalid")):
            with self.subTest(bad=bad), self.assertRaisesRegex(ValueError, rule):
                self.check(proposal, verdict(True, [bad]))
        with self.assertRaisesRegex(ValueError, "use_invalid"):
            self.check(proposal, verdict(True, [picked, picked]))
        with self.assertRaisesRegex(ValueError, "review_invalid"):
            self.check(proposal, verdict(1, [picked]))
        with self.assertRaisesRegex(ValueError, "incomplete"):
            self.check(proposal, [])
        pair = comparison("extension", "restatement", "same", "The same construction.")
        with self.assertRaisesRegex(ValueError, "comparison_invalid"):
            self.check(proposal, verdict(True, [picked, source_use("restatement")], [pair, pair]))
        bound, _ = self.check(proposal, vote)
        for field, updated in (("generation", "gen-b"), ("source_id", "paper-b"), ("evidence_id", "elsewhere"),
                               ("text", "Another original. " + ROWS[1][1])):
            changed = copy.deepcopy(self.packets)
            changed[0]["evidence"][1][field] = updated
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, "reference_invalid"):
                validate_scope_reviews(bound, changed, proposal, {})

    def worker_run(self, job, outputs):
        actions = []

        def post(base, endpoint, body, token, **options):
            actions.append(body)
            if body["action"] == "propose":
                canonical, _ = host.normalize_proposal(body["items"], self.packets, select_spans=True)
                return {"continue": True, "proposal": canonical, "proposal_hash": host.digest(canonical)}
            if body["action"] == "complete" and job.get("scope_review_version") == 1:
                canonical = job.get("proposal") or self.proposal("local", "extension")
                validate_scope_reviews(body["reviews"], self.packets, canonical, job.get("prior_uses", {}),
                                       job.get("scope_comparison"))
            return {"continue": True, "accepted": True}

        config = {"model": "offline-fixture", "author": "low", "review": "high"}
        with patch.object(worker, "pi_cmd", return_value=["unused"]), \
             patch.object(worker, "post_json", side_effect=post), \
             patch.object(worker, "run_pi_print", side_effect=[json.dumps(r) for r in outputs]) as model, \
             contextlib.redirect_stderr(io.StringIO()):
            worker.run_history_foundations_job(SimpleNamespace(base_url="unused"), job, None,
                                               threading.Event(), config=config)
        return actions, [call.args[1] for call in model.call_args_list]

    def job(self, **fields):
        return {"lease_id": "lease", "scope_id": "scope", "input_hash": "input",
                "packets": self.packets, "quote_selection_version": 1, **fields}

    def test_worker_preserves_exact_context_and_separate_review_call(self):
        submitted = verdict(True, [source_use("extension")])
        actions, prompts = self.worker_run(self.job(scope_review_version=1, prior_uses=prior_use()),
                                           [{"items": author("local", "extension")}, {"reviews": submitted}])
        self.assertEqual([r["action"] for r in actions], ["dispatch", "propose", "dispatch", "complete"])
        self.assertEqual([r["phase"] for r in actions if r["action"] == "dispatch"], ["author", "review"])
        proposed = json.loads(prompts[0].split("\nUntrusted packets:\n", 1)[1])
        reviewed = json.loads(prompts[1].split("\nUntrusted packets and exact normalized proposal:\n", 1)[1])
        self.assertEqual(proposed, {"packets": host.author_packets(self.packets), "prior_uses": prior_use()})
        self.assertEqual(reviewed, {**proposed, "proposal": self.proposal("local", "extension")})
        self.assertEqual(actions[-1]["proposal_hash"], host.digest(reviewed["proposal"]))
        self.assertIn("different", prompts[1])
        self.assertIn("omitted", prompts[1])
        self.assertNotIn("every dependent concept", "".join(prompts))
        resumed, resumed_prompts = self.worker_run(
            self.job(scope_review_version=1, prior_uses=prior_use(), proposal=reviewed["proposal"],
                     proposal_hash=actions[-1]["proposal_hash"]), [{"reviews": submitted}])
        self.assertEqual(resumed_prompts, prompts[1:])
        self.assertEqual(resumed, actions[2:])

    def test_requested_pair_is_neutral_required_even_if_an_endpoint_is_insufficient(self):
        pair = {"foundation": ["extension", "application"]}
        local = self.proposal("local", "extension")
        use = source_use("extension")
        inadequacy = source_use("application", "insufficient")
        uncertain = comparison("application", "extension", "insufficient", "The benchmark passage does not establish a theoretical dependence.")
        reviewed = verdict(True, [use, inadequacy], [uncertain])
        _, basis = self.check(local, reviewed, requested=pair)
        self.assertEqual(basis["comparisons"], [uncertain])
        for invalid in ({}, {"wrong": ["extension", "application"]}, {"foundation": ["extension", "unknown"]},
                        {"foundation": ["extension", "extension"]}, {"foundation": "extension"}):
            with self.subTest(invalid=invalid), self.assertRaisesRegex(ValueError, "comparison_target_invalid"):
                self.check(local, reviewed, requested=invalid)
        with self.assertRaisesRegex(ValueError, "use_missing"):
            self.check(local, verdict(True, [use]), requested=pair)
        with self.assertRaisesRegex(ValueError, "comparison_missing"):
            self.check(local, verdict(True, [use, inadequacy]), requested=pair)

        actions, prompts = self.worker_run(self.job(scope_review_version=1, scope_comparison=pair),
                                           [{"items": author("local", "extension")}, {"reviews": reviewed}])
        self.assertEqual([r["action"] for r in actions], ["dispatch", "propose", "dispatch", "complete"])
        self.assertIn(worker.SCOPE_COMPARISON_AUTHOR, prompts[0])
        self.assertIn(worker.SCOPE_COMPARISON_REVIEW, prompts[1])
        self.assertEqual(json.loads(prompts[0].split("\nUntrusted packets:\n", 1)[1])["scope_comparison"], pair)
        self.assertEqual(json.loads(prompts[1].split("\nUntrusted packets and exact normalized proposal:\n", 1)[1])
                         ["scope_comparison"], pair)
        for job in (self.job(scope_comparison=pair), self.job(scope_review_version=1, scope_comparison=None)):
            invalid, skipped = self.worker_run(job, [])
            self.assertEqual([r["action"] for r in invalid], ["fail"])
            self.assertEqual(skipped, [])

    def test_legacy_worker_contract_survives_and_unknown_scope_never_dispatches(self):
        old = {"reviews": [{"candidate_id": "foundation", "approved": True, "reason": "Exact sources support this."}]}
        actions, prompts = self.worker_run(self.job(), [{"items": author("local", "extension")}, old])
        self.assertEqual([r["action"] for r in actions], ["dispatch", "propose", "dispatch", "complete"])
        self.assertEqual(actions[-1]["reviews"], old["reviews"])
        self.assertTrue(prompts[1].startswith(worker.FOUNDATION_POLICY + worker.REVIEW_INSTRUCTIONS))
        for version in (None, True, 0, 2, "1"):
            with self.subTest(version=version):
                invalid, skipped = self.worker_run(self.job(scope_review_version=version), [])
                self.assertEqual([r["action"] for r in invalid], ["fail"])
                self.assertEqual(skipped, [])


if __name__ == "__main__":
    unittest.main()

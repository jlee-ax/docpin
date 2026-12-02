"""Verify both sides of the source-selected foundation author protocol offline."""
import copy
import json
from pathlib import Path
import re
import sys
import unittest

APP = Path(__file__).resolve().parents[1] / "plugins" / "docpin" / "app"
sys.path[:0] = [str(APP), str(APP / "scripts")]

from paper_agent import history_foundations as host
import pi_history_foundations as worker


def packet(candidate="root"):
    peer = "method"
    rows = [("paper-A", "p1", candidate, 'Set t = 2.5. Under “A”, paths coincide!'),
            ("paper-B", "p7", peer, 'Formula (β ≥ 2.5) requires A. This gives the bound.')]
    return {"id": candidate, "label": candidate, "summary": "", "kind": "concept", "truncated": False,
            "dependencies": [{"id": peer, "label": peer, "relation": "derives"}], "evidence": [
                {"index": i, "source_id": source, "generation": "g1", "evidence_id": eid,
                 "node_ids": [node], "text": text}
                for i, (source, eid, node, text) in enumerate(rows)]}


def proposal(refs):
    return [{"candidate_id": "root", "role": "formal_prerequisite", "scope": "local",
             "reason": "A is required.", "principle": "Paths coincide under A.",
             "dependencies": [{"node_id": "method", "explanation": "The bound uses A.", "references": refs}]}]


class SourceQuotes(unittest.TestCase):
    def setUp(self):
        self.packets = [packet()]
        self.visible = host.author_packets(self.packets)
        self.labels = ["1.1.2", "1.2.1"]

    def test_public_numbers_bound_wire_exact_review_and_provenance(self):
        self.assertEqual(self.visible[0]["evidence"][0]["spans"], [
            {"id": "1.1.1", "text": "Set t = 2.5."},
            {"id": "1.1.2", "text": "Under “A”, paths coincide!"}])
        author = proposal(self.labels)
        bound = worker._authored_items(json.dumps({"items": author}), self.packets, select_spans=True)
        self.assertNotIn('“A”', str(bound))
        for label, qualified in zip(self.labels, bound[0]["dependencies"][0]["references"]):
            self.assertRegex(qualified, re.escape(label) + r"@[a-f0-9]{16}$")
        canonical, mapped = host.normalize_proposal(bound, self.packets, select_spans=True)
        quotes = canonical[0]["dependencies"][0]["references"]
        self.assertEqual(quotes, [{"index": 0, "quote": "Under “A”, paths coincide!"},
                                  {"index": 1, "quote": "Formula (β ≥ 2.5) requires A."}])
        self.assertEqual(host.validate_proposal(canonical, self.packets), mapped)
        for i, ref in enumerate(mapped[0]["dependencies"][0]["references"]):
            original = self.packets[0]["evidence"][i]
            self.assertEqual(ref, {k: original[k] for k in ("source_id", "generation", "evidence_id")}
                             | {"quote": quotes[i]["quote"]})
            self.assertIn(ref["quote"], original["text"])
        self.assertEqual(author, proposal(self.labels))
        self.assertEqual(self.packets, [packet()])
        self.assertEqual(host.bind_author_selections(author, self.packets), bound)

    def test_wrong_wire_and_bad_ids_cannot_reach_the_reviewer(self):
        canonical = proposal([{"index": 0, "quote": "Under “A”, paths coincide!"},
                              {"index": 1, "quote": "Formula (β ≥ 2.5) requires A."}])
        with self.assertRaisesRegex(ValueError, "foundation_reference_invalid"):
            host.normalize_proposal(canonical, self.packets, select_spans=True)
        with self.assertRaisesRegex(ValueError, "foundation_unknown_span"):
            host.normalize_proposal(proposal(self.labels), self.packets, select_spans=True)
        # A valid old partial quote can still be read from a legacy checkpoint.
        canonical[0]["dependencies"][0]["references"][0]["quote"] = "paths coincide"
        self.assertEqual(host.normalize_proposal(canonical, self.packets, select_spans=False)[0], canonical)
        for refs, rule in ((["1.9.7", self.labels[1]], "unknown_span"),
                           (self.labels + self.labels[:1], "duplicate_span"),
                           (self.labels[:1], "endpoint"),
                           ([{"index": 0, "quote": "fabricated"}], "reference")):
            with self.subTest(refs=refs), self.assertRaisesRegex(worker._InvalidAuthorOutput, rule):
                worker._authored_items(json.dumps({"items": proposal(refs)}), self.packets, select_spans=True)

    def test_selection_is_bound_to_candidate_source_and_original_frozen_record(self):
        bound = host.bind_author_selections(proposal(self.labels), self.packets)
        for field, value in (("generation", "g2"), ("source_id", "other-doc"), ("evidence_id", "other-id"),
                             ("text", self.packets[0]["evidence"][0]["text"] + " A new sentence.")):
            stale = copy.deepcopy(self.packets)
            stale[0]["evidence"][0][field] = value
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, "unknown_span"):
                host.normalize_proposal(bound, stale, select_spans=True)
        other = packet("other")
        stolen = copy.deepcopy(bound)
        stolen[0]["candidate_id"] = "other"
        with self.assertRaisesRegex(ValueError, "unknown_span"):
            host.normalize_proposal(stolen, [other], select_spans=True)
        both = [*self.packets, other]
        negative = {"candidate_id": "other", "role": "not_foundational", "scope": "local",
                    "principle": "", "reason": "No premise.", "dependencies": []}
        with self.assertRaisesRegex(ValueError, "unknown_span"):
            host.bind_author_selections([*proposal(["2.1.1", self.labels[1]]), negative], both)
        # A stale job with different frozen evidence cannot have the same request binding.
        def binding(packets):
            job = {"scope_id": "scope", "config": {"model": "demo"}, "packets": packets, "inputs": {"root": "fp"}}
            host.bind_source_assessment(job)
            self.assertEqual(job["quote_selection_version"], 1)
            return job["input_hash"]
        self.assertEqual(binding(self.packets), binding(copy.deepcopy(self.packets)))
        self.assertNotEqual(binding(self.packets), binding(stale))

    def test_bounded_coverage_with_long_math_unicode_and_punctuation(self):
        fixtures = ["\n  지수 α와 β는 다르다. 这是真的吗？是的。\n",
                    "   " + "∑ᵢ₌₁ⁿ(βᵢ·𝐱ᵢ)≠𝟘" * 250 + "   ",
                    "word " * 698, ". a " * 873, "   ", "x\n\ny",
                    "Quoted decimal “3.14.” Next sentence. 短。短！"]
        for text in fixtures:
            self.packets[0]["evidence"][0]["text"] = text
            records = host.author_packets(self.packets)[0]["evidence"]
            spans = records[0]["spans"]
            self.assertNotIn("text", records[0])
            self.assertLessEqual(len(spans), 50)
            cursor = 0
            for number, span in enumerate(spans, 1):
                self.assertEqual(span["id"], f"1.1.{number}")
                self.assertTrue(1 <= len(span["text"]) <= 450)
                at = text.index(span["text"], cursor)
                self.assertFalse(text[cursor:at].strip())
                cursor = at + len(span["text"])
            self.assertFalse(text[cursor:].strip())

    def test_repeated_text_in_different_positions_cannot_double_count_same_record(self):
        self.packets[0]["evidence"][0]["text"] = "Repeated. Repeated."
        with self.assertRaisesRegex(ValueError, "duplicate_span"):
            host.bind_author_selections(proposal(["1.1.1", "1.1.2", "1.2.1"]), self.packets)


if __name__ == "__main__":
    unittest.main()

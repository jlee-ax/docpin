"""Exercise trust decisions offline. No GitHub credentials, Actions or network."""
from copy import deepcopy
from datetime import datetime, timezone, timedelta
from io import BytesIO
import json
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from zipfile import ZipFile

import distribution_policy as p


class DistributionChecks(unittest.TestCase):
    def setUp(self):
        self.now = datetime.now(timezone.utc)
        self.repo = "unit/example"
        self.commit, self.digest = "c" * 40, "b" * 64
        self.run = dict(id=23, head_sha=self.commit, run_attempt=1, status="completed", event="push",
                        head_branch="main", conclusion="success", path=p.WORKFLOW,
                        created_at=self.now.isoformat(), repository={"full_name": self.repo},
                        head_repository={"full_name": self.repo})
        self.jobs, self.items, self.bytes = [], [], {}
        for number, label in enumerate(p.RUNNERS):
            tests = p.TESTS | {"Upload main receipt"}
            if label == "ubuntu-latest":
                tests.update({"Workspace browser tests", "Update and submission browser tests"})
            self.jobs.append(dict(name=f"verify ({label})", head_sha=self.commit, runner_id=100+number,
                                  labels=[label], conclusion="success",
                                  steps=[dict(name=t, conclusion="success") for t in tests]))
            stream = BytesIO()
            with ZipFile(stream, "w") as z:
                z.writestr("verification.json", json.dumps(dict(sha256=self.digest, commit=self.commit,
                    label=label, platform=p.RUNNERS[label], os=label, image="build", python="3.12.10", node="v24.1")))
            blob = self.bytes[number] = stream.getvalue()
            self.items.append(dict(id=number, name=p.receipt_name(label, 1, self.digest), expired=False,
                size_in_bytes=len(blob), digest="sha256:"+p.sha(blob), workflow_run=self.run.copy()))

    def eligible(self, **kwargs):
        args = dict(run=self.run, jobs=self.jobs, artifacts=self.items, repo=self.repo, commit=self.commit,
                    digest=self.digest, now=self.now, read=lambda repo, number: self.bytes[number])
        return p.reusable(**{**args, **kwargs})

    def test_only_same_main(self):
        self.assertTrue(self.eligible())
        for key, value in dict(event="pull_request", head_branch="fork", run_attempt=2, conclusion="failure",
                              path="other", head_repository={"full_name":"other/repo"}).items():
            with self.subTest(key=key):
                self.assertFalse(self.eligible(run={**self.run, key:value}))
        self.assertFalse(self.eligible(commit="d"*40))
        self.assertFalse(self.eligible(digest="d"*64))
        self.assertFalse(self.eligible(now=self.now+timedelta(days=2)))

    def test_missing_ineligible_or_replaced_os(self):
        for index in range(3):
            with self.subTest(index=index):
                jobs = deepcopy(self.jobs)
                jobs[index]["conclusion"] = "skipped"
                self.assertFalse(self.eligible(jobs=jobs))
                jobs[index]["conclusion"] = "success"
                jobs[index]["steps"][0]["conclusion"] = "cancelled"
                self.assertFalse(self.eligible(jobs=jobs))
                jobs.pop(index)
                self.assertFalse(self.eligible(jobs=jobs))
        self.assertFalse(self.eligible(artifacts=self.items[1:]))
        self.assertFalse(self.eligible(artifacts=[self.items[0]]*3))
        self.items[0]["expired"] = True
        self.assertFalse(self.eligible())

    def test_tamper(self):
        self.bytes[1] = self.bytes[1].replace(b"3.12", b"3.11")
        self.assertFalse(self.eligible())
        self.bytes[1] = self.bytes[2]
        self.items[1].update(digest=self.items[2]["digest"], size_in_bytes=len(self.bytes[1]))
        self.assertFalse(self.eligible())

    def test_docs_diff_checks_every_path_and_mode(self):
        def row(path, modes=b"100644 100644", status=b"M"):
            return b":" + modes + b" abc def " + status + b"\0" + path + b"\0"

        docs = b"".join(row(path) for path in p.GUIDES) + row(b"docs/images/automatic-update-settings.png",
                                                               b"000000 100644", b"A")
        self.assertTrue(p.documentation_diff(docs))
        self.assertTrue(p.documentation_diff(row(b"docs/images/old.png", b"100644 000000", b"D")))
        self.assertFalse(p.documentation_diff(b""))
        self.assertFalse(p.documentation_diff(docs[:-1]))
        for path in (b"plugins/docpin/README.md", b"plugins/docpin/skills/manage/SKILL.md",
                     b"docs/evaluation/stable-0.1.50.json", b".github/workflows/release-check.yml",
                     b"LICENSE", b"AGENTS.md", b"docs/images/unknown.js", b"README.md\nother"):
            with self.subTest(path=path):
                self.assertFalse(p.documentation_diff(docs + row(path)))
        for mode in (b"120000", b"100755", b"160000"):
            self.assertFalse(p.documentation_diff(row(b"README.md", b"000000 " + mode, b"A")))
        many = b"".join(row(f"docs/images/{i}.png".encode()) for i in range(301))
        self.assertTrue(p.documentation_diff(many))
        self.assertFalse(p.documentation_diff(many + row(b"tools/build_release.py")))

    def test_scope_uses_complete_push_and_exact_pr_merge(self):
        with TemporaryDirectory() as folder, patch.object(p, "ROOT", Path(folder)):
            def git(*args):
                return subprocess.check_output(["git", "-c", "user.name=CI", "-c", "user.email=ci@example.org",
                                                "-c", "commit.gpgSign=false", *args], cwd=folder, text=True).strip()

            def commit(name):
                (p.ROOT / name).write_text("content", encoding="utf-8")
                git("add", name)
                git("commit", "-qm", name)
                return git("rev-parse", "HEAD")

            event = p.ROOT / "event.json"
            env = dict(GITHUB_EVENT_NAME="push", GITHUB_REF="refs/heads/main", GITHUB_EVENT_PATH=str(event))

            def classify(payload, sha):
                event.write_text(json.dumps(payload), encoding="utf-8")
                return p.documentation_only(dict(env, GITHUB_SHA=sha))

            git("init", "-q")
            start = commit("README.md")
            base = commit("app.py")
            head = commit("README.ko.md")
            push = dict(before=base, after=head, forced=False)
            self.assertTrue(classify(push, head))
            self.assertFalse(classify(dict(push, before=start), head))
            self.assertFalse(classify(dict(push, forced=True), head))
            self.assertFalse(classify(dict(push, before="0"*40), head))
            self.assertFalse(classify(dict(push, after=base), head))
            self.assertFalse(classify(push, base))
            for name, ref in (("workflow_dispatch", "refs/heads/main"), ("push", "refs/tags/v"+p.VERSION)):
                env.update(GITHUB_EVENT_NAME=name, GITHUB_REF=ref)
                self.assertFalse(classify(push, head))
            env.update(GITHUB_EVENT_NAME="pull_request", GITHUB_REF="refs/pull/12/merge")
            merge = git("commit-tree", "HEAD^{tree}", "-p", base, "-p", head, "-m", "PR")
            git("update-ref", "HEAD", merge)
            pr = dict(base=dict(ref="main", sha=base), head=dict(sha=head))
            self.assertTrue(classify(dict(pull_request=pr), merge))
            self.assertFalse(classify(dict(pull_request=dict(pr, head=dict(sha=start))), merge))
            self.assertFalse(classify(dict(pull_request={}), merge))
            git("mv", "app.py", "README.ja.md")
            git("commit", "-qm", "move out of package")
            end = git("rev-parse", "HEAD")
            env.update(GITHUB_EVENT_NAME="push", GITHUB_REF="refs/heads/main")
            self.assertFalse(classify(dict(before=merge, after=end, forced=False), end))

    def test_docs_gate_rechecks_scope_and_propagates_validation_failure(self):
        env = dict(GITHUB_REPOSITORY=self.repo, GITHUB_SHA=self.commit, GITHUB_REF="refs/heads/main",
                   GITHUB_EVENT_NAME="push", VERIFY_RESULT="skipped", PROOF_RESULT="skipped",
                   SCOPE_RESULT="success", DOCS_SHA=self.commit)
        with (patch.dict(p.os.environ, env, clear=True), patch.object(p.sys, "argv", ["policy", "gate"]),
              patch.object(p, "documentation_only", return_value=True) as scope,
              patch.object(p.subprocess, "run") as verify, patch.object(p, "output") as output):
            p.main()
            verify.assert_called_once_with([p.sys.executable, "-B", "tools/verify_release.py"],
                                           cwd=p.ROOT, check=True)
            output.assert_not_called()
            verify.side_effect = subprocess.CalledProcessError(1, "verify_release.py")
            with self.assertRaises(subprocess.CalledProcessError):
                p.main()
            for changes in (dict(DOCS_SHA="a"*40), dict(SCOPE_RESULT="failure"),
                            dict(VERIFY_RESULT="failure"), dict(PROOF_RESULT="success"), dict(REUSE_RUN="23")):
                with self.subTest(changes=changes), patch.dict(p.os.environ, changes), self.assertRaises(SystemExit):
                    p.main()
            scope.return_value = False
            with self.assertRaises(SystemExit):
                p.main()
        self.assertFalse(self.eligible(jobs=[{"name": "scope"}, {"name": "distribution-gate"}]))

    def test_gate_requires_os_success_and_never_accepts_pr_reuse(self):
        env = dict(GITHUB_REPOSITORY=self.repo, GITHUB_SHA="merge", GITHUB_REF="refs/pull/1/merge",
                   GITHUB_EVENT_NAME="pull_request", VERIFY_RESULT="success", PROOF_RESULT="skipped",
                   GITHUB_RUN_ID="12", PR_HEAD=self.commit)
        with patch.dict(p.os.environ, env, clear=True), patch.object(p.sys, 'argv', ['policy','gate']), \
                patch.object(p, 'records', return_value=self.jobs):
            p.main()
            p.os.environ.update(VERIFY_RESULT="skipped", PROOF_RESULT="success", REUSE_RUN="23")
            with self.assertRaises(SystemExit):
                p.main()
            p.os.environ.update(GITHUB_REF=f"refs/tags/v{p.VERSION}", GITHUB_EVENT_NAME="push")
            p.main()
            p.os.environ["REUSE_RUN"] = ""
            with self.assertRaises(SystemExit):
                p.main()

    def test_tag_gate_requires_proof_even_with_successful_os_checks(self):
        env = dict(GITHUB_REPOSITORY=self.repo, GITHUB_SHA=self.commit,
                   GITHUB_REF=f"refs/tags/v{p.VERSION}", GITHUB_EVENT_NAME="push",
                   VERIFY_RESULT="success", PROOF_RESULT="success", GITHUB_RUN_ID="12")
        with patch.dict(p.os.environ, env, clear=True), patch.object(p.sys, "argv", ["policy", "gate"]), \
                patch.object(p, "records", return_value=self.jobs):
            p.main()
            for status in ("skipped", "cancelled", "failure", ""):
                p.os.environ["PROOF_RESULT"] = status
                with self.subTest(status=status), self.assertRaises(SystemExit):
                    p.main()

    def test_invalid_distribution_blocks_receipt_creation_and_tag_reuse(self):
        env = dict(GITHUB_REPOSITORY=self.repo, GITHUB_SHA=self.commit, GITHUB_EVENT_NAME="push")
        for action, ref in (("resolve", f"refs/tags/v{p.VERSION}"), ("record", "refs/heads/main")):
            with (
                self.subTest(action=action),
                patch.dict(p.os.environ, dict(env, GITHUB_REF=ref), clear=True),
                patch.object(p.sys, "argv", ["policy", action]),
                patch.object(p, "tree", return_value={}),
                patch.object(p, "verify_distribution", side_effect=ValueError("bad release docs")),
                patch.object(p, "trusted_main", return_value="23") as lookup,
                patch.object(p, "output") as output,
            ):
                with self.assertRaisesRegex(ValueError, "bad release docs"):
                    p.main()
                lookup.assert_not_called()
                output.assert_not_called()

    def test_update_checks_cannot_be_skipped_or_removed(self):
        for index, label in enumerate(p.RUNNERS):
            checks = ["Automatic updates", "In-flight submissions"]
            if label == "ubuntu-latest":
                checks.append("Update and submission browser tests")
            for name in checks:
                for conclusion in ("skipped", "failure", None):
                    with self.subTest(label=label, step=name, conclusion=conclusion):
                        jobs = deepcopy(self.jobs)
                        steps = jobs[index]["steps"]
                        steps[:] = [step for step in steps if step["name"] != name]
                        if conclusion:
                            steps.append({"name": name, "conclusion": conclusion})
                        self.assertFalse(p.matrix_passed(jobs, self.commit))
                        self.assertFalse(self.eligible(jobs=jobs))

    def check_required_steps(self, workflow):
        for item in p.TESTS | {"Workspace browser tests", "Update and submission browser tests",
                              "Upload main receipt"}:
            self.assertEqual(workflow.count("- name: "+item+"\n"), 1)
        self.assertTrue((p.ROOT / "tools/test_stable_update_idle.py").is_file())
        # Pin the whole step: YAML folds indented continuations into the
        # command, so matching just the run: line can hide a filtered suite.
        for name, body in {
            "Stable update recovery": "run: python -B -m unittest discover -s tools -p 'test_stable*.py'",
            "Automatic updates": "working-directory: tools\n        run: python -B -m unittest -v test_app_updates",
            "In-flight submissions": "working-directory: tools\n        run: python -B -m unittest -v test_update_submissions",
            "Update and submission browser tests": (
                "if: runner.os == 'Linux'\n        env:\n          PLAYWRIGHT_BROWSER_CHANNEL: chrome\n"
                '        run: PLAYWRIGHT_MODULE="$PWD/tools/browser/node_modules/playwright-core" '
                'node tools/test_suggestion_submit_browser.mjs'
            ),
        }.items():
            self.assertIn(f"\n      - name: {name}\n        {body}\n      - name: ", workflow)
        self.assertIn("os: [ubuntu-latest, macos-latest, windows-latest]", workflow)
        self.assertIn("cancel-in-progress: " + "$" + "{{ github.event_name == 'pull_request' }}", workflow)
        self.assertIn("needs: [tag-proof, scope]", workflow)
        self.assertIn("needs: [tag-proof, scope, verify]", workflow)
        self.assertIn("(needs.scope.result != 'success' || needs.scope.outputs.docs_sha != github.sha) &&", workflow)
        self.assertIn("run: python3 -B tools/distribution_policy.py scope\n", workflow)
        self.assertIn("run: python3 -B tools/distribution_policy.py gate\n", workflow)
        self.assertNotIn("paths-ignore:", workflow)
        self.assertNotIn("continue-on-error:", workflow)

    def test_workflow_keeps_required_steps(self):
        self.check_required_steps((p.ROOT / p.WORKFLOW).read_text(encoding="utf8"))

    def test_reject_partial_or_ignored_update_runs(self):
        workflow = (p.ROOT / p.WORKFLOW).read_text(encoding="utf8")
        command = "node tools/test_suggestion_submit_browser.mjs"
        for substitute in ("echo " + command, command + " --case selected",
                           command + "\n          --case late-startup-after-library",
                           command + "\n          || echo skipped"):
            with self.subTest(command=substitute), self.assertRaises(AssertionError):
                self.check_required_steps(workflow.replace(command, substitute))


if __name__ == "__main__":
    unittest.main()

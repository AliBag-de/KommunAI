from kommunai.reports import validate_review_report
from kommunai.types import ExpectedReviewMeta, ReviewRequest
from tests.support import FakeDriver, Repo


class Reports(Repo):
    def test_measurements_and_identity(self):
        req = ReviewRequest("T", 1, 1, "claude", "claude-test", self.sha, self.tree,
                            self.root, "review", expected_locality="cloud")
        report = FakeDriver("claude").run_review(req).candidate_markdown
        expected = ExpectedReviewMeta("T", 1, "claude", self.sha, self.tree,
                                      "anthropic", "cloud", 1250)
        self.assertTrue(validate_review_report(report, expected).is_valid)
        for original, replacement, error in [
            ("task_id: T", "task_id: U", "WRONG_TASK"),
            ("round: 1", "round: 2", "WRONG_ROUND"),
            ("agent: claude", "agent: agy", "WRONG_AGENT"),
            (self.sha, "0" * 40, "WRONG_COMMIT"),
            (self.tree, "0" * 40, "WRONG_TREE"),
            (self.sha, "z" * 40, "WRONG_COMMIT"),
            (self.tree, self.tree[:8], "WRONG_TREE"),
            ("provider: anthropic", "provider: ", "INVALID_PROVIDER_OR_LOCALITY"),
            ("round: 1", "round: one", "WRONG_ROUND"),
            ("task_id: T", "task_id T", "MISSING_HEADER"),
            ("model: claude-test", "model: ", "MISSING_MODEL"),
            ("provider: anthropic", "provider: google", "INVALID_PROVIDER_OR_LOCALITY"),
            ("duration_ms: 1250", "duration_ms: -1", "INVALID_PROCESS_METRICS"),
            ("duration_ms: 1250", "duration_ms: abc", "INVALID_PROCESS_METRICS"),
            ("## Findings", "Findings", "PLAN_OUTPUT_REJECTED"),
            ("requested", "unknown", "MISSING_MODEL"),
            ("cloud", "local", "INVALID_PROVIDER_OR_LOCALITY"),
            ("duration_ms: 1250", "duration_ms: 999", "INVALID_PROCESS_METRICS"),
            ("exit_code: 0", "exit_code: 1", "INVALID_PROCESS_METRICS"),
            ("COMPLETED", "TIMEOUT", "INVALID_PROCESS_METRICS"),
            ("## Summary", "Summary", "PLAN_OUTPUT_REJECTED"),
            ("verdict: FINDINGS", "verdict: UNKNOWN", "INVALID_VERDICT"),
            ("---", "", "MISSING_HEADER"),
        ]:
            with self.subTest(field=original):
                result = validate_review_report(report.replace(original, replacement), expected)
                self.assertEqual((result.is_valid, result.error_code), (False, error))

        both = report.replace(self.sha, "bad").replace(self.tree, "bad")
        self.assertEqual(validate_review_report(both, expected).error_code, "WRONG_COMMIT")
        prefix = report.split("## Findings")[0] + "## Findings\n"
        for body, tagged in [
            ("- [HIGH] detail", True), ("- [MEDIUM] detail", True), ("- [LOW] detail", True),
            ("- [HIGH] ", False), ("- [INFO] detail", False), ("plain text", False),
            ("~~~\n- [HIGH] example\n~~~", False),
            ("```\n# Plan\n- [LOW] example\n```", False),
            ("- [LOW] detail\n# Planning", True),
        ]:
            for verdict in ("FINDINGS", "NO_FINDINGS"):
                with self.subTest(body=body, verdict=verdict):
                    raw = prefix.replace("requested", "reported").replace("verdict: FINDINGS", "verdict: " + verdict)
                    result = validate_review_report(raw + body + "\n", expected)
                    valid = tagged == (verdict == "FINDINGS")
                    self.assertEqual(result.is_valid, valid, result)
                    if not valid:
                        self.assertEqual(result.error_code, "INVALID_VERDICT")
        for title in ("# pLaN", "## Implementation Plan: test", "### Proposed Plan", "###### Uygulama Plan\u0131"):
            with self.subTest(title=title):
                self.assertEqual(validate_review_report(report + title + "\n", expected).error_code,
                                 "PLAN_OUTPUT_REJECTED")

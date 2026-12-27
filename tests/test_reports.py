from kommunai.reports import validate_review_report
from kommunai.types import ExpectedReviewMeta, ReviewRequest
from tests.support import FakeDriver, Repo


class Reports(Repo):
    def test_measurements_and_identity(self):
        req = ReviewRequest("T", 1, 1, "claude", "claude-test", self.sha, self.tree,
                            self.root, "review")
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
            ("requested", "unknown", "MISSING_MODEL"),
            ("cloud", "local", "INVALID_PROVIDER_OR_LOCALITY"),
            ("1250", "999", "INVALID_PROCESS_METRICS"),
            ("exit_code: 0", "exit_code: 1", "INVALID_PROCESS_METRICS"),
            ("COMPLETED", "TIMEOUT", "INVALID_PROCESS_METRICS"),
            ("## Summary", "Summary", "PLAN_OUTPUT_REJECTED"),
            ("verdict: FINDINGS", "verdict: UNKNOWN", "INVALID_VERDICT"),
            ("---", "", "MISSING_HEADER"),
        ]:
            with self.subTest(field=original):
                result = validate_review_report(report.replace(original, replacement), expected)
                self.assertEqual((result.is_valid, result.error_code), (False, error))

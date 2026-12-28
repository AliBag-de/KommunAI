"""Review report validator and deterministic Markdown renderers (Contract S5, S7.2)."""

from __future__ import annotations

import re

from kommunai.types import (
    ExpectedReviewMeta,
    ReviewViewSnapshot,
    RoundReportBadge,
    TaskViewSnapshot,
    ValidationResult,
)

UNVERIFIED_MODEL_TAG = "unverified / dogrulanmadi"

_VALID_MODEL_SOURCES = frozenset({"reported", "requested"})
_VALID_LOCALITIES = frozenset({"cloud", "local"})
_VALID_VERDICTS = frozenset({"FINDINGS", "NO_FINDINGS"})
_CLOSED_ROUND_STATES = frozenset({"REVIEWED", "INCOMPLETE"})

_HEADER_KEY_RE = re.compile(r"^[a-z][a-z0-9_]*$")
_NON_NEG_INT_RE = re.compile(r"^(?:0|[1-9][0-9]*)$")
_SIGNED_INT_RE = re.compile(r"^(?:0|-?[1-9][0-9]*)$")
_HEX40_RE = re.compile(r"^[0-9a-f]{40}$")
_FENCE_OPEN_RE = re.compile(r"^[ ]{0,3}(`{3,}|~{3,})")
_HEADING_RE = re.compile(r"^[ ]{0,3}(#{1,6})[ \t]+(.+?)[ \t]*$")
_HEADING_CLOSING_RE = re.compile(r"(?:^|[ \t]+)#+$")
_MODEL_DISPLAY_LINE_RE = re.compile(r"^[ \t]*Model Display[ \t]*:", re.IGNORECASE)

# Contract S5.3 fixed format rules
_TAGGED_FINDING_RE = re.compile(r"^- \[(?:HIGH|MEDIUM|LOW)\] .*\S.*$")
_PLAN_HEADING_RE = re.compile(
    r"^(?:(?:implementation|proposed)[ \t]+plan|plan|uygulama[ \t]+plan[i"
    "\u0130\u0131"
    r"]"
    "\u0307?"
    r")(?:[ \t]*:.*)?$",
    re.IGNORECASE,
)


def _normalize_newlines(text: str) -> str:
    return text.replace("\r\n", "\n").replace("\r", "\n")


def _single_line(value: str | None) -> str:
    if value is None:
        return "-"
    cleaned = " ".join(_normalize_newlines(value).splitlines()).strip()
    return cleaned if cleaned else "-"


def _fail(error_code: str, error_detail: str) -> ValidationResult:
    return ValidationResult(
        is_valid=False,
        verdict=None,
        error_code=error_code,
        error_detail=error_detail,
        normalized_markdown="",
    )


def _parse_frontmatter(text: str) -> tuple[dict[str, str], str] | tuple[None, str]:
    """Parse strict `--- ... ---` frontmatter block and return (header_dict, body)."""
    if not text:
        return None, "Report is empty; missing frontmatter header."

    lines = text.split("\n")
    if lines[0] != "---":
        return None, "Report must start on line 1 with '---' frontmatter delimiter."

    closing_idx: int | None = None
    for idx in range(1, len(lines)):
        if lines[idx] == "---":
            closing_idx = idx
            break

    if closing_idx is None:
        return None, "Missing closing '---' frontmatter delimiter."

    header_lines = lines[1:closing_idx]
    if not header_lines:
        return None, "Frontmatter header block is empty."

    header: dict[str, str] = {}
    for line_no, raw_line in enumerate(header_lines, start=2):
        if ":" not in raw_line:
            return None, f"Malformed header line {line_no}: expected 'key: value'."
        key, raw_val = raw_line.split(":", 1)
        if not _HEADER_KEY_RE.fullmatch(key):
            return None, f"Invalid header key on line {line_no}: {key!r}."
        if key in header:
            return None, f"Duplicate header key on line {line_no}: {key!r}."
        value = raw_val.strip()
        if "\x00" in value:
            return None, f"Header value on line {line_no} contains NUL byte."
        header[key] = value

    body = "\n".join(lines[closing_idx + 1 :])
    return header, body


def _match_fence_open(line: str) -> tuple[str, int] | None:
    match = _FENCE_OPEN_RE.match(line)
    if match is None:
        return None
    marker = match.group(1)
    if marker[0] == "`" and "`" in line[match.end() :]:
        return None
    return marker[0], len(marker)


def _is_fence_close(line: str, fence_char: str, fence_len: int) -> bool:
    stripped = line.lstrip(" ")
    leading_spaces = len(line) - len(stripped)
    return (
        leading_spaces <= 3
        and stripped.startswith(fence_char * fence_len)
        and stripped.rstrip(" \t").strip(fence_char) == ""
    )


def _parse_heading(line: str) -> tuple[int, str] | None:
    """Parse an ATX Markdown heading into (level, title) without closing hashes."""
    match = _HEADING_RE.match(line)
    if match is None:
        return None
    level = len(match.group(1))
    title = _HEADING_CLOSING_RE.sub("", match.group(2).strip()).strip()
    return level, title


def _scan_body_structure(
    body_lines: list[str],
) -> tuple[list[tuple[int, str, int]], int]:
    """Return (headings, tagged_finding_count) outside fenced code blocks."""
    headings: list[tuple[int, str, int]] = []
    tagged_finding_count = 0

    fence_char: str | None = None
    fence_len = 0
    current_h2: str | None = None

    for idx, line in enumerate(body_lines):
        if fence_char is not None:
            if _is_fence_close(line, fence_char, fence_len):
                fence_char = None
                fence_len = 0
            continue

        fence_open = _match_fence_open(line)
        if fence_open is not None:
            fence_char, fence_len = fence_open
            continue

        heading = _parse_heading(line)
        if heading is not None:
            level, title = heading
            headings.append((level, title, idx))
            if level <= 2:
                current_h2 = title if level == 2 else None
            continue

        if current_h2 == "Findings" and _TAGGED_FINDING_RE.match(line):
            tagged_finding_count += 1

    return headings, tagged_finding_count


def _strip_model_display_lines(raw_lines: list[str]) -> list[str]:
    """Remove non-fenced Model Display lines before headings and inside ## Summary."""
    result: list[str] = []
    fence_char: str | None = None
    fence_len = 0
    seen_heading = False
    current_h2: str | None = None
    skipped_previous = False

    for line in raw_lines:
        if fence_char is not None:
            result.append(line)
            skipped_previous = False
            if _is_fence_close(line, fence_char, fence_len):
                fence_char = None
                fence_len = 0
            continue

        fence_open = _match_fence_open(line)
        if fence_open is not None:
            fence_char, fence_len = fence_open
            result.append(line)
            skipped_previous = False
            continue

        heading = _parse_heading(line)
        if heading is not None:
            level, title = heading
            seen_heading = True
            if level <= 2:
                current_h2 = title if level == 2 else None
            result.append(line)
            skipped_previous = False
            continue

        if (
            not seen_heading or current_h2 == "Summary"
        ) and _MODEL_DISPLAY_LINE_RE.match(line):
            skipped_previous = True
            continue

        if skipped_previous and not line and result and not result[-1]:
            skipped_previous = False
            continue

        skipped_previous = False
        result.append(line)

    return result


def _normalize_body(body: str, model: str, model_source: str) -> str:
    """Normalize body line endings, trailing spaces, and requested model display line."""
    raw_lines = [line.rstrip(" \t") for line in _normalize_newlines(body).split("\n")]
    raw_lines = _strip_model_display_lines(raw_lines)

    while raw_lines and not raw_lines[0]:
        raw_lines.pop(0)
    while raw_lines and not raw_lines[-1]:
        raw_lines.pop()

    if model_source == "requested":
        display_line = f"Model Display: {model} ({UNVERIFIED_MODEL_TAG})"
        headings, _ = _scan_body_structure(raw_lines)
        summary_indices = [
            idx for level, title, idx in headings if level == 2 and title == "Summary"
        ]
        if summary_indices:
            summary_idx = summary_indices[0]
            next_non_blank = summary_idx + 1
            while next_non_blank < len(raw_lines) and not raw_lines[next_non_blank]:
                next_non_blank += 1

            if (
                next_non_blank < len(raw_lines)
                and raw_lines[next_non_blank] == display_line
            ):
                pass
            elif next_non_blank < len(raw_lines) and not raw_lines[
                next_non_blank
            ].startswith("#"):
                raw_lines[summary_idx + 1 : next_non_blank] = [display_line]
            else:
                raw_lines.insert(summary_idx + 1, display_line)
        else:
            if not raw_lines:
                raw_lines = [display_line]
            else:
                raw_lines.insert(0, display_line)

    return "\n".join(raw_lines)


def _format_review_document(
    *,
    task_id: str,
    round_num: int,
    agent_id: str,
    model: str,
    model_source: str,
    provider: str,
    locality: str,
    commit_sha: str,
    tree_sha: str,
    duration_ms: int,
    exit_code: int,
    termination_reason: str,
    verdict: str,
    body: str,
) -> str:
    header_lines = [
        "---",
        f"task_id: {_single_line(task_id)}",
        f"round: {round_num}",
        f"agent: {_single_line(agent_id)}",
        f"model: {_single_line(model)}",
        f"model_source: {_single_line(model_source)}",
        f"provider: {_single_line(provider)}",
        f"locality: {_single_line(locality)}",
        f"commit: {_single_line(commit_sha)}",
        f"tree: {_single_line(tree_sha)}",
        f"duration_ms: {duration_ms}",
        f"exit_code: {exit_code}",
        f"termination_reason: {_single_line(termination_reason)}",
        f"verdict: {_single_line(verdict)}",
        "---",
    ]
    normalized_body = _normalize_body(body, model, model_source)
    if normalized_body:
        return "\n".join(header_lines) + "\n\n" + normalized_body + "\n"
    return "\n".join(header_lines) + "\n"


def validate_review_report(
    raw_markdown: str, expected: ExpectedReviewMeta
) -> ValidationResult:
    """Validate raw review report Markdown according to Contract S5.2 rows 6..16."""
    if not isinstance(raw_markdown, str):
        return _fail("MISSING_HEADER", "Report content must be a string.")

    text = _normalize_newlines(raw_markdown)

    # Row 6: Header block presence and key:value syntax
    header, body_or_error = _parse_frontmatter(text)
    if header is None:
        return _fail("MISSING_HEADER", body_or_error)

    # Row 7: task_id match
    task_id = header.get("task_id", "")
    if not expected.task_id or task_id != expected.task_id:
        return _fail(
            "WRONG_TASK",
            f"Expected task_id {expected.task_id!r}, got {task_id!r}.",
        )

    # Row 8: round integer & match (compare canonical strings to avoid int() digit-limit ValueError)
    raw_round = header.get("round", "")
    if (
        expected.round_num < 0
        or not _NON_NEG_INT_RE.fullmatch(raw_round)
        or raw_round != str(expected.round_num)
    ):
        return _fail(
            "WRONG_ROUND",
            f"Expected round {expected.round_num}, got {raw_round!r}.",
        )
    round_num = expected.round_num

    # Row 9: agent match
    agent_id = header.get("agent", "")
    if not expected.agent_id or agent_id != expected.agent_id:
        return _fail(
            "WRONG_AGENT",
            f"Expected agent {expected.agent_id!r}, got {agent_id!r}.",
        )

    # Row 10: commit 40-hex & match
    commit_sha = header.get("commit", "")
    if not _HEX40_RE.fullmatch(commit_sha) or commit_sha != expected.commit_sha:
        return _fail(
            "WRONG_COMMIT",
            f"Expected 40-hex commit {expected.commit_sha!r}, got {commit_sha!r}.",
        )

    # Row 11: tree 40-hex & match
    tree_sha = header.get("tree", "")
    if not _HEX40_RE.fullmatch(tree_sha) or tree_sha != expected.tree_sha:
        return _fail(
            "WRONG_TREE",
            f"Expected 40-hex tree {expected.tree_sha!r}, got {tree_sha!r}.",
        )

    # Row 12: model non-empty & model_source in ('reported', 'requested')
    model = header.get("model", "")
    model_source = header.get("model_source", "")
    if not model or model_source not in _VALID_MODEL_SOURCES:
        return _fail(
            "MISSING_MODEL",
            f"Invalid model ({model!r}) or model_source ({model_source!r}).",
        )

    # Row 13: provider & locality match
    provider = header.get("provider", "")
    locality = header.get("locality", "")
    if (
        not provider
        or provider != expected.expected_provider
        or locality not in _VALID_LOCALITIES
        or locality != expected.expected_locality
    ):
        return _fail(
            "INVALID_PROVIDER_OR_LOCALITY",
            f"Expected provider={expected.expected_provider!r}, "
            f"locality={expected.expected_locality!r}; "
            f"got provider={provider!r}, locality={locality!r}.",
        )

    # Row 14: duration_ms, exit_code, termination_reason match & validity
    raw_duration = header.get("duration_ms", "")
    raw_exit_code = header.get("exit_code", "")
    termination_reason = header.get("termination_reason", "")
    if (
        expected.expected_duration_ms < 0
        or not _NON_NEG_INT_RE.fullmatch(raw_duration)
        or raw_duration != str(expected.expected_duration_ms)
        or not _SIGNED_INT_RE.fullmatch(raw_exit_code)
        or expected.expected_exit_code != 0
        or raw_exit_code != "0"
        or termination_reason != "COMPLETED"
        or termination_reason != expected.expected_termination_reason
    ):
        return _fail(
            "INVALID_PROCESS_METRICS",
            f"Process metrics mismatch or invalid: duration_ms={raw_duration!r}, "
            f"exit_code={raw_exit_code!r}, termination_reason={termination_reason!r}.",
        )
    duration_ms = expected.expected_duration_ms
    exit_code = 0

    # Row 15: Required ## Summary / ## Findings headings & plan heading rejection (S5.3)
    body_lines = [line.rstrip(" \t") for line in body_or_error.split("\n")]
    headings, tagged_finding_count = _scan_body_structure(body_lines)

    summary_matches = [
        idx for level, title, idx in headings if level == 2 and title == "Summary"
    ]
    findings_matches = [
        idx for level, title, idx in headings if level == 2 and title == "Findings"
    ]
    if len(summary_matches) != 1 or len(findings_matches) != 1:
        return _fail(
            "PLAN_OUTPUT_REJECTED",
            "Body must contain exactly one '## Summary' and one '## Findings' heading.",
        )

    for _level, title, _idx in headings:
        if _PLAN_HEADING_RE.fullmatch(title):
            return _fail(
                "PLAN_OUTPUT_REJECTED",
                f"Body contains plan heading: {title!r}.",
            )

    # Row 16: verdict value & tagged finding count consistency (S5.3)
    verdict = header.get("verdict", "")
    if verdict not in _VALID_VERDICTS:
        return _fail(
            "INVALID_VERDICT",
            f"Expected verdict in ('FINDINGS', 'NO_FINDINGS'), got {verdict!r}.",
        )

    if verdict == "FINDINGS" and tagged_finding_count == 0:
        return _fail(
            "INVALID_VERDICT",
            "Verdict is FINDINGS but '## Findings' contains no tagged findings.",
        )
    if verdict == "NO_FINDINGS" and tagged_finding_count > 0:
        return _fail(
            "INVALID_VERDICT",
            "Verdict is NO_FINDINGS but '## Findings' contains tagged findings.",
        )

    normalized = _format_review_document(
        task_id=task_id,
        round_num=round_num,
        agent_id=agent_id,
        model=model,
        model_source=model_source,
        provider=provider,
        locality=locality,
        commit_sha=commit_sha,
        tree_sha=tree_sha,
        duration_ms=duration_ms,
        exit_code=exit_code,
        termination_reason=termination_reason,
        verdict=verdict,
        body=body_or_error,
    )
    return ValidationResult(
        is_valid=True,
        verdict=verdict,
        error_code=None,
        error_detail=None,
        normalized_markdown=normalized,
    )


def _is_visible_badge(badge: RoundReportBadge) -> bool:
    if badge.disposition == "ACCEPTED":
        return True
    if badge.disposition == "LATE_IGNORED":
        return badge.verdict in _VALID_VERDICTS
    return False


def _badge_sort_key(badge: RoundReportBadge) -> tuple[str, int, str, str, str]:
    return (
        badge.agent_id,
        0 if badge.disposition == "ACCEPTED" else 1,
        badge.real_model,
        badge.model_source,
        badge.verdict or "",
    )


def render_task_markdown(snapshot: TaskViewSnapshot) -> str:
    """Render deterministic read-only task Markdown view from SQLite snapshot."""
    mandatory_str = (
        ", ".join(sorted(snapshot.mandatory_reviewers))
        if snapshot.mandatory_reviewers
        else "-"
    )
    optional_str = (
        ", ".join(sorted(snapshot.optional_reviewers))
        if snapshot.optional_reviewers
        else "-"
    )

    lines = [
        f"# {_single_line(snapshot.task_id)} | {_single_line(snapshot.title)}",
        "",
        f"Status: {_single_line(snapshot.status)}",
        f"Spec: {_single_line(snapshot.spec_path)}",
        f"Current-Round: {snapshot.current_round}",
        f"Turn-Role: {_single_line(snapshot.turn_role)}",
        f"Turn-Owner: {_single_line(snapshot.turn_owner)}",
        f"Core: {'yes' if snapshot.is_core else 'no'}",
        f"Writer: {_single_line(snapshot.writer_id)}",
        f"Reviewers: {mandatory_str}",
        f"Optional-Reviewers: {optional_str}",
        "",
        "## Rounds",
    ]

    for round_item in sorted(snapshot.rounds, key=lambda item: item.round_num):
        lines.append(
            f"- Round {round_item.round_num}"
            f" | state={_single_line(round_item.state)}"
            f" | commit={_single_line(round_item.commit_sha)}"
            f" | mandatory={round_item.mandatory_accepted}/{round_item.mandatory_total}"
            f" | optional={round_item.optional_accepted}/{round_item.optional_total}"
            f" | late_optional={round_item.late_optional}"
            f" | summary={_single_line(round_item.writer_summary)}"
        )
        if round_item.state in _CLOSED_ROUND_STATES:
            visible_reports = sorted(
                (badge for badge in round_item.reports if _is_visible_badge(badge)),
                key=_badge_sort_key,
            )
            for badge in visible_reports:
                model_badge = (
                    UNVERIFIED_MODEL_TAG
                    if badge.model_source == "requested"
                    else "verified"
                )
                lines.append(
                    f"  - Review {_single_line(badge.agent_id)}"
                    f" | model={_single_line(badge.real_model)} ({model_badge})"
                    f" | model_source={_single_line(badge.model_source)}"
                    f" | disposition={_single_line(badge.disposition)}"
                    f" | verdict={_single_line(badge.verdict)}"
                )

    return "\n".join(lines) + "\n"


def render_review_markdown(snapshot: ReviewViewSnapshot) -> str:
    """Render deterministic read-only review report Markdown view from snapshot."""
    return _format_review_document(
        task_id=snapshot.task_id,
        round_num=snapshot.round_num,
        agent_id=snapshot.agent_id,
        model=snapshot.real_model,
        model_source=snapshot.model_source,
        provider=snapshot.provider,
        locality=snapshot.locality,
        commit_sha=snapshot.commit_sha,
        tree_sha=snapshot.tree_sha,
        duration_ms=snapshot.duration_ms,
        exit_code=snapshot.exit_code,
        termination_reason=snapshot.termination_reason,
        verdict=snapshot.verdict,
        body=snapshot.normalized_body,
    )

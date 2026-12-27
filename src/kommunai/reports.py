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
_VISIBLE_DISPOSITIONS = frozenset({"ACCEPTED", "LATE_IGNORED"})

_HEADER_KEY_RE = re.compile(r"^[a-z][a-z0-9_]*$")
_NON_NEG_INT_RE = re.compile(r"^(?:0|[1-9][0-9]*)$")
_SIGNED_INT_RE = re.compile(r"^(?:0|-?[1-9][0-9]*)$")
_HEX40_RE = re.compile(r"^[0-9a-f]{40}$")
_FENCE_OPEN_RE = re.compile(r"^[ ]{0,3}(`{3,}|~{3,})")
_HEADING_RE = re.compile(r"^[ ]{0,3}(#{1,6})[ \t]+(.+?)[ \t]*$")
_INLINE_CODE_RE = re.compile(r"(`+)(?!`).*?\1")

_PLAN_HEADING_RE = re.compile(
    r"^(?:"
    r"(?:(?:implementation|proposed|execution|action|review|step-by-step|detailed)\s+)?plan"
    r"(?:\s+(?:for\s+approval|overview))?"
    r"|approval\s+required"
    r"|pending\s+approval"
    r"|awaiting\s+approval"
    r"|(?:(?:uygulama|\u00f6nerilen|onerilen|eylem|onay\s+bekleyen)\s+)?plan[\u0131i]?"
    r")$",
    re.IGNORECASE,
)

_PLAN_LINE_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(
        r"^\s*[*_]{0,2}(?:implementation|proposed|execution|action|review)\s+plan[*_]{0,2}\s*:",
        re.IGNORECASE,
    ),
    re.compile(
        r"^\s*[*_]{0,2}(?:uygulama|\u00f6nerilen|onerilen|eylem)\s+plan[\u0131i][*_]{0,2}\s*:",
        re.IGNORECASE,
    ),
)

_PLAN_PROSE_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(
        r"\b(?:here\s+is|below\s+is)\s+(?:my|the|a)\s+"
        r"(?:(?:proposed|implementation|execution|action|step-by-step|review)\s+)?plan\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(?:i\s+am|i'm|currently|operating|running)\s+in\s+plan\s+mode\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\bplan\s+mode\b[^.\n]{0,80}\b(?:cannot|can't|unable|restricted|approval|not\s+allowed)\b",
        re.IGNORECASE,
    ),
    re.compile(r"\bexit(?:ing)?\s+plan\s+mode\b", re.IGNORECASE),
    re.compile(r"\b(?:please\s+)?approve\s+(?:this|the)\s+plan\b", re.IGNORECASE),
    re.compile(
        r"\bplease\s+(?:review\s+and\s+)?(?:approve|confirm)\s+"
        r"(?:before|if|to\s+proceed|this\s+plan|the\s+plan)\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(?:awaiting|waiting\s+for|pending)\s+(?:your\s+|user\s+)?(?:approval|confirmation)\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(?:shall|should)\s+i\s+(?:proceed|continue|execute|implement|apply|start|make\s+these\s+changes)\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(?:would\s+you\s+like|do\s+you\s+want)\s+me\s+to\s+"
        r"(?:proceed|continue|execute|implement|apply|start|make\s+these\s+changes)\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\blet\s+me\s+know\s+if\s+you(?:'d|\s+would)?\s+"
        r"(?:like\s+me\s+to\s+|want\s+me\s+to\s+)?(?:proceed|continue|approve|execute|implement)\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\bbefore\s+i\s+(?:proceed|execute|implement|apply|make\s+changes|start)\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(?:once\s+you\s+approve|once\s+approved,?\s+i\s+(?:will|can)|with\s+your\s+approval,?\s+i\s+(?:will|can))\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\bready\s+to\s+(?:proceed|execute|implement)\s+(?:once|after|upon)\s+approv(?:al|ed)\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\breply\s+(?:with\s+)?['\"]?(?:yes|proceed|approve|ok)['\"]?\s+to\s+(?:continue|proceed|execute)\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\bonay(?:[\u0131i]n[\u0131i]z)?(?:[\u0131i]|a)?\s*"
        r"(?:bekliyor|beklemektedir|bekleniyor|sunulmu\u015ftur|sunulmustur|verirseniz)\b",
        re.IGNORECASE,
    ),
    re.compile(r"\bonaylarsan[\u0131i]z\b", re.IGNORECASE),
    re.compile(
        r"\b(?:devam\s+edeyim\s+mi|devam\s+etmemi\s+ister\s+misiniz|"
        r"uygulamaya\s+ge\u00e7eyim\s+mi|uygulamaya\s+geceyim\s+mi)\b",
        re.IGNORECASE,
    ),
    re.compile(r"\bplan\s+modunda(?:y[\u0131i]m)?\b", re.IGNORECASE),
)

_NO_FINDINGS_PHRASE_RE = re.compile(
    r"^(?:"
    r"none|n/a|-|\*|yok"
    r"|no\s+(?:findings|issues|bugs|defects|problems|errors|vulnerabilities)"
    r"(?:\s+(?:found|identified|reported|detected|to\s+report))?"
    r"(?:\s+in\s+this\s+(?:round|commit|diff|change|review))?"
    r"|nothing(?:\s+(?:found|to\s+report))?"
    r"|(?:bulgu|sorun|hata)\s+(?:yok|bulunamad[\u0131i]|tespit\s+edilmedi)"
    r")\.?$",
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


def _scan_body_structure(
    body_lines: list[str],
) -> tuple[list[tuple[int, str, int]], list[str]]:
    """Return (headings, prose_lines) outside fenced code blocks."""
    headings: list[tuple[int, str, int]] = []
    prose_lines: list[str] = []

    fence_char: str | None = None
    fence_len = 0

    for idx, line in enumerate(body_lines):
        if fence_char is not None:
            stripped = line.lstrip(" ")
            leading_spaces = len(line) - len(stripped)
            if (
                leading_spaces <= 3
                and stripped.startswith(fence_char * fence_len)
                and stripped.rstrip(" \t").strip(fence_char) == ""
            ):
                fence_char = None
                fence_len = 0
            continue

        fence_match = _FENCE_OPEN_RE.match(line)
        if fence_match is not None:
            marker = fence_match.group(1)
            if marker[0] != "`" or "`" not in line[fence_match.end() :]:
                fence_char = marker[0]
                fence_len = len(marker)
                continue

        heading_match = _HEADING_RE.match(line)
        if heading_match is not None:
            level = len(heading_match.group(1))
            title = heading_match.group(2).strip()
            headings.append((level, title, idx))
            continue

        prose_lines.append(line)

    return headings, prose_lines


def _detect_plan_output(
    headings: list[tuple[int, str, int]], prose_lines: list[str]
) -> str | None:
    """Return an explanation if the body looks like approval-seeking plan output."""
    for _level, title, _idx in headings:
        if _PLAN_HEADING_RE.fullmatch(title):
            return f"Body contains plan/approval heading: {title!r}."

    sanitized_lines = [_INLINE_CODE_RE.sub("", line) for line in prose_lines]
    for line in sanitized_lines:
        for pattern in _PLAN_LINE_PATTERNS:
            if pattern.search(line):
                return "Body contains plan section announcement instead of review output."

    paragraphs: list[str] = []
    current: list[str] = []
    for line in sanitized_lines:
        stripped = line.strip()
        if not stripped:
            if current:
                paragraphs.append(" ".join(current))
                current = []
        else:
            current.append(stripped)
    if current:
        paragraphs.append(" ".join(current))

    for paragraph in paragraphs:
        for pattern in _PLAN_PROSE_PATTERNS:
            if pattern.search(paragraph):
                return "Body contains approval-seeking or plan-mode text."

    return None


def _extract_h2_section(
    body_lines: list[str],
    headings: list[tuple[int, str, int]],
    section_name: str,
) -> str | None:
    """Extract lines of an exact level-2 heading up to the next H1/H2 heading."""
    matches = [idx for level, title, idx in headings if level == 2 and title == section_name]
    if len(matches) != 1:
        return None

    start_idx = matches[0] + 1
    end_idx = len(body_lines)
    for level, _title, idx in headings:
        if idx > matches[0] and level <= 2:
            end_idx = idx
            break

    return "\n".join(body_lines[start_idx:end_idx]).strip()


def _is_no_findings_body(findings_text: str) -> bool:
    stripped = findings_text.strip()
    if not stripped:
        return True

    non_empty_lines = [line.strip() for line in stripped.split("\n") if line.strip()]
    if len(non_empty_lines) != 1:
        return False

    candidate = non_empty_lines[0]
    if candidate.startswith(("- ", "* ", "+ ")):
        candidate = candidate[2:].strip()

    return _NO_FINDINGS_PHRASE_RE.fullmatch(candidate) is not None


def _normalize_body(body: str, model: str, model_source: str) -> str:
    """Normalize body line endings, trailing spaces, and requested model display line."""
    raw_lines = [line.rstrip(" \t") for line in _normalize_newlines(body).split("\n")]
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

            if next_non_blank < len(raw_lines) and raw_lines[next_non_blank].startswith(
                "Model Display:"
            ):
                raw_lines[summary_idx + 1 : next_non_blank + 1] = [display_line]
            elif next_non_blank < len(raw_lines) and not raw_lines[
                next_non_blank
            ].startswith("#"):
                raw_lines[summary_idx + 1 : next_non_blank] = [display_line]
            else:
                raw_lines.insert(summary_idx + 1, display_line)
        else:
            if not raw_lines:
                raw_lines = [display_line]
            elif raw_lines[0].startswith("Model Display:"):
                raw_lines[0] = display_line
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

    # Row 8: round integer & match
    raw_round = header.get("round", "")
    if not _NON_NEG_INT_RE.fullmatch(raw_round) or int(raw_round) != expected.round_num:
        return _fail(
            "WRONG_ROUND",
            f"Expected round {expected.round_num}, got {raw_round!r}.",
        )
    round_num = int(raw_round)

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
        not _NON_NEG_INT_RE.fullmatch(raw_duration)
        or int(raw_duration) != expected.expected_duration_ms
        or not _SIGNED_INT_RE.fullmatch(raw_exit_code)
        or int(raw_exit_code) != 0
        or int(raw_exit_code) != expected.expected_exit_code
        or termination_reason != "COMPLETED"
        or termination_reason != expected.expected_termination_reason
    ):
        return _fail(
            "INVALID_PROCESS_METRICS",
            f"Process metrics mismatch or invalid: duration_ms={raw_duration!r}, "
            f"exit_code={raw_exit_code!r}, termination_reason={termination_reason!r}.",
        )
    duration_ms = int(raw_duration)
    exit_code = int(raw_exit_code)

    # Row 15: Plan output rejection & required ## Summary / ## Findings headings
    body_lines = [line.rstrip(" \t") for line in body_or_error.split("\n")]
    headings, prose_lines = _scan_body_structure(body_lines)

    plan_reason = _detect_plan_output(headings, prose_lines)
    if plan_reason is not None:
        return _fail("PLAN_OUTPUT_REJECTED", plan_reason)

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

    # Row 16: verdict value & consistency with ## Findings section
    verdict = header.get("verdict", "")
    if verdict not in _VALID_VERDICTS:
        return _fail(
            "INVALID_VERDICT",
            f"Expected verdict in ('FINDINGS', 'NO_FINDINGS'), got {verdict!r}.",
        )

    findings_text = _extract_h2_section(body_lines, headings, "Findings")
    if findings_text is None:
        return _fail("PLAN_OUTPUT_REJECTED", "Missing '## Findings' section.")

    no_findings_body = _is_no_findings_body(findings_text)
    if verdict == "FINDINGS" and no_findings_body:
        return _fail(
            "INVALID_VERDICT",
            "Verdict is FINDINGS but '## Findings' contains no actual findings.",
        )
    if verdict == "NO_FINDINGS" and not no_findings_body:
        return _fail(
            "INVALID_VERDICT",
            "Verdict is NO_FINDINGS but '## Findings' lists findings.",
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
                (
                    badge
                    for badge in round_item.reports
                    if badge.disposition in _VISIBLE_DISPOSITIONS
                ),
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

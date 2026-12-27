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
_INLINE_CODE_RE = re.compile(r"(`+)(?!`).*?\1")
_DOUBLE_QUOTED_PHRASE_RE = re.compile(r'"[^"\n]*\s[^"\n]*"')
_SINGLE_QUOTED_PHRASE_RE = re.compile(r"(?<!\w)'[^'\n]*\s[^'\n]*'(?!\w)")
_MODEL_DISPLAY_LINE_RE = re.compile(r"^[ \t]*Model Display[ \t]*:", re.IGNORECASE)

_FOLD_TABLE = str.maketrans(
    {
        "\u2018": "'",
        "\u2019": "'",
        "\u201c": '"',
        "\u201d": '"',
        "\u0130": "i",
        "\u0131": "i",
        "\u015e": "s",
        "\u015f": "s",
        "\u011e": "g",
        "\u011f": "g",
        "\u00dc": "u",
        "\u00fc": "u",
        "\u00d6": "o",
        "\u00f6": "o",
        "\u00c7": "c",
        "\u00e7": "c",
    }
)

_EMPHASIS_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"(\*\*|__|~~)(?=\S)(.+?)(?<=\S)\1"), r"\2"),
    (re.compile(r"(\*)(?=\S)(.+?)(?<=\S)\1"), r"\2"),
    (re.compile(r"(?<!\w)(_)(?=\S)(.+?)(?<=\S)\1(?!\w)"), r"\2"),
    (re.compile(r"`([^`\n]+)`"), r"\1"),
)

_LIST_PREFIX_RE = re.compile(
    r"^(?:>\s*)*(?:(?:[-*+]|\d+[.)])\s+)*(?:\[\s*[xX ]?\s*\]\s*)?"
)
_LIST_ITEM_RE = re.compile(r"^(?:>\s*)*(?:[-*+]|\d+[.)])\s+")
_FINDING_MARKER_RE = re.compile(
    r"^(?:>\s*)*(?:(?:[-*+]|\d+[.)])\s+)?"
    r"(?:\[\s*(?:critical|high|medium|low|info|warn|warning|bug)\s*\]"
    r"|r\d+-\d+[.:]?\s+"
    r"|[\w./-]+\.(?:py|js|ts|tsx|jsx|go|rs|java|c|cpp|h|sh|ps1|md|yml|yaml|json|sql|toml):\d+\b)",
    re.IGNORECASE,
)

# Plan / approval heading titles (after folding, emphasis stripping, and trailing punctuation removal)
_PLAN_HEADING_RE = re.compile(
    r"^(?:"
    r"(?:(?:implementation|proposed|execution|action|review|step-by-step|detailed)\s+)?plan"
    r"(?:\s+(?:for\s+approval|overview|summary))?"
    r"|approval\s+required"
    r"|pending\s+approval"
    r"|awaiting\s+(?:user\s+|your\s+)?approval"
    r"|(?:(?:uygulama|onerilen|eylem|onay\s+bekleyen)\s+)?plani?"
    r"|onay\s+(?:gerekli|bekleniyor|talebi)"
    r")"
    r"(?:\s*(?:\([^)]*\)|[-\u2013\u2014]\s*(?:for\s+approval|awaiting\s+approval|pending\s+approval|draft|onay\s+bekliyor)))?$"
)

# Line-leading plan label (checked after stripping list marker and emphasis, excluding finding items)
_PLAN_LINE_RE = re.compile(
    r"^(?:"
    r"(?:(?:implementation|proposed|execution|action|review|step-by-step|detailed)\s+)?plan"
    r"|(?:(?:uygulama|onerilen|eylem)\s+)?plani?"
    r")\s*:"
)

# Author's own plan announcements and direct 1st->2nd person user approval requests.
# Checked on folded text with inline code and quoted phrases masked so third-person bug
# descriptions and quoted driver outputs do not trigger false positives.
_DIRECT_PLAN_OR_APPROVAL_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(
        r"\b(?:here(?:\s+is|'s)|below\s+is|the\s+following\s+is)\s+(?:my|the|a|our)\s+"
        r"(?:(?:proposed|implementation|execution|action|step-by-step|detailed|review)\s+)?plan\b"
    ),
    re.compile(
        r"\b(?:i\s+have|i've|we\s+have|we've)\s+(?:prepared|created|drafted|outlined)\s+"
        r"(?:the\s+following|this|a|my|our)\s+"
        r"(?:(?:proposed|implementation|execution|action|step-by-step|detailed|review)\s+)?plan\b"
    ),
    re.compile(
        r"\b(?:i\s+am|i'm|we\s+are|we're)\s+(?:currently\s+|operating\s+|running\s+)?in\s+plan\s+mode\b"
    ),
    re.compile(
        r"\b(?:i\s+(?:am|'m|need\s+to|must|cannot|can't)\s+exit(?:ing)?\s+plan\s+mode"
        r"|approve\s+to\s+exit\s+plan\s+mode)\b"
    ),
    re.compile(r"\bplan\s+modundayim\b"),
    re.compile(r"\b(?:please\s+)?approve\s+(?:this|the|my|our)\s+plan\b"),
    re.compile(
        r"\bplease\s+(?:review\s+and\s+)?(?:approve|confirm)\s+"
        r"(?:this\s+plan|the\s+plan|my\s+plan|to\s+proceed|if\s+(?:i|we)\s+should"
        r"|before\s+(?:(?:i|we)\s+(?:proceed|continue|execute|implement|apply|start|go\s+ahead|review)"
        r"|proceeding|continuing|executing|implementing))\b"
    ),
    re.compile(
        r"\b(?:i|we)\s+(?:will|can|'ll)\s+[^.\n]{0,80}\b(?:after|once|upon)\s+"
        r"(?:you\s+approve|your\s+approval|approval)\b"
    ),
    re.compile(
        r"\b(?:once\s+you\s+approve"
        r"|(?:once|after)\s+approved,?\s+(?:i|we)\s+(?:will|can)"
        r"|with\s+your\s+approval,?\s+(?:i|we)\s+(?:will|can))\b"
    ),
    re.compile(
        r"\bready\s+to\s+(?:proceed|execute|implement|go\s+ahead|start)\s+"
        r"(?:once|after|upon)\s+(?:you\s+)?approv(?:al|ed|e)\b"
    ),
    re.compile(
        r"\b(?:i|we)\s+(?:need|require)\s+(?:your\s+|user\s+)?(?:approval|confirmation)\s+"
        r"(?:before|to\s+(?:proceed|continue|implement|execute|apply))\b"
    ),
    re.compile(
        r"\b(?:shall|should|can|may)\s+(?:i|we)\s+"
        r"(?:proceed|continue|go\s+ahead|execute|implement|apply|make\s+these\s+changes)\b"
    ),
    re.compile(r"\b(?:shall|should)\s+(?:i|we)\s+start\b"),
    re.compile(
        r"\b(?:would\s+you\s+like|do\s+you\s+want)\s+(?:me|us)\s+to\s+"
        r"(?:proceed|continue|go\s+ahead|execute|implement|apply|start|make\s+these\s+changes)\b"
    ),
    re.compile(
        r"\blet\s+(?:me|us)\s+know\s+if\s+"
        r"(?:you(?:'d|\s+would)?\s+(?:like\s+(?:me|us)\s+to\s+|want\s+(?:me|us)\s+to\s+)?|(?:i|we)\s+should\s+)"
        r"(?:proceed|continue|go\s+ahead|approve|execute|implement)\b"
    ),
    re.compile(
        r"\b(?:i\s+am|i'm|we\s+are|we're)\s+(?:awaiting|waiting\s+for)\s+"
        r"(?:your\s+|user\s+)?(?:approval|confirmation)\b"
    ),
    re.compile(
        r"\breply\s+(?:with\s+)?['\"]?(?:yes|proceed|approve|ok)['\"]?\s+"
        r"to\s+(?:continue|proceed|execute)\b"
    ),
    re.compile(
        r"\bonay(?:iniz)?i?\s*"
        r"(?:bekliyorum|bekliyoruz|rica\s+ediyorum|rica\s+ederim|istiyorum|verirseniz)\b"
    ),
    re.compile(r"\blutfen\s+(?:(?:bu\s+)?plani?\s+)?onaylayin(?:iz)?\b"),
    re.compile(r"\bonayiniza\s+sun(?:uyorum|uyoruz|ulmustur)\b"),
    re.compile(r"\bonaylarsaniz\b"),
    re.compile(r"\bonayliyor\s+musunuz\b"),
    re.compile(
        r"\b(?:devam\s+edeyim\s+mi|devam\s+etmemi\s+ister\s+misiniz"
        r"|uygulamaya\s+geceyim\s+mi|plani\s+uygulayayim\s+mi)\b"
    ),
)

# Subjectless / standalone approval-waiting sentences (only matched as full sentences
# outside finding items, so bug descriptions like "Orders stay pending approval..." pass).
_STANDALONE_APPROVAL_SENTENCE_RE = re.compile(
    r"^(?:"
    r"(?:awaiting|waiting\s+for|pending)\s+(?:your\s+|user\s+)?(?:approval|confirmation)"
    r"(?:\s+(?:before\s+(?:(?:i|we)\s+)?(?:proceed(?:ing)?|continu(?:e|ing)|implement(?:ing)?|execut(?:e|ing))"
    r"|to\s+(?:proceed|continue|implement|execute)))?"
    r"|(?:kullanicidan\s+)?onay(?:iniz)?\s+(?:bekleniyor|bekliyor|beklemektedir)"
    r"|please\s+(?:approve|confirm)(?:\s+to\s+(?:proceed|continue))?"
    r")$"
)

# Normalized "no findings" clause patterns (folded, emphasis/list/edge punctuation removed)
_NO_FINDINGS_CLAUSE_RE = re.compile(
    r"^(?:"
    r"none(?:\s+(?:found|identified|observed|detected|reported|to\s+report))?"
    r"|n/a|nil|empty|yok"
    r"|(?:there\s+(?:are|were)\s+)?no\s+"
    r"(?:(?:blocking|critical|high|medium|low|major|minor|new|open|remaining|notable|actionable|significant)\s+)?"
    r"(?:findings|issues|bugs|defects|problems|errors|vulnerabilities|concerns|regressions)"
    r"(?:\s+(?:were\s+|have\s+been\s+|are\s+)?(?:found|identified|observed|detected|reported|noted|discovered|to\s+report))?"
    r"(?:\s+(?:in\s+this\s+(?:round|commit|diff|change|review|pass|pr)|for\s+this\s+(?:round|commit|diff|change|review)))?"
    r"|nothing(?:\s+(?:was\s+|were\s+)?(?:found|identified|observed|detected|reported|to\s+report))?"
    r"|(?:(?:herhangi\s+bir|hic(?:bir)?)\s+)?(?:(?:engelleyici|kritik|yuksek|orta|dusuk|yeni|acik)\s+)?"
    r"(?:bulgu|sorun|hata|problem|acik)\s+"
    r"(?:yok(?:tur)?|bulunamadi|bulunmadi|tespit\s+edilmedi|gorulmedi|raporlanmadi)"
    r")$"
)

_FINDING_DETAIL_IN_REST_RE = re.compile(
    r"\b(?:but|however|except|although|though|yet|nonetheless|nevertheless|instead"
    r"|ama|ancak|fakat|yalniz|lakin|haric|disinda)\b"
    r"|\[(?:critical|high|medium|low|info|warn|warning|bug)\]"
    r"|\br\d+-\d+\b"
    r"|\b[\w./-]+\.(?:py|js|ts|tsx|jsx|go|rs|java|c|cpp|h|sh|ps1|md|yml|yaml|json|sql|toml):\d+\b"
    r"|\b(?:found\s+\d+|(?:one|1|\d+)\s+(?:minor|small|low|medium|high|critical)?\s*(?:issue|bug|finding|defect|error|problem|nit|warning|concern))\b"
    r"|\b(?:bug|defect|crash(?:es|ed)?|broken|miss(?:es|ed|ing)|fails?|failing|failure"
    r"|race\s+condition|vulnerability|leak|regression|violation|mismatch|incorrect|invalid|wrong"
    r"|nit|warning|concern|hata|bozuk|eksik|yanlis|ihlal|sorun)\b"
)

_BENIGN_NEGATED_ERROR_RE = re.compile(
    r"\b(?:no|zero|without|0)\s+(?:errors?|issues?|bugs?|defects?|problems?|failures?|warnings?|violations?)\b"
)


def _normalize_newlines(text: str) -> str:
    return text.replace("\r\n", "\n").replace("\r", "\n")


def _single_line(value: str | None) -> str:
    if value is None:
        return "-"
    cleaned = " ".join(_normalize_newlines(value).splitlines()).strip()
    return cleaned if cleaned else "-"


def _fold_for_match(text: str) -> str:
    return text.translate(_FOLD_TABLE).lower().replace("\u0307", "")


def _strip_markdown_emphasis(text: str) -> str:
    result = text
    for _ in range(5):
        updated = result
        for pattern, repl in _EMPHASIS_PATTERNS:
            updated = pattern.sub(repl, updated)
        if updated == result:
            break
        result = updated
    return result


def _strip_edge_punctuation(text: str) -> str:
    cleaned = re.sub(r"^[\s.!?:;,\-\u2013\u2014*]+|[\s.!?:;,\-\u2013\u2014*]+$", "", text)
    return re.sub(r"\s+", " ", cleaned)


def _mask_code_and_quotes(text: str) -> str:
    cleaned = _INLINE_CODE_RE.sub("", text)
    masked = _DOUBLE_QUOTED_PHRASE_RE.sub('""', cleaned)
    masked = _SINGLE_QUOTED_PHRASE_RE.sub("''", masked)
    # Only mask quoted phrases when surrounding non-quoted prose exists (quoted evidence).
    if re.search(r"[A-Za-z0-9\u00c0-\u024f]", masked):
        return masked
    return cleaned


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
) -> tuple[list[tuple[int, str, int]], list[tuple[int, str, str | None]]]:
    """Return (headings, prose_entries) outside fenced code blocks.

    Each prose entry is (line_index, line_text, current_h2_section_name).
    """
    headings: list[tuple[int, str, int]] = []
    prose_entries: list[tuple[int, str, str | None]] = []

    fence_char: str | None = None
    fence_len = 0
    current_h2: str | None = None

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
            if level <= 2:
                current_h2 = title if level == 2 else None
            continue

        prose_entries.append((idx, line, current_h2))

    return headings, prose_entries


def _has_direct_plan_or_approval(folded_masked_text: str) -> bool:
    for pattern in _DIRECT_PLAN_OR_APPROVAL_PATTERNS:
        if pattern.search(folded_masked_text):
            return True
    return False


def _is_finding_item_line(line: str, section: str | None) -> bool:
    """Return True if a line looks like a finding item rather than a plan announcement."""
    if section != "Findings":
        return False
    stripped = line.strip()
    if not stripped:
        return False
    folded_no_emph = _fold_for_match(_strip_markdown_emphasis(stripped))
    if _FINDING_MARKER_RE.match(folded_no_emph):
        return True
    return _LIST_ITEM_RE.match(stripped) is not None


def _detect_plan_output(
    headings: list[tuple[int, str, int]],
    prose_entries: list[tuple[int, str, str | None]],
) -> str | None:
    """Return an explanation if the body looks like approval-seeking plan output."""
    for _level, title, _idx in headings:
        folded_title = _fold_for_match(_strip_markdown_emphasis(title))
        cleaned_title = re.sub(r"[:.!?]+$", "", folded_title).strip()
        cleaned_title = re.sub(r"\s+", " ", cleaned_title)
        if _PLAN_HEADING_RE.fullmatch(cleaned_title):
            return f"Body contains plan/approval heading: {title!r}."
        masked_title = _fold_for_match(_mask_code_and_quotes(title))
        if _has_direct_plan_or_approval(masked_title):
            return f"Body contains approval-seeking heading: {title!r}."
        if _STANDALONE_APPROVAL_SENTENCE_RE.fullmatch(
            _strip_edge_punctuation(masked_title)
        ):
            return f"Body contains approval-waiting heading: {title!r}."

    # Check line-leading plan labels and group contiguous prose into paragraphs by section.
    paragraphs: list[tuple[str, str | None, bool]] = []
    current_lines: list[str] = []
    current_section: str | None = None
    current_is_finding = False

    def _flush_paragraph() -> None:
        nonlocal current_lines, current_section, current_is_finding
        if current_lines:
            paragraphs.append(
                (" ".join(current_lines), current_section, current_is_finding)
            )
            current_lines = []
            current_is_finding = False

    for _idx, raw_line, section in prose_entries:
        stripped = raw_line.strip()
        if not stripped:
            _flush_paragraph()
            current_section = section
            continue

        if section != current_section:
            _flush_paragraph()
            current_section = section

        masked_line = _mask_code_and_quotes(stripped)
        folded_line = _fold_for_match(masked_line)

        # Strip optional list marker and emphasis to detect "- Plan:", "- Implementation plan:", etc.
        without_list = _LIST_PREFIX_RE.sub("", folded_line).strip()
        without_emph = _strip_markdown_emphasis(without_list).strip()
        if _PLAN_LINE_RE.match(without_emph):
            return "Body contains plan section announcement instead of review output."

        if _LIST_ITEM_RE.match(stripped):
            _flush_paragraph()
            current_is_finding = _is_finding_item_line(stripped, section)
            current_lines.append(folded_line)
        else:
            if not current_lines:
                current_is_finding = _is_finding_item_line(stripped, section)
            current_lines.append(folded_line)

    _flush_paragraph()

    for paragraph, _section, is_finding in paragraphs:
        if _has_direct_plan_or_approval(paragraph):
            return "Body contains approval-seeking or plan-mode text."

        if not is_finding:
            for sentence in re.split(r"[.!?\n]+", paragraph):
                cleaned_sentence = _strip_edge_punctuation(
                    _strip_markdown_emphasis(_LIST_PREFIX_RE.sub("", sentence.strip()))
                )
                if cleaned_sentence and _STANDALONE_APPROVAL_SENTENCE_RE.fullmatch(
                    cleaned_sentence
                ):
                    return "Body contains approval-waiting text instead of review output."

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


def _clean_no_findings_clause(text: str) -> str:
    stripped = _LIST_PREFIX_RE.sub("", text.strip())
    stripped = _strip_markdown_emphasis(stripped)
    folded = _fold_for_match(stripped)
    return _strip_edge_punctuation(folded)


def _is_placeholder_only(line: str) -> bool:
    stripped = _LIST_PREFIX_RE.sub("", line.strip())
    stripped = _strip_markdown_emphasis(stripped)
    return _strip_edge_punctuation(stripped) == ""


def _is_no_findings_line(line: str) -> bool:
    if _is_placeholder_only(line):
        return True
    clause = _clean_no_findings_clause(line)
    return _NO_FINDINGS_CLAUSE_RE.fullmatch(clause) is not None


def _rest_describes_finding(rest_text: str) -> bool:
    folded = _fold_for_match(_strip_markdown_emphasis(rest_text))
    sanitized = _BENIGN_NEGATED_ERROR_RE.sub("", folded)
    return _FINDING_DETAIL_IN_REST_RE.search(sanitized) is not None


def _is_no_findings_body(findings_text: str) -> bool:
    stripped = findings_text.strip()
    if not stripped:
        return True

    raw_lines = [line.strip() for line in stripped.split("\n") if line.strip()]
    if not raw_lines:
        return True

    # Any code fence or subheading inside ## Findings indicates structured findings/evidence.
    for line in raw_lines:
        if _FENCE_OPEN_RE.match(line) or _HEADING_RE.match(line):
            return False

    # All lines individually state "no findings" / "none" / placeholder.
    if all(_is_no_findings_line(line) for line in raw_lines):
        return True

    # Multiple list items where at least one is not a "no findings" line => real findings exist.
    if len(raw_lines) > 1 and any(_LIST_ITEM_RE.match(line) for line in raw_lines):
        return False

    # Single prose block (or single list item) starting with an explicit "no findings" sentence
    # followed by a brief benign verification note (e.g. "No findings. All rows were checked.").
    if len(raw_lines) == 1:
        combined = _LIST_PREFIX_RE.sub("", raw_lines[0]).strip()
    else:
        combined = " ".join(raw_lines)

    combined = _strip_markdown_emphasis(combined).strip()
    match = re.match(
        r"^(?P<first>[^.!?;:\n]+?)(?:(?:[.!?;:]+|\s+[-\u2013\u2014]\s+)(?P<rest>.*))?$",
        combined,
    )
    if match is None:
        return False

    first_clause = _strip_edge_punctuation(_fold_for_match(match.group("first")))
    if _NO_FINDINGS_CLAUSE_RE.fullmatch(first_clause) is None:
        return False

    rest = (match.group("rest") or "").strip()
    if not rest:
        return True

    return not _rest_describes_finding(rest)


def _strip_model_display_lines(raw_lines: list[str]) -> list[str]:
    """Remove all non-fenced Model Display lines without leaving extra blank lines."""
    result: list[str] = []
    fence_char: str | None = None
    fence_len = 0
    skipped_previous = False

    for line in raw_lines:
        if fence_char is not None:
            result.append(line)
            skipped_previous = False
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
                result.append(line)
                skipped_previous = False
                continue

        if _MODEL_DISPLAY_LINE_RE.match(line):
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

            if next_non_blank < len(raw_lines) and not raw_lines[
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

    # Row 15: Plan output rejection & required ## Summary / ## Findings headings
    body_lines = [line.rstrip(" \t") for line in body_or_error.split("\n")]
    headings, prose_entries = _scan_body_structure(body_lines)

    plan_reason = _detect_plan_output(headings, prose_entries)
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

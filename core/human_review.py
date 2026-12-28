"""Works out what the human reviewer really changed, by comparing texts in code.

The AI is never asked to report this, because it could credit its own decisions
to the human. The report header and list of changes below come from the comparison.
"""
import difflib
import re

HEADER_APPROVED = "✅ Reviewed and approved by the Human Consultant. No changes were made to the AI plan."
HEADER_MODIFIED = "✏️ Reviewed and modified by the Human Consultant."


def _lines(text):
    """Plan lines without blank lines or spacing differences, which are not edits."""
    lines = (" ".join(line.split()) for line in (text or "").splitlines())
    return [line for line in lines if line]


def find_changes(ai_plan, reviewed_plan):
    """Returns a list of {'before', 'after'} edits. Empty means approved as-is.
    'before' is empty for added text and 'after' is empty for removed text."""
    before, after = _lines(ai_plan), _lines(reviewed_plan)
    changes = []
    matcher = difflib.SequenceMatcher(None, before, after, autojunk=False)
    for op, b1, b2, a1, a2 in matcher.get_opcodes():
        if op == "equal":
            continue
        old, new = before[b1:b2], after[a1:a2]
        if len(old) == len(new):
            changes += [{"before": o, "after": n} for o, n in zip(old, new)]
        else:
            changes.append({"before": "\n".join(old), "after": "\n".join(new)})
    return changes


def review_header(changes):
    return HEADER_MODIFIED if changes else HEADER_APPROVED


def format_changes(changes):
    """Plain-text list of the human's edits, for the prompt and the report."""
    if not changes:
        return "None."
    blocks = []
    for i, change in enumerate(changes, 1):
        if not change["before"]:
            blocks.append(f"{i}. Added:\n{change['after']}")
        elif not change["after"]:
            blocks.append(f"{i}. Removed:\n{change['before']}")
        else:
            blocks.append(f"{i}. Before:\n{change['before']}\n   After:\n{change['after']}")
    return "\n\n".join(blocks)


def remove_ai_override_claims(text):
    """Removes override claims written by the AI, in case it ignores its instructions.
    Only the claim goes: a line such as '- Heparin 5000 U (per human override)'
    keeps its clinical content."""
    kept = []
    for line in text.splitlines():
        cleaned = re.sub(
            r"(?:✅\s*)?\**This report has been reviewed and (?:modified|approved) by the Human Consultant\.?\**",
            "", line, flags=re.IGNORECASE)
        cleaned = re.sub(
            r"\**(?:As )?per (?:the )?human override\**,?\s*the .*? (?:was|were|has been|have been) "
            r"(?:updated|changed|set|modified) to .*?(?:\.(?=\s|\**$)\**|$)",
            "", cleaned, flags=re.IGNORECASE)
        cleaned = re.sub(r"\s*\((?:as )?per (?:the )?human override\)", "", cleaned, flags=re.IGNORECASE)
        if cleaned != line and not re.search(r"\w", cleaned):
            continue
        kept.append(cleaned)
    result = "\n".join(kept)
    # A 'Note' heading that held only the claim is now empty, so drop it too.
    result = re.sub(r"^#+[ \t]*Notes?:?[ \t]*\n\s*(?=#|\Z)", "", result, flags=re.IGNORECASE | re.MULTILINE)
    return result.strip()


def build_report(changes, coordinator_output):
    """The full final report: who reviewed it, what they changed, then the AI's orders."""
    parts = [review_header(changes)]
    if changes:
        parts.append(f"### Changes made by the Human Consultant\n\n{format_changes(changes)}")
    parts.append(coordinator_output)
    return "\n\n".join(parts)

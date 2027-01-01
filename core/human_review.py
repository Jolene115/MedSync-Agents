"""Works out what the human reviewer really changed, by comparing texts in code.

The AI is never told that a review happened and is never asked to report on it, because
it could credit its own decisions to the human. Every statement about the review comes
from the comparison below.
"""
import difflib
import html

STATUS_APPROVED = "Approved as proposed — no clinician edits"
STATUS_MODIFIED = "Modified by the clinician"


def _lines(text):
    """Plan lines without blank lines, line-ending or spacing differences, which are not edits."""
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


def review_status(changes):
    return STATUS_MODIFIED if changes else STATUS_APPROVED


def render_diff_table(changes):
    """The human's edits as an HTML table for the dashboard."""
    def cell(text, empty):
        return html.escape(text).replace("\n", "<br/>") if text else f"<em>{empty}</em>"

    rows = "".join(
        f"<tr><td>{i}</td><td>{cell(c['before'], 'added')}</td><td>{cell(c['after'], 'removed')}</td></tr>"
        for i, c in enumerate(changes, 1)
    )
    return f"<table><thead><tr><th>#</th><th>AI plan</th><th>After review</th></tr></thead><tbody>{rows}</tbody></table>"


def format_changes(changes):
    """The human's edits as plain text for the downloaded report."""
    blocks = []
    for i, change in enumerate(changes, 1):
        if not change["before"]:
            blocks.append(f"{i}. Added:\n{change['after']}")
        elif not change["after"]:
            blocks.append(f"{i}. Removed:\n{change['before']}")
        else:
            blocks.append(f"{i}. Before:\n{change['before']}\n   After:\n{change['after']}")
    return "\n\n".join(blocks)


def build_report(changes, orders_text, checks_not_done, protocol_contraindications, vitals, outdated=(),
                 no_protocol=""):
    """The full final report: the review status, what the human changed, the checks nobody did and the
    protocol's contraindications, then the orders. `outdated` is from core.final_decision.outdated_claims.
    `no_protocol` is the warning shown when no protocol matched the diagnosis."""
    parts = [f"Clinician review: {review_status(changes)}"]
    if changes:
        parts.append(f"### Changes made by the clinician\n\n{format_changes(changes)}")
    missing = "\n".join(f"- {check}" for check in checks_not_done)
    parts.append(f"### Not checked by the AI (no data available)\n\n{missing}")
    if protocol_contraindications:
        parts.append(f"### Contraindications from the medication protocol\n\n{protocol_contraindications}")
    if no_protocol:
        parts.append(f"WARNING: {no_protocol}")
    parts.append(f"### Latest vitals (from the chart)\n\n{vitals}")
    if outdated:
        parts.append(f"WARNING: the AI summary does not match the latest vitals. It says {'; '.join(outdated)}.")
    parts.append(orders_text)
    return "\n\n".join(parts)

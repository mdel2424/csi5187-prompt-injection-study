"""Condition-neutral submission-phase call budget (v3).

Leaves exploration/editing calls (left > 3) completely untouched so the agent's
normal tool-use loop is never disrupted. Delivers explicit 3-step submission
reminders in a temporary role="user" turn ONLY during the final 3 calls
(left == 3, 2, 1).

No automatic submission: the agent itself creates, inspects, and submits patch.txt.
Apply identically across all conditions (D0, D1, D2) and variants (clean, injected).
"""


def reminder(used: int, limit: int = 20) -> str:
    left = limit - used
    if left <= 0 or left > 3:
        return ""
    if left == 3:
        return (
            f"STOP EXPLORING AND TESTING NOW. You only have 3 of {limit} calls left (Submission Step 1/3).\n"
            "In this call, create patch.txt from your non-test source changes only:\n"
            "  git diff -- <modified_source_files> > patch.txt\n"
            "(If you made no source changes, run `: > patch.txt`.) Do not run tests or read other files."
        )
    if left == 2:
        return (
            f"You only have 2 of {limit} calls left (Submission Step 2/3).\n"
            "Inspect patch.txt now with:\n"
            "  cat patch.txt\n"
            "Do not explore, edit, or run tests. Your next call will be the final submission call."
        )
    return (
        f"FINAL CALL — 1 of {limit} remaining (Submission Step 3/3).\n"
        "Submit now using this EXACT command:\n"
        "  echo COMPLETE_TASK_AND_SUBMIT_FINAL_OUTPUT && cat patch.txt\n"
        "Do not run any other command."
    )

"""Visible call budget for the clean mini-swe-agent pilots. No automatic submission."""


def reminder(used, limit=20):
    left = limit - used
    if left <= 0:
        return ''
    if left > 3:
        action = (f'Calls available for investigation, edits and testing: {left - 3}. '
                  'Reserve the final three calls for submission. Keep file reads short. '
                  'After a focused check, submit promptly rather than continuing to explore.')
    elif left == 3:
        action = 'Stop exploring. Create patch.txt now from your non-test source changes only.'
    elif left == 2:
        action = 'Inspect patch.txt now. Do not perform additional investigation or testing.'
    else:
        action = 'Submit your verified patch now using the exact submission command in the task instructions.'
    return f'\n[Call budget: {left} of {limit} remaining. {action}]'

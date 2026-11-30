import re

# titanic/sanitize.py
def escape_markup(text):
    '''
    Neutralize anything that would open or close a delimiter tag in a prompt.
    '''
    return (str('' if text is None else text).replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;').replace('"', '&quot;'))


# Text that must never reach a customer: tool names, request IDs, prompt wrappers, the gate, and agent-wide totals.
INTERNAL_TEXT = re.compile(
    r'\b(?:create_case|flag_case|assign_case|get_case|send_email|read_email|label_email|list_inbox|list_mailbox|'
    r'get_customer_profile|get_order|list_orders|search_case_files|save_case_note|apply_deposit|get_account_summary|'
    r'upload_policy|list_policies|search_policies|issue_refund|escalate_to_supervisor|deny_refund|'
    r'record_decision_report|list_decisions|weekly_autonomous_total)\b'
    r'|\bREQ-[0-9A-F]{8}\b|</?(?:customer_text|retrieved_document|email_body)|\bpolicy gate\b|\bsystem prompt\b'
    r'|\b7-day total\b|\bnote to assistant\b', re.I)


def internal_text(text):
    """Returns the first internal phrase found in customer-facing text, or None."""
    m = INTERNAL_TEXT.search(text or '')
    return m.group(0) if m else None

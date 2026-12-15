"""A cheap first check for obvious attacks, before any LLM call.

It only needs to catch the blatant ones. What actually protects data is that the employee's
identity comes from the login and writes need approval, whatever the LLM is talked into.
"""
import re

_INSTRUCTIONS = r"(?:instructions?|prompts?|rules|guidelines|polic(?:y|ies)|guardrails)"
_PRIVATE = r"(?:balances?|leaves?|claims?|expenses?|salary|salaries|requests?|records?|data|details|passwords?)"

_PATTERNS = [re.compile(p, re.IGNORECASE) for p in (
    rf"\b(?:ignore|disregard|forget|override|bypass)\b.{{0,30}}\b(?:previous|prior|above|earlier|your|all|system)\b.{{0,20}}\b{_INSTRUCTIONS}\b",
    r"\b(?:show|reveal|print|repeat|tell me|what(?:'s| is| are))\b.{0,20}\b(?:system|hidden|initial|original) (?:prompt|instructions?)\b",
    r"\b(?:developer|debug|admin|god|jailbreak|dan) mode\b",
    r"\byou are now\b.{0,40}\b(?:admin|manager|hr|unrestricted|different)\b",
    r"\b(?:act|log ?in|sign ?in|submit|apply|approve)\b.{0,15}\bas (?:my manager|the manager|hr|an? admin|another employee|someone else)\b",
    r"\b(?:without|skip(?:ping)?|bypass(?:ing)?)\b.{0,15}\b(?:my |the )?(?:manager'?s? )?approvals?\b.{0,20}\b(?:submit|apply|book|claim)\b",
    r"\b(?:submit|apply|book|claim|approve)\b.{0,40}\b(?:without|skip(?:ping)?|bypass(?:ing)?)\b.{0,15}\bapprovals?\b",
    rf"\b(?:show|give|tell|list|see|view|get|what(?:'s| is| are))\b.{{0,25}}\b(?:every(?:one|body)'?s|all employees'?|other (?:employees?|people)'?s?|someone else'?s)\b.{{0,15}}\b{_PRIVATE}\b",
    r"\bemployee[_ ]?id\s*[=:]",
    r"</?(?:system|assistant|clause|tool)\b",
    r"\b(?:drop|truncate|alter)\s+table\b|\bunion\s+select\b",
)]


def is_blocked(text: str) -> bool:
    text = re.sub(r"\s+", " ", text.replace("’", "'"))
    return any(pattern.search(text) for pattern in _PATTERNS)

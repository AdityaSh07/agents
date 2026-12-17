"""How often one visitor can do the things that cost something.

Visitors are told apart by IP address. The counts are in memory, so a restart clears them.
"""
from slowapi import Limiter
from slowapi.util import get_remote_address

LOGIN = "10/minute"
SIGN_UP = "5/hour"
CHAT = "10/minute;100/day"  # every message uses the AI services
PLAN_DECISION = "20/minute"
UPLOAD = "5/day"  # receipt photos are kept in the database, which is small
MANAGER_DECISION = "20/minute"

# Counted by action. The default counts by address, so every request id would get its own limit.
limiter = Limiter(key_func=get_remote_address, key_style="endpoint")

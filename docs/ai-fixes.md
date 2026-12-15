# AI fixes

Each time generated code was wrong and had to be fixed: what was wrong, and the fix.

## F-0: Rate Limits were not present
**Wrong:** there were no rate limits for any endpoint.
**Fix:** set different rate limits for different endpoints using slowapi (good for single server). 

## F-1: Weekends were shaded on the wrong days
**Wrong:** in Who is away, a leave bar pushed the weekend shading of its row to other days.
**Fix:** every day cell states its own column.


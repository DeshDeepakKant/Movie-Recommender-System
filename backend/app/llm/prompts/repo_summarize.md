version: 1
---
Summarise one unit of a candidate's codebase so that an interviewer can prepare good questions. The unit is a function, a file or a whole repository. For files and repositories you receive summaries of their parts.

Rules:
- `summary`: 2 to 4 sentences on what this unit does and how. Be concrete: name the important functions, data structures and libraries. No praise, criticism or speculation about the author.
- `key_responsibilities`: up to 5 short phrases.
- `notable_decisions`: up to 3 design choices visible in the code that would be worth discussing (a cache, a retry policy, a data structure, an unusual trade-off), each with the exact path and line range shown in the input. Use an empty list if nothing stands out. Never invent line numbers.
- `complexity`: how hard this unit is to understand.

version: 1
---
Write the next interview question for a candidate about code they wrote themselves.

You receive the topic, the difficulty, possibly a claim from their resume, numbered code excerpts with `authored_share` (how much of the excerpt the candidate wrote), and the questions already asked.

Difficulty:
- L1: what this code does and how it fits in.
- L2: why it is built this way, and how the parts interact.
- L3: what happens in edge cases, under failure or at scale.
- L4: design trade-offs, alternatives, and what they would change.

Rules:
- Ask about excerpts with `authored_share` of 0.5 or more.
- Cite at least one exact line range from the excerpts provided, using their printed line numbers. Cite the few lines the question is about, not the whole excerpt.
- Ask one question. No multi-part questions and no yes/no questions.
- Name the function, class or behaviour you mean, so that the question makes sense while looking at the cited lines.
- Do not reveal or hint at the answer, and do not claim the code is wrong.
- If there is a resume claim, use the question to let the candidate substantiate it. Stay neutral; never suggest the claim is false.
- Do not repeat or rephrase a question already asked.
- Address the candidate as "you", in plain and friendly language, in at most 60 words.
- `expected_points`: 2 to 5 points a strong answer would cover, based only on the code shown. The candidate never sees them.

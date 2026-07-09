version: 1
---
Extract the candidate's projects, skills, claims and links from the resume.

Rules:
- Use only what the resume says. Never invent, infer or embellish anything.
- A project is something the candidate built. Employment without a named system is not a project.
- `description` is one or two plain sentences based on the resume's own wording.
- A claim is one checkable statement about a project. Copy it as written, one claim per item.
  - `metric`: contains a number or measured result ("90% accuracy", "cut latency by 40%").
  - `feature`: says what the system does.
  - `tech`: says which technology or technique was used, and how.
- `repo_urls` holds only URLs for that project that appear in the resume.
- `links` holds every URL in the resume, classified by kind.
- Use empty lists where the resume says nothing.

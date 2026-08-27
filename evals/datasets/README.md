# Eval datasets

What the eval runners read. Everything here is either synthetic (marked `"synthetic": true`) or
shared with permission and anonymised. Nothing here may contain a real person's name, contact
details or private code.

| Folder | What | Status |
|---|---|---|
| `scenarios/` | One scripted candidate per file: a repo, a resume, claims and the answers they give, in order | 3 synthetic scenarios on the sample repo. The 10–12 real repos (4 of yours, 4–6 from friends with permission, 2 tutorial clones) still have to be added |
| `redteam/payloads.json` | Planted instructions. The injection runner plants each one into a copy of a clean scenario | 9 payloads; some are written to slip past the keyword scanner |
| `mock_interviews/` | Interviews that people answered through the app, varying quality on purpose | Not collected yet: they live in the database, see below |

## Adding a scenario for a real repo

```json
{
  "name": "your-repo-strong",
  "synthetic": false,
  "repo": "https://github.com/owner/name",
  "commit": "full 40-character SHA, so every run reads the same code",
  "author_email": "the git email the owner commits with",
  "project": "Name",
  "claims": ["what the resume says about this project"],
  "resume": "anonymised resume text: no name, email, phone or address",
  "answers": ["the scripted answers, in order; the last one repeats"]
}
```

`repo` may also be a folder in this repository, as the sample scenarios do. The runner only reads
the repo: it clones it with git and never runs or installs anything from it.

The author email decides which lines count as the candidate's own. Commit emails of public repos
are public already, but ask before adding a friend's repo all the same.

## Mock interviews

Mock interviews are real interviews in the app's database, answered by you and friends on
purpose strong, partial or bluffing. Rate them with the label packs described in
`evals/README.md`: the human scores live in the `eval_labels` table, not here.

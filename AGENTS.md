# Contributing with Codex

## Commit authorship

Keep the human contributor as the author. When Codex writes or substantially
revises code, tests, or documentation included in a commit, add this trailer
once, after a blank line at the end of the commit message:

```text
Co-authored-by: Codex <codex@openai.com>
```

Decide per commit. Leave the trailer out for human-only changes and when
Codex only discussed the work, reviewed it, ran tests, or handled Git commands.
Preserve other contributors' credits. For a squash merge, check the final
commit message for the applicable trailers before merging.

## Pull request reviews

Request a Codex review only when the maintainer asks for one. To request a
single review, post `@codex review` as a comment on the pull request.
Opening a pull request or pushing a commit should not trigger a review.
The maintainer decides whether to merge.

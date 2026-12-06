# CLAUDE.md — FilingLens

@AGENTS.md

All project rules for AI agents are in `AGENTS.md` (imported above). The notes below are specific to Claude Code.

## Claude Code specifics

- Keep a todo list per increment that mirrors its suggested commits in `docs/04-build-plan.md`, and one per stage.
- Work stage by stage as described in `AGENTS.md`: no plan-mode approval per increment; the stage report is the checkpoint.
- Ask before running anything that costs money (real LLM calls, the full 100-question evaluation) or touches the network outside SEC EDGAR, PyPI and GitHub.
- Never run `git push --force`, `git reset --hard` or delete unmerged branches without explicit approval. Pushing feature branches and squash-merging green PRs is allowed (see `AGENTS.md`).
- The owner may follow this session through Remote Control from a phone: keep stage reports (max 25 lines) short and readable on a small screen.
- Reply to the owner in Polish; everything written to the repository follows the language rules in `AGENTS.md`.

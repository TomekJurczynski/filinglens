# CLAUDE.md — FilingLens

@AGENTS.md

All project rules for AI agents are in `AGENTS.md` (imported above). The notes below are specific to Claude Code.

## Claude Code specifics

- Use plan mode for any increment that touches more than three files: show the plan, wait for approval, then implement.
- Keep a todo list per increment that mirrors its suggested commits in `docs/04-build-plan.md`.
- Ask before running anything that costs money (real LLM calls, the full 100-question evaluation) or touches the network outside SEC EDGAR, PyPI and GitHub.
- Never run `git push --force`, `git reset --hard` or delete branches without explicit approval.
- The owner may follow this session through Remote Control from a phone: keep end-of-increment summaries short and readable on a small screen.
- Reply to the owner in Polish; everything written to the repository follows the language rules in `AGENTS.md`.

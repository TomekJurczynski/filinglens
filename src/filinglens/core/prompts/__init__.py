"""Versioned prompts: one Markdown file per prompt, the version is part of the file name."""

from importlib.resources import files


def load_prompt(name: str) -> str:
    """Return the raw template of e.g. `qa_v1`."""
    return (files(__package__) / f"{name}.md").read_text(encoding="utf-8")


def render_prompt(name: str, **values: str) -> str:
    """Fill `{placeholders}` by plain replacement, so JSON braces in a prompt stay untouched."""
    text = load_prompt(name)
    for key, value in values.items():
        text = text.replace("{" + key + "}", value)
    return text

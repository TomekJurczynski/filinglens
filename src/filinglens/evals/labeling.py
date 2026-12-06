"""Labeling helper: find candidate chunks for a question and pick verbatim quotes as evidence.

The person labeling reads the question and the reference answer, looks at the candidates the
retriever finds, and chooses a sentence (or pastes one) that proves the answer. The tool only
accepts a quote that occurs literally in the chosen chunk and is at most 120 characters long.
`gold_chunk_ids` are then computed from the quotes, never typed in.
"""

import json
import re
from collections.abc import Callable, Sequence
from pathlib import Path

from filinglens.core.interfaces import Retriever
from filinglens.core.schemas import Chunk
from filinglens.evals.dataset import MAX_QUOTE_CHARS, GoldEvidence
from filinglens.evals.gold import gold_chunk_ids, normalize

_SENTENCE_END = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9\"(\u201c])")
MIN_QUOTE_CHARS = 10


def candidates(
    retriever: Retriever, question: str, companies: Sequence[str], k: int = 10
) -> list[Chunk]:
    """Top candidates for the question; with several companies each one gets its share."""
    share = max(1, k // len(companies))
    found: list[Chunk] = []
    for company in companies:
        result = retriever.retrieve(question, company=company, k=share, mode="hybrid")
        found.extend(h.chunk for h in result.chunks)
    return found[:k]


def quote_options(text: str, max_chars: int = MAX_QUOTE_CHARS) -> list[str]:
    """Literal pieces of `text` that can serve as a quote: sentences and table rows of up to
    `max_chars`; a longer sentence is offered as its beginning, cut at a word boundary."""
    options: list[str] = []
    for line in text.split("\n"):
        for sentence in _SENTENCE_END.split(line.strip()):
            piece = sentence.strip()
            if len(piece) < MIN_QUOTE_CHARS:
                continue
            if len(piece) > max_chars:
                cut = piece[:max_chars]
                piece = cut[: cut.rfind(" ")] if " " in cut else cut
            if len(piece) >= MIN_QUOTE_CHARS and piece not in options:
                options.append(piece)
    return options


def evidence_for(chunk: Chunk, quote: str) -> GoldEvidence:
    """Evidence entry for a quote, after checking it is literally in the chunk."""
    quote = quote.strip()
    if not MIN_QUOTE_CHARS <= len(quote) <= MAX_QUOTE_CHARS:
        raise ValueError(f"a quote has {MIN_QUOTE_CHARS}-{MAX_QUOTE_CHARS} characters")
    if normalize(quote) not in normalize(chunk.text):
        raise ValueError("this text is not in the chunk")
    return GoldEvidence(doc_id=chunk.doc_id, section=chunk.section or "", quote=quote)


def label_session(
    pool: Sequence[Chunk],
    all_chunks: Sequence[Chunk],
    ask: Callable[[str], str],
    say: Callable[[str], None],
) -> list[GoldEvidence]:
    """Interactive loop: pick a candidate, then a quote; empty answer at the first prompt ends."""
    chosen: list[GoldEvidence] = []
    while True:
        say("")
        for number, chunk in enumerate(pool, start=1):
            preview = " ".join(chunk.text.split())[:160]
            say(f"[{number}] {chunk.source_label}  ({chunk.chunk_id})\n    {preview}")
        answer = ask("Candidate number (Enter = done)").strip()
        if not answer:
            return chosen
        if not answer.isdigit() or not 1 <= int(answer) <= len(pool):
            say("Not a candidate number.")
            continue
        chunk = pool[int(answer) - 1]
        options = quote_options(chunk.text)
        for number, option in enumerate(options, start=1):
            say(f"  ({number}) {option}")
        pick = ask("Quote number, or paste your own quote (Enter = back)").strip()
        if not pick:
            continue
        quote = (
            options[int(pick) - 1] if pick.isdigit() and 1 <= int(pick) <= len(options) else pick
        )
        try:
            evidence = evidence_for(chunk, quote)
        except ValueError as error:
            say(f"Rejected: {error}.")
            continue
        chosen.append(evidence)
        ids = gold_chunk_ids(evidence, all_chunks)
        say(f"Added: {evidence.quote!r}\n  gold chunks: {', '.join(ids)}")


def save_evidence(path: Path, record_id: str, evidence: Sequence[GoldEvidence]) -> None:
    """Replace `gold_evidence` of one record in a JSONL file; all other lines stay untouched."""
    lines = path.read_text(encoding="utf-8").splitlines()
    found = False
    for index, line in enumerate(lines):
        if line.strip() and json.loads(line)["id"] == record_id:
            record = json.loads(line)
            record["gold_evidence"] = [e.model_dump() for e in evidence]
            lines[index] = json.dumps(record, ensure_ascii=False)
            found = True
    if not found:
        raise KeyError(f"{record_id} is not in {path.name}")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")

"""Interview transcripts in WebVTT and SubRip (SRT) format.

Consecutive cues from the same speaker are merged into one turn, which becomes one block.
The block keeps the time range and the speaker label, so evidence from an interview is cited
by timestamp (``00:03:12-00:03:40, Operations lead``).

Speakers are read from WebVTT voice tags (``<v Ana>``) or from a ``Name:`` prefix at the start
of the cue text. Transcription itself (Whisper) is not part of this module.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from evidonto.errors import ParseError
from evidonto.ingest.base import Block, LineIndex, ParsedDocument, read_text
from evidonto.models import SourceKind, Span
from evidonto.textutil import normalize_ws

_TIMING = re.compile(
    r"(?P<start>(?:\d{1,2}:)?\d{1,2}:\d{2}[.,]\d{1,3})\s*-->\s*(?P<end>(?:\d{1,2}:)?\d{1,2}:\d{2}[.,]\d{1,3})"
)
_VOICE = re.compile(r"^<v(?:\.[\w.-]+)?\s+([^>]+)>")
_TAG = re.compile(r"</?[^>]+>")
_PREFIX_SPEAKER = re.compile(r"^([A-Z][\w.'-]*(?:\s+[A-Z][\w.'-]*){0,3})\s*:\s+(?=\S)")
_NOTE_TITLE = re.compile(r"^NOTE\s+(?:Title|title)\s*:\s*(.+)$")


@dataclass
class Cue:
    start: float
    end: float
    text: str
    speaker: str | None
    offset_start: int
    offset_end: int


def parse_timestamp(value: str) -> float:
    value = value.replace(",", ".")
    parts = value.split(":")
    try:
        if len(parts) == 3:
            hours, minutes, seconds = int(parts[0]), int(parts[1]), float(parts[2])
        elif len(parts) == 2:
            hours, minutes, seconds = 0, int(parts[0]), float(parts[1])
        else:
            raise ValueError(value)
    except ValueError as exc:
        raise ParseError(f"invalid timestamp {value!r}") from exc
    return hours * 3600 + minutes * 60 + seconds


class TranscriptParser:
    extensions = (".vtt", ".srt")
    media_type = "text/vtt"

    def parse(self, path: Path) -> ParsedDocument:
        text = read_text(path)
        doc = self.parse_text(text, srt=path.suffix.lower() == ".srt")
        if not doc.title:
            doc.title = path.stem.replace("-", " ").replace("_", " ").capitalize()
        return doc

    def parse_text(self, text: str, *, srt: bool = False) -> ParsedDocument:
        cues, title = self._cues(text)
        index = LineIndex(text)
        blocks: list[Block] = []
        turn: list[Cue] = []

        def flush() -> None:
            if not turn:
                return
            speaker = turn[0].speaker
            body = normalize_ws(" ".join(c.text for c in turn))
            label = f"{speaker}: {body}" if speaker else body
            blocks.append(
                Block(
                    text=label,
                    span=Span(
                        start=turn[0].offset_start,
                        end=turn[-1].offset_end,
                        line_start=index.line_of(turn[0].offset_start),
                        line_end=index.line_of(max(turn[-1].offset_start, turn[-1].offset_end - 1)),
                        time_start=turn[0].start,
                        time_end=turn[-1].end,
                        speaker=speaker,
                    ),
                    kind="cue",
                )
            )
            turn.clear()

        for cue in cues:
            if turn and cue.speaker != turn[-1].speaker:
                flush()
            turn.append(cue)
        flush()

        speakers = sorted({c.speaker for c in cues if c.speaker})
        duration = cues[-1].end if cues else 0.0
        return ParsedDocument(
            text=text,
            blocks=blocks,
            title=title,
            kind=SourceKind.INTERVIEW,
            media_type="application/x-subrip" if srt else self.media_type,
            metadata={
                "speakers": speakers,
                "duration_seconds": round(duration, 3),
                "cues": len(cues),
            },
        )

    def _cues(self, text: str) -> tuple[list[Cue], str | None]:
        cues: list[Cue] = []
        title: str | None = None
        lines = text.split("\n")
        offsets: list[int] = []
        position = 0
        for line in lines:
            offsets.append(position)
            position += len(line) + 1

        i = 0
        last_speaker: str | None = None
        while i < len(lines):
            line = lines[i].strip()
            note = _NOTE_TITLE.match(line)
            if note:
                title = note.group(1).strip()
            timing = _TIMING.search(line)
            if not timing:
                i += 1
                continue
            start = parse_timestamp(timing.group("start"))
            end = parse_timestamp(timing.group("end"))
            body_lines: list[str] = []
            j = i + 1
            while j < len(lines) and lines[j].strip():
                body_lines.append(lines[j].strip())
                j += 1
            if body_lines:
                raw = " ".join(body_lines)
                speaker = None
                voice = _VOICE.match(raw)
                if voice:
                    speaker = voice.group(1).strip()
                    raw = raw[voice.end() :]
                else:
                    prefix = _PREFIX_SPEAKER.match(raw)
                    if prefix:
                        speaker = prefix.group(1).strip()
                        raw = raw[prefix.end() :]
                content = normalize_ws(_TAG.sub("", raw))
                if speaker is None:
                    speaker = last_speaker  # a cue without a label continues the previous turn
                last_speaker = speaker
                if content:
                    end_offset = offsets[j - 1] + len(lines[j - 1])
                    cues.append(
                        Cue(
                            start=start,
                            end=end,
                            text=content,
                            speaker=speaker,
                            offset_start=offsets[i],
                            offset_end=end_offset,
                        )
                    )
            i = j
        return cues, title

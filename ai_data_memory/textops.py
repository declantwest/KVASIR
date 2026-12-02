"""Deterministic normalization/chunking with optional Cython acceleration."""


def normalize_text_python(text: str) -> str:
    output = []
    pending_space = False
    for character in text:
        if character.isspace():
            pending_space = bool(output)
        else:
            if pending_space:
                output.append(" ")
                pending_space = False
            output.append(character)
    return "".join(output)


try:
    from ._textops import normalize_text
    ACCELERATED = True
except ImportError:
    normalize_text = normalize_text_python
    ACCELERATED = False


def chunk_text(text: str, max_chars: int = 1200) -> list[str]:
    if not isinstance(max_chars, int) or isinstance(max_chars, bool) or max_chars < 1:
        raise ValueError("max_chars must be a positive integer")
    text = normalize_text(text)
    chunks = []
    start = 0
    length = len(text)
    while length - start > max_chars:
        end = text.rfind(" ", start, start + max_chars + 1)
        if end <= start:
            end = start + max_chars
        chunks.append(text[start:end])
        start = end
        while start < length and text[start] == " ":
            start += 1
    if start < length:
        chunks.append(text[start:])
    return chunks

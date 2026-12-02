"""Record conventions shared by storage, import, retrieval, and MCP adapters."""

from dataclasses import dataclass, field
from datetime import datetime, timezone
import hashlib
from pathlib import Path
import json
import os
from typing import Any
from uuid import UUID, uuid5

NAMESPACE = UUID("de9a3bce-52f1-5ee4-836a-d52c52846d5c")
ROOT = Path(__file__).resolve().parents[1]


def check_installation(root: Path = ROOT) -> None:
    """A relocated installation must be explicitly rebound before use."""
    marker = root / 'installation.json'
    if marker.exists():
        policy = json.loads(marker.read_text(encoding='utf-8'))
        if policy.get('retired'):
            raise RuntimeError('This installation was retired. Open ' + policy['canonical_root'])
        if root.resolve() != Path(policy['canonical_root']).resolve():
            raise RuntimeError('Installation moved: run repair-location.ps1 before starting KVASIR')
        if policy.get('local_only', True):
            candidates = [Path(v).resolve() for k, v in os.environ.items()
                          if k.lower().startswith('onedrive') and v]
            if any(p == root.resolve() or p in root.resolve().parents for p in candidates):
                raise RuntimeError('KVASIR must remain outside OneDrive')
        temporary = root / 'cache' / 'tmp'
        temporary.mkdir(parents=True, exist_ok=True)
        os.environ.update(TEMP=str(temporary), TMP=str(temporary),
                          XDG_CACHE_HOME=str(root / 'cache'),
                          HF_HOME=str(root / 'cache' / 'huggingface'),
                          PYTHONDONTWRITEBYTECODE='1')


check_installation()


def stable_id(kind: str, *parts: str) -> str:
    """Stable UUID5 with unambiguous length-prefixed natural-key components."""
    if not kind or not parts or any(not isinstance(p, str) for p in parts):
        raise ValueError("A kind and string identity components are required")
    key = "".join(f"{len(p)}:{p}" for p in (kind, *parts))
    return str(uuid5(NAMESPACE, key))


def content_hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="microseconds")


def validate_date(value: str | None) -> None:
    if value is not None:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            raise ValueError("Dates must include a timezone")


def confined_path(path: str | Path, *, root: Path = ROOT) -> Path:
    """Resolve a prospective runtime path; reject traversal and symlink escapes."""
    root = root.resolve()
    result = Path(path)
    if not result.is_absolute():
        result = root / result
    result = result.resolve()
    if result != root and root not in result.parents:
        raise ValueError("Memory paths must remain inside AI_Data_Memory")
    return result


@dataclass(frozen=True)
class ChatInput:
    """Normalized importer input; remote IDs, not titles, identify chats."""

    external_id: str
    title: str
    messages: list[dict[str, Any]]
    provider: str = "export"
    project_id: str | None = None
    source_uri: str | None = None
    updated_at: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not self.external_id.strip() or not self.provider.strip():
            raise ValueError("external_id and provider are required")
        validate_date(self.updated_at)
        for message in self.messages:
            if not isinstance(message, dict) or not isinstance(message.get("text"), str):
                raise ValueError("Each message requires a string text")
            if message.get("role", "unknown") not in {"user", "assistant", "system", "tool", "unknown"}:
                raise ValueError("Unsupported message role")
            validate_date(message.get("created_at"))


@dataclass(frozen=True)
class DecisionInput:
    text: str
    source_version_id: str
    passage_id: str
    origin: str = "inferred"
    verification: str = "unverified"
    evidence: str | None = None
    verified_at: str | None = None
    valid_until: str | None = None
    supersedes_id: str | None = None

    def __post_init__(self) -> None:
        if not self.text.strip() or not self.source_version_id or not self.passage_id:
            raise ValueError("Decision text and source passage are required")
        if self.origin not in {"explicit", "inferred"}:
            raise ValueError("origin must be explicit or inferred")
        if self.verification not in {"unverified", "source_checked", "fact_checked"}:
            raise ValueError("Unsupported verification")
        if self.verification != "unverified" and (not self.evidence or not self.verified_at):
            raise ValueError("Verified records require evidence and a verification date")
        validate_date(self.verified_at)
        validate_date(self.valid_until)

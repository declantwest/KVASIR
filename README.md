# KVASIR

KVASIR is a local Windows assistant and searchable memory system. It stores versioned sources in SQLite, retrieves relevant passages with provenance, and offers a desktop interface, a command-line interface, and an MCP server.

## Getting started

Use a Windows checkout of this repository. Place a compatible Windows Python 3.12 runtime with the standard library and SQLite support at `runtime/python/`. From PowerShell in the repository root:

```powershell
.\runtime\python\python.exe -B run_memory.py init
.\memory.ps1 status
.\memory.ps1 search 'search terms' --mode keyword
.\runtime\python\python.exe -B launch_kvasir.py
```

SQLite keyword search works without model weights. Desktop voice, local answers, and hybrid retrieval require additional optional dependencies or models. See the guides below. Configure your own client and browser connections for this checkout.

## Source and documentation

- [Architecture](docs/design.md) and [record models](docs/records.md)
- [Retrieval](docs/retrieval.md) and [local embedding setup](docs/local-embedding-model.md)
- [Local answers](docs/local-answers.md), [voice](docs/voice-conversation.md), and [desktop explorer](docs/explorer.md)
- [MCP setup](docs/mcp.md), [capture hooks](docs/hooks.md), and [browser extension](docs/browser-connection.md)
- [Conversation imports](docs/importing.md), [chat sync](docs/all-chats-sync.md), and [recovery bundles](docs/recovery-bundles.md)
- [Tests and optional Cython builds](docs/compilation.md)

This repository starts from KVASIR source release 1.2.1. Runtime downloads, SQLite databases, imported conversations, credentials, and backups belong in local storage.

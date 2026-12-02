# KVASIR

KVASIR is a Windows app for searching saved conversations and notes. Search results open the original passages. With an optional local model, KVASIR can also answer questions and cite the passages it used.

## Start here

1. Clone or download this repository and open PowerShell in its root.
2. Put a complete Windows Python 3.12 runtime at `runtime/python/`. Use a runtime with SQLite, Tkinter, and pip. The desktop also needs Pillow and the other dependencies listed below.
3. Initialize your local database and launch KVASIR.

```powershell
.\runtime\python\python.exe -B -m pip install --no-cache-dir --no-compile -r requirements-desktop-math.lock.txt
.\memory.ps1 init
.\runtime\python\python.exe -B launch_kvasir.py
```

The database starts empty. [Import the sample conversation](docs/importing.md), then search for **release checklist**. You can also search from PowerShell:

```powershell
.\memory.ps1 search 'release checklist' --mode keyword
```

Keyword search needs no model weights. Hybrid search uses an optional embedding model. Conversation answers and voice use separate local models.

## Find the right guide

| I want to… | Guide |
| --- | --- |
| Add conversations and find original passages | [Import a conversation](docs/importing.md) · [Search your memory](docs/search-interface.md) |
| Ask a question or use the microphone | [Local answers](docs/local-answers.md) · [Voice](docs/voice-conversation.md) |
| Connect a client or capture Codex chats | [MCP setup](docs/mcp.md) · [Capture hooks](docs/hooks.md) |
| Save Chrome pages or read my calendar | [Chrome connector](docs/browser-connection.md) · [Google connection](docs/google-connection.md) |
| Back up or restore an installation | [Recovery bundles](docs/recovery-bundles.md) |
| Browse all guides | [Documentation index](docs/README.md) |

The live SQLite database, imported conversations, credentials, and model files stay in local storage.

# Import a conversation

Place JSON exports in your local `imports/` folder. To try importing with a sample, run these commands in PowerShell from the repository root:

```powershell
.\memory.ps1 init
New-Item -ItemType Directory -Force imports | Out-Null
$sample = @{
    external_id = 'example-release-checklist'
    title = 'Example release checklist'
    messages = @(
        @{ role = 'user'; text = 'The release checklist starts with a backup.' }
        @{ role = 'assistant'; text = 'Then run the tests and review the results.' }
    )
}
$sample | ConvertTo-Json -Depth 4 | Set-Content -Encoding utf8 imports\example-conversation.json
.\memory.ps1 import imports\example-conversation.json
.\memory.ps1 search 'release checklist' --mode keyword
```

For a real export, replace the sample path with your file under `imports/`. Open the search result in KVASIR to read the original passage.

## Supported formats

- Normalized JSON can contain a conversation, a list, or a top-level `conversations` list. Each conversation has an `external_id`, a `title`, and messages with a `role` and `text`. Messages can also include original IDs and timezone-aware timestamps.
- ChatGPT mapping exports follow the branch ending at `current_node`. Nontext attachments are outside the importer’s coverage.
- Connected Codex snapshots can include incomplete pages. See [on-demand chat sync](all-chats-sync.md) for pagination and coverage.

Repeated imports reuse identical source versions. When text changes, KVASIR creates a new revision and preserves the old one. The import report lists failures while valid records can still commit.

For Python integrations, call `import_file(db, path)` for a confined file or `import_payload(db, payload)` for normalized data. See [record format](records.md).

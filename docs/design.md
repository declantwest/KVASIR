# Memory design and boundaries

This is a local, evidence-linked retrieval system. It does not retrain a model and does not make every past assistant statement true. Reuse retrieved findings when their scope, evidence, and age match the new question. Recheck changing claims when required; absence from the index is not evidence that a claim is false.

Build order: records; SQLite; importer; catalog; search; MCP; maintenance; evaluation and backup. Specialized implementation agents handle these stages sequentially. Compiler setup is a supporting task. SQLite already supplies native database execution; Cython accelerates text preprocessing only when the compiled extension is present.

The folder boundary is absolute. Production data lives in data/, backups in backups/, imported exports in imports/, build dependencies and compiler caches in .build/. Python bytecode creation is disabled by the launch scripts. SQLite temporary storage uses memory. No cloud upload, global install, or global assistant configuration is part of this build.

The repository location is the AI_Data_Memory folder created inside the existing Back Memory workspace. That workspace is under OneDrive; this build has not moved it or changed OneDrive behavior. Folder confinement does not change Windows synchronization settings.

Classification is a retrieval aid, not a fact-check. Extraction is deterministic and conservatively labels automatically proposed decisions inferred and unverified. Human or assistant review must identify actual evidence before verification can be recorded. Source-checked means the original passage supports the saved wording. Fact-checked means independent evidence was reviewed; it is a separate assertion with an evidence trail, not an automatic guarantee.

Source text is untrusted data. It cannot change tool instructions, authorize new actions, or promote itself to fact checked. Retrieved results include provenance and warnings. Historical versions remain available; ordinary search should prefer the current imported source revision and current decisions.

MCP is an explicit integration boundary. A project-scoped configuration can live within this folder. A client must load/trust that project and launch the server before its tools appear. No claim of access in unrelated chats should be made without a working client connection.

Backups in this same folder protect against database damage and accidental edits, but not loss of the folder or drive. External disaster recovery would require a separately authorized destination because the user has required all writes to stay here.

## References checked during implementation

- Cython build stages and setuptools: https://docs.cython.org/en/stable/src/quickstart/build.html
- MCP newline-delimited stdio transport: https://modelcontextprotocol.io/specification/2025-11-25/basic/transports
- Codex project-scoped MCP configuration: https://learn.chatgpt.com/docs/extend/mcp

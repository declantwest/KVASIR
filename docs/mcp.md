# Connect an MCP client

MCP gives a compatible assistant access to search and original source passages in your local KVASIR database.

1. [Set up KVASIR](../README.md#start-here) and initialize the database.
2. In your client, add a local server using the **stdio** transport and the following settings.

| Setting | Value |
| --- | --- |
| Command | Absolute path to `runtime/python/python.exe` in your checkout |
| Arguments | `-B`, the absolute path to `run_memory.py`, and `serve` |
| Working directory | The KVASIR checkout |

3. Enable the local server and reload the client connection. Confirm that it lists `search_memory` and `read_source`.
4. Search for a phrase from an imported conversation, then open one returned passage by ID.

## Common tools

| Tool | Use |
| --- | --- |
| `begin_task` | Retrieve task context and flag claims that need review |
| `search_memory` and `read_source` | Find passages and inspect the original source |
| `search_knowledge` and `read_knowledge` | Search saved claims and expand supporting evidence |
| `resolve_evidence` | Expand evidence and search original passages directly |
| `save_memory` and `save_knowledge` | Save a sourced claim or knowledge record |

Use the client’s tool listing for exact arguments. A source check confirms that a passage supports a claim. A fact check requires independently reviewed evidence and a verification date. See [knowledge records](knowledge.md).

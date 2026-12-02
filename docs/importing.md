# Importing sources

Import is explicit and local. Place UTF-8 JSON exports under this folder (for example `imports/conversations.json`); the importer does not inspect private application storage or discover past chats automatically.

`import_file(db,path,provider='export')` reads a confined JSON file. `import_payload(db,payload,provider='export',source_uri='memory:payload')` accepts one record, a list, or `{'conversations': [...]}` and returns an import-run report. Each valid record commits independently; invalid records have failed ledger entries. `import_chat(db,chat)` is the lower-level atomic single-record API and does not create an import-run ledger.

A normalized record has `external_id`, `title`, and `messages` (`role`, `text`, optional `id` and timezone-aware `created_at`). Optional fields include `provider`, `project_id`, `source_uri`, `updated_at`, and `metadata`. External IDs identify chats independently of their titles. Existing project IDs are reused; other project identifiers get stable UUIDs.

ChatGPT `conversations.json` mapping exports import only ancestors of `current_node`, excluding abandoned branches. The exported text and original content objects are retained, but nontext attachments are not parsed. Connector `read_thread` snapshots are also accepted; a partial page remains explicitly marked `metadata.partial` with its cursor. Such a snapshot is not evidence that the whole conversation was indexed. Importing successive pages is not automatic merging; combine chronological messages into a normalized record for a complete chat.

Source versions contain canonical JSON with untouched message text and coverage metadata. Passages are whitespace-normalized chunks for retrieval; their locators identify message and chunk indices. Source and version IDs, plus original text, should be used for citations. Import itself never labels assistant claims as independently verified facts.

Repeated identical content does not duplicate versions/passages. `source_heads` indicates the most recently imported observation, including an A → B → A reversion. Search current sources through that pointer, not maximum version creation time. A changed record reuses the chat ID and creates a content-addressed version; earlier content is preserved.

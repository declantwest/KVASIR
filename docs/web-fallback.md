# Internet fallback for KVASIR

Implemented and checked November 9, 2026 in the existing Desktop installation.

In Conversation, **Look online when local information is incomplete** is enabled by default. Uncheck it for local-only answering. This checkbox applies to subsequent questions in the current app session; it is not a global Codex setting. The environment variable `KVASIR_WEB_FALLBACK=0` also starts the app/engine in local-only mode.

## Answer flow

1. Search local memories using the existing project/type/date scope.
2. For eligible public questions with some local evidence, ask the local model for a small JSON sufficiency assessment. If it explicitly reports insufficient evidence, continue online. With no local sources, eligible public questions go directly to web lookup. A malformed assessment preserves the local-only route.
3. Display: "I don't have enough information in local memory to fully answer this. I'll look on the internet."
4. Search Yahoo Search and retrieve up to three public HTTPS text pages, normally from different hostnames. This is a public HTML adapter with no API key; provider layout changes or anti-bot blocks can interrupt it.
5. Name the actual retrieved domains and generate the answer locally with citations. Official documentation and primary publishers are preferred in the generation instructions. Search ranking and model judgement are not independent source verification.
6. Internet sources appear beside the answer as external, unverified page excerpts. Click a citation or source card to inspect the excerpt and its retrieval date, then **Open original website** to visit the URL. Resume last preserves the source snapshots and links.

Project/type/date filters scope local memories, not public web pages. Page dates are retrieval timestamps, not claims about publication dates. The local speech pathway reads the same disclosed answer.

## Limits and failures

Personal recall, private paths, emails, credential-like questions and bare pronoun follow-ups are conservatively kept local. Only the current eligible question is submitted to search; memory passages, local paths, project identifiers and conversation history are not appended. Eligibility is a conservative wording heuristic, not a general sensitive-data detector; uncheck the option before entering other confidential material. General questions containing words such as "my" or "that" may also stay local. Public sources cannot establish a user's missing personal history.

The lookup checks cancellation between network operations, uses socket timeouts, limits body sizes, follows at most five redirects, and has an overall loop deadline. DNS resolution/individual blocking operations may delay cancellation; the deadline is not a hard process-level timeout. Only HTTPS on port 443 is fetched. Public DNS addresses are checked and the connection is pinned to a checked address with TLS validation for the original hostname. Redirect destinations are checked again. Scripts/forms are not executed.

If online search fails or no pages can be read, the answer explicitly reports failure and retains only what local evidence supports. No search snippets are treated as read pages. Pages are untrusted external claims. Web snippets and generated answers are not inserted into the memory database by this feature. Existing conversation archive persistence remains separate from independent evidence; deliberate Save note remains a generated note requiring review.

The model is instructed to acknowledge gaps and cite claims. Citation validation detects missing/unknown labels, not semantic correctness of every claim. A retrieved page can still be irrelevant, outdated or wrong.

## Files and verification

- `ai_data_memory/web_lookup.py`: public-question gate, local sufficiency check, Yahoo HTML adapter, bounded HTTPS reader and page extraction.
- `ai_data_memory/answering.py`: orchestration, disclosures, mixed evidence and citations.
- `desktop_ask.py`, `desktop_sources.py`, `desktop_reader.py`: optional lookup control, status, external source metadata and original links.
- `tests/test_web_fallback.py`: focused routing, failure, cancellation, public-address, extraction, reader and archive checks.
- `evaluations/verify_web_fallback.py`: real no-local-evidence network/model acceptance.
- `data/web-fallback-acceptance/`: dated live results and regression report. Synthetic assessment inputs are test fixtures only and are not inserted in the database.

Pre-change backup: `backups/web-fallback-20261109T154120Z/application.zip`. This contains the four changed existing modules. For application rollback, close KVASIR, preserve the current versions, restore those original modules from the archive, and leave the new inert lookup/test files or remove them deliberately. Do not roll back the memory database to remove this feature.

## Final acceptance

The final affected suite passed 195 checks with zero failures, errors or skips, including 29 focused fallback checks. Repeated short-lived Tk unit windows emitted ThemeChanged teardown warnings; the test results passed. The real local model routed an incomplete-evidence fixture online and kept a sufficient fixture local. A real no-local-evidence question completed public search, page reading and local synthesis. In the actual default-scope app, a Webb cooling question triggered lookup and cited two NASA pages. Source-card reading, original NASA URL opening in Chrome, app restart, Resume last and restored inline web citation navigation were observed. The updated app is left open on the resumed answer and NASA excerpt.

These are functional checks, not a general factual-accuracy certification. An earlier local-only urllib answer omitted citations and the existing UI flagged it; that reply is not counted as verified answer correctness.


November 9 routing repair: public yes/no and who/when/where-is questions use the general route. Explicit "look on the internet" resolves a same-scope prior public user question, with clarification for private or missing topics. Search retries once on a transient failure within the existing deadline. Regression suite: 74 passed; real original-question network/model check in data/internet-routing-repair-20261109.json.

# Gmail and Google Calendar connection

Implemented November 9, 2026. Read-only, on demand; no background schedule.
The standalone application requires its own Google Desktop OAuth client. Connected Google tools in Codex are not credentials for this app.

## Setup
1. In Google Cloud Console, create/select your own project and enable Gmail API and Google Calendar API.
2. Configure Google Auth platform Branding, Audience, and Data Access. For a personal Gmail account use External audience, and add your account as a test user if the app is in Testing. Google may require reauthorization or verification depending on publishing status and policies.
3. Create an OAuth client with application type Desktop app. Download its JSON.
4. Restart KVASIR to load the new code. Open Google in the Conversation toolbar.
5. Choose OAuth JSON. Its client configuration is copied to Windows DPAPI-protected storage under data/google. Sign in with Google and review the requested read-only scopes.
6. Select All projects. Ask /google status, /google report What do I need to do this week?, or /google report Summarize emails about onboarding.
7. Review original source citations and coverage before treating generated action items as tasks.

Only https://www.googleapis.com/auth/gmail.readonly and https://www.googleapis.com/auth/calendar.events.readonly are requested.
OAuth uses PKCE, random state, a temporary listener bound to 127.0.0.1 and Google's browser sign-in. The app never asks for a Google password. Credentials/tokens are encrypted with Windows DPAPI for this Windows user. Existing plaintext downloaded client JSON should be handled as credentials and is not imported into memory.

CLI from this installation:
runtime/python/python.exe -B -m ai_data_memory.google_reports status
runtime/python/python.exe -B -m ai_data_memory.google_reports configure PATH_TO_DESKTOP_CLIENT_JSON
runtime/python/python.exe -B -m ai_data_memory.google_reports authorize

## Coverage and limitations
The report reads Gmail messages received from 30 days before the calendar window through its end; spam/trash excluded, up to 100 matching messages. A topic after 'about' or 'regarding' becomes a literal Gmail search.
Calendar: primary only; window starts today and defaults to seven days; today, tomorrow, this week and next week are recognized. UI date filters override the window (end date inclusive in the UI). Up to 500 events. Secondary calendars, Google Tasks, attachments and school Outlook are not included.
This first version makes a fresh bounded API query each time. It does not run incremental background sync. Query limits and source selection are disclosed. A failure never silently falls back to cached data.
Only up to 12 sources enter local model synthesis. Excerpts may truncate source bodies. If the local model is unavailable a source digest is shown. Reports are drafts; mail read status and past events never establish task completion.
Explicit Google questions and 'what do I need to do', 'my tasks', 'my deadlines', 'my upcoming meetings' route to Google reports; use /status for local project status.
Sources are versioned in the existing database with external roles and point-in-time observation notices. An archived source is not proof of a currently active deadline. Live reports use only the current successful API fetch. Copies and reports remain under imports/google. Generated reports are not imported as independent factual evidence.
Signing out/revoking the app via the Google account disconnects future access but does not erase already imported local observations. No remote modifying operations are implemented.
No credentials or live Google data were available during implementation. Offline tests do not establish a working Google connection.

Sources:
https://developers.google.com/identity/protocols/oauth2/native-app
https://developers.google.com/workspace/gmail/api/quickstart/python
https://developers.google.com/workspace/gmail/api/reference/rest/v1/users.messages/list
https://developers.google.com/workspace/calendar/api/v3/reference/events/list

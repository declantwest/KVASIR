# Project work in KVASIR

1. Select your project in the main window.
2. Open **Project tools** beside **Save note**.
3. Use **Project status** for a cited overview, or **Review and draft tasks** for a saved proposed task list. You can also ask “Where are we on this project?” or enter `/review`.
4. In **Tasks**, enter a title, optional description/date, and choose **Create task**. Select a row to edit it, change pending/in_progress/completed, or complete it. Changes preserve revisions and source references. Refresh if another window changed the task.
5. In **Files and drafts**, choose **Connect folder…** yourself. Find files by path/name, select one and click **Read selected file**. Edit the draft box and choose **Save draft and verify**. The original file stays intact; the saved draft path is reported.
6. Use **Stop** in the conversation while a workflow runs. A draft committed before cancellation remains disclosed in the run journal. Review draft suggestions before creating actual tasks.
7. Close/reopen KVASIR, select the same project/filters and **Resume last** to reopen the conversation and citations. Tasks and connections persist independently.

Status is an attributed extractive draft: inspect source dates and citations for decisions or unresolved items that may have changed. Office/PDF files and arbitrary autonomous actions are outside this first version. See evaluations/project-work-20261108/REPORT.md for acceptance evidence and recovery.

Project status now saves the full answer, structured categories, original passage snapshots and source verification in its atomic run journal. Use `/status latest` or **Reopen saved status** in Project tools after restarting. Reopening checks the saved citations against the current database; changed revisions or decision metadata are flagged rather than silently presented as current. Verification checks attribution, not independent factual truth. Status remains bounded and extractive; conflicting historical reports require review.

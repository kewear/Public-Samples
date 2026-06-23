---
name: native-prompt-column
description: "Create, verify, and troubleshoot a native Dataverse AI prompt column (SourceType=4) via the AIModelPublish Web API. Use when the user wants to add an AI prompt/Suggested-Next-Step column to a table, when a prompt column returns NULL, or to pre-flight a lab environment for the PostOperationPublishAsync publish bug before students run the lab."
---

# Skill: Native Dataverse AI Prompt Column — Create, Verify, Preflight

Create a **native** AI prompt column (`SourceType=4`) on a Dataverse table using the
`AIModelPublish` Web API action — no maker-portal clicks required. The column auto-generates
an AI value whenever a **prompt-referenced** column on the record is updated.

This skill exists because of a real lab failure: a known **environment-level platform bug**
can silently leave the AI model unpublished, so the column is created successfully but always
returns **NULL**. **Always run the preflight first** — especially before a class — to catch a
broken environment before students invest time in it.

---

## When to Use

- "Create a native AI prompt column / Suggested Next Step column on `<table>`."
- A prompt column was created but its value is always **NULL**.
- Pre-class environment validation: "Is this lab environment healthy for the prompt-column lab?"
- Resetting / cleaning up a half-created prompt column between attempts.

## Do NOT Use When

- The user wants an **AI Builder Power Automate** prompt action (not a native column).
- The user wants generic Dataverse column creation → use `dv-metadata`.
- The user wants to query/aggregate records → use `dv-query`.

---

## Prerequisites

- An initialized Dataverse workspace: `.env` (with `DATAVERSE_URL`, `TENANT_ID`) and
  `scripts/auth.py` present. If missing, run the `dv-connect` flow first.
- Authenticated user with **System Administrator** in the target environment.
- `python` available; `pip install azure-identity requests` if needed.
- The scripts in this skill import the workspace's `scripts/auth.py` (shared token cache).
  Copy this skill's `scripts/*.py` next to that `auth.py`, **or** run them from the
  workspace root so `from auth import get_token` resolves.

---

## Hard Rules — Read First

1. **Preflight before anything else.** Run `scripts/preflight_check.py`. If it reports
   `PUBLISH FAILED (statuscode 10)`, the environment has the platform bug — **do not run the
   lab on it.** Switch environments. Creating the column on a broken env wastes the student's
   time: the column will create fine but always return NULL.
2. **NULL is a publish problem, not a prompt problem.** If the column value stays NULL, the
   root cause is almost always the AI model stuck at **Draft (0/0)** because publish failed —
   not the prompt text or the trigger. Diagnose with `scripts/diagnose.py` before editing the
   prompt.
3. **The trigger must be a prompt-referenced column.** Native prompt columns only fire AI
   generation when a column that the prompt template *references* is updated. Updating an
   unrelated column sets status `2001` but never runs the AI. (Confirmed: updating
   `estimatedvalue`/`stepname` fires it; updating an unrelated column does not.)
4. **Don't churn create/delete/publish cycles on one env.** Repeated cycles are what put the
   Friday environment into the bad state. If a publish fails, switch environments rather than
   retrying in a loop.

---

## The Known Platform Bug (root cause)

Every `AIModelPublish` / `PublishAIConfiguration` call triggers a Microsoft-registered async
plugin, **`PostOperationPublishAsync`**, which on some environments crashes with a
`NullReferenceException` inside its own telemetry method **`LogTimeDurationMetric`**.

- Effect: the run configuration goes to **state 3 / statuscode 10 (PublishFailed)** and the
  model stays at **0/0 (Draft)**.
- The `SourceType=4` column still gets created, and `PromptColumnRuntimePlugin` still fires on
  updates — but because the model never reached **Published (statuscode 7 / 1-1)**, it emits
  **NULL**.
- Reproduces regardless of template, API version (9.0/9.2), pre-created vs. publish-managed
  configs, and bypass headers. The plugin step is Microsoft-registered and **cannot be
  disabled**.
- **It is environment-specific.** A fresh environment (or a different org) typically publishes
  fine in <15 seconds. The fix on a broken env is a Microsoft Support ticket; the practical
  fix for a lab is to use a healthy environment.

---

## Workflow

### Step 1 — Preflight (always, especially pre-class)

```bash
python scripts/preflight_check.py
```

- Creates a **throwaway** AI model via `AIModelPublish`, polls the publish status, then
  deletes it (no column, no schema change left behind).
- **`HEALTHY`** → `statuscode 7` reached. Safe to run the lab.
- **`BROKEN`** → `statuscode 10` (PublishFailed). The `PostOperationPublishAsync` bug is
  present. Do **not** use this environment for the lab — pick another.
- For a class, run this against **every** student environment ahead of time (loop over the
  env URLs) and only hand out environments that report HEALTHY.

### Step 2 — Create the column

```bash
python scripts/create_prompt_column.py
```

Defaults to a "Suggested Next Step" column on `opportunity`. It:
1. Builds a `GptDynamicPrompt-2` template filtered by `PromptColumnRecordId → opportunityid`.
2. Calls `AIModelPublish` and **polls for `statuscode 7`** (aborts on `10`).
3. Creates the `SourceType=4` string column and publishes the entity.
4. Verifies the column, then triggers a test by updating a prompt-referenced column and waits
   up to 90s for the AI value.

If Step 2 aborts at publish, **go back to Step 1's verdict** — the environment is broken.

### Step 3 — Diagnose a NULL value

```bash
python scripts/diagnose.py
```

Reports, for the column and a sample record:
- AI model `statuscode` (7 Published vs 10 PublishFailed vs other → Draft).
- The record's `<column>_promptcolumnstatus`: **2** = completed, **2001** = queued,
  **null** = never triggered.
- A clear verdict + next action (switch env / wait / update a referenced column).

---

## Status Code Cheat-Sheet

| Surface | Field | Value | Meaning |
|---|---|---|---|
| AI model / run config | `msdyn_aiconfigurations.statuscode` | `7` | Published — healthy |
| | | `10` | **PublishFailed — platform bug** |
| | | other / 0 | Still Draft / never published |
| Record | `<column>_promptcolumnstatus` | `2` | AI value generated (completed) |
| | | `2001` | Queued — will process (or referenced col not updated) |
| | | `null` | Never triggered |

---

## Troubleshooting

| Symptom | Cause | Fix |
|---|---|---|
| Column value always NULL; model `statuscode 10` | `PostOperationPublishAsync` NullRef bug | Switch environments. File MS Support ticket referencing `LogTimeDurationMetric` NullReferenceException. |
| Column created but value NULL; record status `2001` | Updated a **non-referenced** column | Update a column the prompt references (e.g. `estimatedvalue`, `stepname`). |
| `AIModelPublish` validation error on create | An empty `type=190690000` (draft/training) config without filter definitions | Delete the empty training config so only the draft with proper `filterVariable`/`filterAttribute` data definitions remains. |
| Value still NULL after 90s, status `2001` | First trigger after creation can lag | Update a different referenced column; wait another 60–90s. |
| Auth prompts for device code | Stale DV CLI token cache | Re-run `dataverse auth create`. |

---

## Files

- `scripts/preflight_check.py` — Non-destructive env health probe for the publish bug. **Run first.**
- `scripts/create_prompt_column.py` — Create + publish + verify + test the native prompt column.
- `scripts/diagnose.py` — Inspect model publish state and a record's prompt-column status.

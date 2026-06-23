# native-prompt-column skill

A GitHub Copilot CLI **skill** for creating, verifying, and troubleshooting a **native
Dataverse AI prompt column** (`SourceType=4`) via the `AIModelPublish` Web API.

## Why this exists

Some Dataverse environments carry a platform bug: the Microsoft-registered async plugin
`PostOperationPublishAsync` crashes with a `NullReferenceException` in its telemetry method
`LogTimeDurationMetric`. When that happens, the AI model never reaches **Published**
(`statuscode 7`) — it lands on **PublishFailed** (`statuscode 10`) and stays at Draft. The
prompt column still gets created, but it **always returns NULL**.

The most valuable piece here is **`scripts/preflight_check.py`**: a non-destructive probe that
reproduces only the publish path with a throwaway model, then cleans up. Run it against every
lab environment **before** class and only hand out environments that report `HEALTHY`.

## Install (per student machine)

Copy the `native-prompt-column` folder into the Copilot CLI skills directory:

- Windows: `%USERPROFILE%\.copilot\skills\native-prompt-column\`
- macOS/Linux: `~/.copilot/skills/native-prompt-column/`

The scripts import the workspace's `scripts/auth.py` (shared Dataverse token cache), so run
them from an initialized Dataverse workspace root, or copy them next to that `auth.py`.

## Usage

```bash
python scripts/preflight_check.py        # 0=HEALTHY, 2=BROKEN, 3=UNKNOWN  -> run FIRST
python scripts/create_prompt_column.py   # create + publish + verify + test the column
python scripts/diagnose.py               # explain a NULL value (publish state + record status)
```

See `SKILL.md` for the full workflow, status-code cheat-sheet, and troubleshooting table.

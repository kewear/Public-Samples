"""
diagnose.py — Explain WHY a native prompt column is returning NULL.

Checks two surfaces and prints a clear verdict + next action:
  1. The AI model's publish state (msdyn_aiconfigurations.statuscode):
       7  = Published (healthy)
       10 = PublishFailed (the PostOperationPublishAsync platform bug)
       other/0 = still Draft / never published
  2. A sample record's <column>_promptcolumnstatus:
       2    = AI value generated (completed)
       2001 = queued (or a non-referenced column was updated)
       null = never triggered

Edit TABLE / COLUMN / KEY below if you used non-default names.

Usage:
    python scripts/diagnose.py
"""
import os
import sys

sys.path.insert(0, os.path.dirname(__file__))
sys.path.insert(0, os.getcwd())
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

import requests
from auth import get_token, load_env

# ── Adjust if you used different names ──────────────────────────────────────
TABLE = "opportunity"           # entity set is TABLE + "s" (opportunities)
ENTITY_SET = "opportunities"
COLUMN = "new_suggestednextstep"
PRIMARY_KEY = "opportunityid"
STATE_FILTER = "statecode eq 0"  # open records
# ────────────────────────────────────────────────────────────────────────────


def headers(token):
    return {
        "Authorization": f"Bearer {token}",
        "OData-MaxVersion": "4.0",
        "OData-Version": "4.0",
        "Content-Type": "application/json",
        "Accept": "application/json",
    }


def main():
    load_env()
    url = os.environ.get("DATAVERSE_URL", "").rstrip("/")
    if not url:
        print("ERROR: DATAVERSE_URL not set.", flush=True)
        sys.exit(1)
    h = headers(get_token())

    print("=" * 60)
    print(f"DIAGNOSE prompt column '{COLUMN}' on '{TABLE}'")
    print(f"  Environment: {url}")
    print("=" * 60)

    # 1. Column exists + SourceType
    print("\n[1] Column metadata...")
    col = requests.get(
        f"{url}/api/data/v9.2/EntityDefinitions(LogicalName='{TABLE}')"
        f"/Attributes(LogicalName='{COLUMN}')?$select=LogicalName,SourceType,AttributeType",
        headers=h,
    )
    if col.status_code != 200:
        print(f"  Column not found ({col.status_code}). Create it first with create_prompt_column.py.")
        sys.exit(1)
    cj = col.json()
    print(f"  {cj['LogicalName']}  SourceType={cj.get('SourceType')}  Type={cj.get('AttributeType')}")
    if cj.get("SourceType") != 4:
        print("  WARNING: SourceType is not 4 — this is not a native prompt column.")

    # 2. AI model publish state — the usual NULL culprit
    print("\n[2] AI model publish state...")
    models = requests.get(
        f"{url}/api/data/v9.2/msdyn_aiconfigurations"
        f"?$select=msdyn_name,statuscode,statecode&$orderby=createdon desc&$top=5",
        headers=h,
    )
    published_seen = failed_seen = False
    if models.status_code == 200:
        for m in models.json().get("value", []):
            sc = m.get("statuscode")
            tag = {7: "PUBLISHED (healthy)", 10: "PUBLISH FAILED (platform bug)"}.get(sc, "draft/other")
            print(f"  {m.get('msdyn_name')!r:45}  statuscode={sc}  -> {tag}")
            if sc == 7:
                published_seen = True
            if sc == 10:
                failed_seen = True
    else:
        print(f"  Could not read msdyn_aiconfigurations: {models.status_code}")

    # 3. Sample record prompt-column status + value
    print("\n[3] Sample record status...")
    recs = requests.get(
        f"{url}/api/data/v9.2/{ENTITY_SET}"
        f"?$filter={STATE_FILTER}&$select={PRIMARY_KEY},name,{COLUMN},{COLUMN}_promptcolumnstatus"
        f"&$top=3&$orderby=modifiedon desc",
        headers=h,
    )
    has_value = False
    if recs.status_code == 200:
        for r in recs.json().get("value", []):
            val = r.get(COLUMN)
            status = r.get(f"{COLUMN}_promptcolumnstatus")
            stag = {2: "completed", 2001: "queued", None: "never triggered"}.get(status, str(status))
            preview = (val[:60] + "...") if val else "<null>"
            print(f"  {r.get('name')!r:35}  status={status} ({stag})  value={preview}")
            if val:
                has_value = True
    else:
        print(f"  Could not read records: {recs.status_code} {recs.text[:150]}")

    # Verdict
    print("\n" + "=" * 60)
    print("  VERDICT")
    if has_value:
        print("  Working — at least one record has an AI-generated value.")
    elif failed_seen and not published_seen:
        print("  BROKEN ENVIRONMENT: the AI model failed to publish (statuscode 10).")
        print("  This is the PostOperationPublishAsync NullReferenceException bug.")
        print("  -> Switch to a healthy environment (run preflight_check.py to confirm).")
    elif published_seen:
        print("  Model is published but no value yet.")
        print("  -> Update a PROMPT-REFERENCED column (e.g. estimatedvalue or stepname),")
        print("     then wait 60-90s. Updating unrelated columns sets 2001 but never runs AI.")
    else:
        print("  Model is not published (still Draft). Re-run create_prompt_column.py and")
        print("  confirm publish reaches statuscode 7; if it hits 10, the environment is broken.")
    print("=" * 60)


if __name__ == "__main__":
    main()

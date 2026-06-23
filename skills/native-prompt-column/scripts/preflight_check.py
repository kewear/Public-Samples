"""
preflight_check.py — Detect the PostOperationPublishAsync publish bug BEFORE running the lab.

Some Dataverse environments have a platform bug: every AIModelPublish /
PublishAIConfiguration call triggers a Microsoft-registered async plugin
(PostOperationPublishAsync) that crashes with a NullReferenceException in its own
telemetry method (LogTimeDurationMetric). The run config goes to statuscode 10
(PublishFailed) and the model stays at Draft (0/0). A SourceType=4 prompt column can
still be created, but it ALWAYS returns NULL because the model never reaches
Published (statuscode 7).

This script reproduces ONLY the publish path with a THROWAWAY model (no column, no
schema change), polls the publish status, then deletes the throwaway model so nothing
is left behind.

Exit codes:
  0  -> HEALTHY  (statuscode 7 reached) -> safe to run the lab
  2  -> BROKEN   (statuscode 10)        -> environment has the bug, DO NOT use for lab
  3  -> UNKNOWN  (timed out / unexpected) -> investigate before relying on it

Usage:
    python scripts/preflight_check.py
    # Override target env without editing .env:
    #   DATAVERSE_URL=https://other.crm.dynamics.com python scripts/preflight_check.py
"""
import os
import sys
import json
import uuid
import time

sys.path.insert(0, os.path.dirname(__file__))
sys.path.insert(0, os.getcwd())
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

import requests
from auth import get_token, load_env

# Same template the real lab uses (GptDynamicPrompt-2 prompt template).
PROMPT_TEMPLATE_ID = "0632735e-ce75-4348-888d-0c8efa537334"
POLL_ATTEMPTS = 12
POLL_INTERVAL = 5  # seconds


def headers(token):
    return {
        "Authorization": f"Bearer {token}",
        "OData-MaxVersion": "4.0",
        "OData-Version": "4.0",
        "Content-Type": "application/json",
        "Accept": "application/json",
    }


def minimal_custom_config():
    """A minimal but valid GptDynamicPrompt-2 config — enough to exercise publish."""
    return {
        "version": "GptDynamicPrompt-2",
        "prompt": [
            {"type": "literal", "text": "Preflight health probe. Reply with the word OK."},
            {"type": "inputVariable", "id": "PromptColumnRecordId"},
        ],
        "definitions": {
            "inputs": [
                {"id": "PromptColumnRecordId", "text": "PromptColumnRecordId",
                 "type": "text", "quickTestValue": ""}
            ],
            "formulas": [],
            "data": [],
            "output": {"formats": ["text"]},
        },
        "modelParameters": {"modelType": "gpt-41-mini", "gptParameters": {"temperature": 0.0}},
        "settings": {"recordRetrievalLimit": 1, "shouldPreserveRecordLinks": None, "runtime": None},
        "code": "",
    }


def main():
    load_env()
    url = os.environ.get("DATAVERSE_URL", "").rstrip("/")
    if not url:
        print("ERROR: DATAVERSE_URL not set (.env or environment).", flush=True)
        sys.exit(3)

    token = get_token()
    h = headers(token)
    model_id = str(uuid.uuid4())
    run_config_id = str(uuid.uuid4())

    print("=" * 60)
    print("Dataverse prompt-column PREFLIGHT")
    print(f"  Environment: {url}")
    print(f"  Probe model: {model_id}")
    print("=" * 60)

    payload = {
        "CustomConfiguration": json.dumps(minimal_custom_config()),
        "ModelId": model_id,
        "ModelName": "Preflight - DELETE ME",
        "RunConfigurationId": run_config_id,
        "TemplateId": PROMPT_TEMPLATE_ID,
        "RunConfiguration": "",
        "Source": json.dumps({
            "consumptionSource": "Api",
            "partnerSource": "PPE",
            "consumptionSourceVersion": "GptApiClient",
        }),
    }

    print("\n[1/3] Calling AIModelPublish (throwaway model)...")
    resp = requests.post(f"{url}/api/data/v9.0/AIModelPublish", headers=h, json=payload)
    if resp.status_code != 200:
        print(f"  AIModelPublish returned {resp.status_code}: {resp.text[:400]}")
        # A hard failure here is itself a red flag.
        cleanup(url, h, model_id, run_config_id)
        verdict("UNKNOWN", "AIModelPublish call did not return 200.")
        sys.exit(3)
    print("  Submitted. Polling publish status...")

    final_status = None
    print("\n[2/3] Polling msdyn_aiconfigurations.statuscode (7=Published, 10=Failed)...")
    for attempt in range(POLL_ATTEMPTS):
        time.sleep(POLL_INTERVAL)
        check = requests.get(
            f"{url}/api/data/v9.2/msdyn_aiconfigurations({run_config_id})?$select=statuscode,statecode",
            headers=h,
        )
        if check.status_code == 200:
            status = check.json().get("statuscode")
            elapsed = (attempt + 1) * POLL_INTERVAL
            print(f"  {elapsed:>3}s  statuscode={status}")
            if status == 7:
                final_status = 7
                break
            if status == 10:
                final_status = 10
                break
        else:
            print(f"  poll error {check.status_code}: {check.text[:150]}")

    print("\n[3/3] Cleaning up throwaway model...")
    cleanup(url, h, model_id, run_config_id)

    if final_status == 7:
        verdict("HEALTHY", "Publish reached statuscode 7. Safe to run the lab here.")
        sys.exit(0)
    if final_status == 10:
        verdict(
            "BROKEN",
            "Publish hit statuscode 10 (PublishFailed) — the PostOperationPublishAsync\n"
            "  NullReferenceException bug is present. DO NOT use this environment for the lab.\n"
            "  Use a different environment; file MS Support if you need this one fixed.",
        )
        sys.exit(2)
    verdict("UNKNOWN", "Publish never reached 7 or 10 within the timeout. Investigate before relying on it.")
    sys.exit(3)


def cleanup(url, h, model_id, run_config_id):
    """Best-effort delete of the throwaway run config + model. Never raises."""
    for entity, rid in (("msdyn_aiconfigurations", run_config_id), ("msdyn_aimodels", model_id)):
        try:
            d = requests.delete(f"{url}/api/data/v9.2/{entity}({rid})", headers=h)
            tag = "deleted" if d.status_code in (200, 204) else f"status {d.status_code}"
            print(f"  {entity}({rid[:8]}...): {tag}")
        except Exception as e:  # noqa: BLE001
            print(f"  {entity}({rid[:8]}...): cleanup error {e}")


def verdict(label, message):
    print("\n" + "=" * 60)
    print(f"  VERDICT: {label}")
    print(f"  {message}")
    print("=" * 60)


if __name__ == "__main__":
    main()

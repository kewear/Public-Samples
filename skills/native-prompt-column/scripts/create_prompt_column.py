"""
Create a native AI prompt column called "Suggested Next Step" on the Opportunity table.

Uses the AIModelPublish Web API action to create and publish the AI model and
configuration in one call, then creates a SourceType=4 column linked to the model.

The prompt column auto-generates AI recommendations whenever a prompt-referenced
column is updated on an Opportunity record (e.g. name, estimatedvalue, stepname).
"""
import os, sys, requests, json, uuid, time

sys.path.insert(0, os.path.join(os.path.dirname(__file__)))
sys.stdout.reconfigure(encoding='utf-8', errors='replace')
from auth import get_token, load_env

load_env()
url = os.environ['DATAVERSE_URL'].rstrip('/')
token = get_token()
headers = {
    'Authorization': f'Bearer {token}',
    'OData-MaxVersion': '4.0',
    'OData-Version': '4.0',
    'Content-Type': 'application/json',
    'Accept': 'application/json',
}

# ── Step 1: Create and publish the AI model via AIModelPublish ──────────────

PROMPT_TEMPLATE_ID = "0632735e-ce75-4348-888d-0c8efa537334"
model_id = str(uuid.uuid4())
run_config_id = str(uuid.uuid4())

# Build the GptDynamicPrompt-2 prompt template with Opportunity data references
custom_config = {
    "version": "GptDynamicPrompt-2",
    "prompt": [
        {"type": "literal", "text": "You are a sales advisor. Based on the following opportunity, suggest ONE specific follow-up action the seller should take next. Be concise (2-3 sentences). Vary your advice based on the sales stage and deal size.\n\nOpportunity: "},
        {"type": "data", "id": "opportunity.name", "text": "Opportunity.Topic"},
        {"type": "literal", "text": "\nAccount: "},
        {"type": "data", "id": "opportunity.customerid", "text": "Opportunity.Account"},
        {"type": "literal", "text": "\nEstimated Revenue: "},
        {"type": "data", "id": "opportunity.estimatedvalue", "text": "Opportunity.Est. Revenue"},
        {"type": "literal", "text": "\nSales Stage: "},
        {"type": "data", "id": "opportunity.stepname", "text": "Opportunity.Step Name"},
        {"type": "literal", "text": "\nRating: "},
        {"type": "data", "id": "opportunity.opportunityratingcode", "text": "Opportunity.Rating"},
        {"type": "literal", "text": "\nTarget Close: "},
        {"type": "data", "id": "opportunity.estimatedclosedate", "text": "Opportunity.Est. Close Date"},
        {"type": "literal", "text": "\n\nRecommended next step:"},
        {"type": "inputVariable", "id": "PromptColumnRecordId"}
    ],
    "definitions": {
        "inputs": [
            {"id": "PromptColumnRecordId", "text": "PromptColumnRecordId", "type": "text", "quickTestValue": ""}
        ],
        "formulas": [],
        "data": [
            {
                "id": "opportunity",
                "displayName": "Opportunity",
                "type": "dataverseTable",
                "filters": [
                    {
                        "filterType": "equal",
                        "attribute": "opportunityid",
                        "valueType": "inputVariable",
                        "value": "PromptColumnRecordId"
                    }
                ]
            }
        ],
        "output": {"formats": ["text"]}
    },
    "modelParameters": {
        "modelType": "gpt-41-mini",
        "gptParameters": {"temperature": 0.7}
    },
    "settings": {
        "recordRetrievalLimit": 30,
        "shouldPreserveRecordLinks": None,
        "runtime": None
    },
    "code": ""
}

payload = {
    "CustomConfiguration": json.dumps(custom_config),
    "ModelId": model_id,
    "ModelName": "Opportunity - Suggested Next Step",
    "RunConfigurationId": run_config_id,
    "TemplateId": PROMPT_TEMPLATE_ID,
    "RunConfiguration": "",
    "Source": json.dumps({
        "consumptionSource": "Api",
        "partnerSource": "PPE",
        "consumptionSourceVersion": "GptApiClient"
    })
}

print("Step 1: Creating AI model via AIModelPublish...")
print(f"  Model ID:     {model_id}")
print(f"  RunConfig ID: {run_config_id}")

resp = requests.post(f"{url}/api/data/v9.0/AIModelPublish", headers=headers, json=payload)

if resp.status_code != 200:
    print(f"  FAILED: {resp.status_code} - {resp.text[:500]}")
    sys.exit(1)

result = resp.json()
print(f"  Created: {result.get('msdyn_name')}")

# Poll until published (statuscode 7)
print("\n  Waiting for publish...")
for _ in range(12):
    time.sleep(5)
    check = requests.get(
        f"{url}/api/data/v9.2/msdyn_aiconfigurations({run_config_id})?$select=statuscode",
        headers=headers)
    if check.status_code == 200:
        status = check.json().get('statuscode')
        if status == 7:
            print("  Published successfully!")
            break
        elif status == 10:
            print("  Publish FAILED!")
            sys.exit(1)
else:
    print("  Timed out waiting for publish")
    sys.exit(1)

# ── Step 2: Create the SourceType=4 column ──────────────────────────────────

print("\nStep 2: Creating prompt column on Opportunity table...")

def label(text):
    return {"@odata.type": "Microsoft.Dynamics.CRM.Label",
            "LocalizedLabels": [{"@odata.type": "Microsoft.Dynamics.CRM.LocalizedLabel",
                                  "Label": text, "LanguageCode": 1033}]}

attribute = {
    "@odata.type": "Microsoft.Dynamics.CRM.StringAttributeMetadata",
    "SchemaName": "new_SuggestedNextStep",
    "DisplayName": label("Suggested Next Step"),
    "Description": label("AI-generated follow-up recommendation for the seller"),
    "RequiredLevel": {"Value": "None"},
    "MaxLength": 4000,
    "FormatName": {"Value": "Text"},
    "SourceType": 4,
    "FormulaDefinition": json.dumps({"ModelId": model_id, "FetchXML": "", "State": "Active"}),
}

col_resp = requests.post(
    f"{url}/api/data/v9.2/EntityDefinitions(LogicalName='opportunity')/Attributes",
    headers=headers, json=attribute)

if col_resp.status_code not in (200, 201, 204):
    print(f"  FAILED: {col_resp.status_code} - {col_resp.text[:300]}")
    sys.exit(1)

print("  Column created: new_suggestednextstep (SourceType=4)")

# Publish the entity
pub = requests.post(f"{url}/api/data/v9.2/PublishXml", headers=headers, json={
    "ParameterXml": "<importexportxml><entities><entity>opportunity</entity></entities></importexportxml>"
})
print(f"  Entity published: {pub.status_code}")

# ── Step 3: Verify and test ─────────────────────────────────────────────────

print("\nStep 3: Verifying column exists...")
time.sleep(3)
verify = requests.get(
    f"{url}/api/data/v9.2/EntityDefinitions(LogicalName='opportunity')/Attributes(LogicalName='new_suggestednextstep')"
    f"?$select=LogicalName,SourceType,AttributeType",
    headers=headers)
if verify.status_code == 200:
    col = verify.json()
    print(f"  OK: {col['LogicalName']} (SourceType={col.get('SourceType')}, Type={col['AttributeType']})")
else:
    print(f"  Column not found: {verify.status_code}")
    sys.exit(1)

# Trigger a test by updating stepname on one open opportunity
print("\nStep 4: Triggering test on one open opportunity...")
opp_resp = requests.get(
    f"{url}/api/data/v9.2/opportunities"
    f"?$filter=statecode eq 0"
    f"&$select=opportunityid,name,stepname"
    f"&$top=1&$orderby=estimatedvalue desc",
    headers=headers)
opp = opp_resp.json()['value'][0]
print(f"  Target: {opp['name']}")

# Update stepname (a prompt-referenced column) to trigger AI generation
patch = requests.patch(
    f"{url}/api/data/v9.2/opportunities({opp['opportunityid']})",
    headers={**headers, 'If-Match': '*'},
    json={"stepname": opp.get('stepname', '1-Qualify')})
print(f"  Updated stepname: {patch.status_code}")

# Wait for AI to generate
print("\n  Waiting up to 90s for AI generation...")
for wait in range(9):
    time.sleep(10)
    check = requests.get(
        f"{url}/api/data/v9.2/opportunities({opp['opportunityid']})"
        f"?$select=name,new_suggestednextstep,new_suggestednextstep_promptcolumnstatus",
        headers=headers)
    r = check.json()
    val = r.get('new_suggestednextstep')
    status = r.get('new_suggestednextstep_promptcolumnstatus')
    elapsed = (wait + 1) * 10
    if val:
        print(f"\n  AI generated value after {elapsed}s!")
        print(f"  Recommendation: {val}")
        break
    else:
        print(f"  {elapsed}s - status={status}, waiting...")
else:
    print("\n  Timed out. The prompt column may need a manual save in the UI to trigger.")
    print("  Status 2001 means queued - the AI will process it eventually.")

print("\nDone!")
print(f"  Model ID:  {model_id}")
print(f"  Config ID: {run_config_id}")
print(f"  Column:    new_suggestednextstep (SourceType=4)")

# Test Template Generator

`generate_templates.py` creates five wireless templates in a Meraki organization for comparator testing.

## Safety notes

- This script performs write operations in Meraki Dashboard.
- Use a lab/test organization only.

## Prerequisites

- `MK_CSM_KEY` with permissions to create/delete templates and update SSIDs
- Python dependencies installed from `requirements.txt`

## Usage

macOS/Linux:

```bash
export MK_CSM_KEY="your_meraki_api_key"
python generate_templates.py
```

Windows PowerShell:

```powershell
$env:MK_CSM_KEY="your_meraki_api_key"
python generate_templates.py
```

Options:

- `--force` automatically replaces matching existing test templates
- `--skip` automatically skips matching existing test templates

## Templates created

Prefix: `TEST-COMPARATOR-`

1. `01-BASELINE`
2. `02-IDENTICAL-CLONE`
3. `03-MINOR-DIFF`
4. `04-MAJOR-DIFF`
5. `05-STRUCT-DIFF`

## What each scenario validates

- Baseline vs clone: expected full match behavior
- Minor diff: small rule/value changes
- Major diff: auth/firewall behavior changes
- Structural diff: active-state mismatch and SSID naming divergence

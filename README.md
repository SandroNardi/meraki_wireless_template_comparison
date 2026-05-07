# README.md
# 📡 Meraki Template Comparator

A web-based tool to compare **Cisco Meraki wireless configuration templates** within an organization against a chosen *master* (baseline) template. It highlights differences across SSIDs, firewall rules, traffic shaping, and availability — with smart row-level diff highlighting and live progress streaming.

![Status](https://img.shields.io/badge/status-beta-orange)
![Python](https://img.shields.io/badge/python-3.8%2B-blue)
![License](https://img.shields.io/badge/license-MIT-green)

---

## ⚠️ Disclaimer

> **This project is provided "AS-IS", for educational and informational purposes only.**
> It is **NOT** an official Cisco / Meraki product, is **NOT** supported by Cisco, and is **NOT intended for production use**.
>
> Use at your **own risk**. The authors and contributors accept no liability for any damages, data loss, misconfiguration, outages, or other issues arising from the use of this software.
>
> Always review the code, validate behaviour in a lab environment, and follow your organization's change-management procedures before relying on any output from this tool.

---

## ✨ Features

- 🏢 **Organization & template selection** – pick an org and the wireless template to use as the baseline.
- 🔍 **Multi-template comparison** – compares the master template against all other wireless templates in the org.
- 📋 **Per-SSID analysis** for each template:
  - Active / Inactive status (match / no match)
  - Full SSID settings deep-diff
  - Layer-3 firewall rules (with row-level diff)
  - Layer-7 firewall rules (with row-level diff)
  - Per-SSID traffic shaping
  - SSID availability (per-AP tags)
- ⚡ **Live progress** via Server-Sent Events (SSE) — see exactly which template is being processed.
- 🎨 **Smart diff display**:
  - 🟢 Added rows / 🔴 Removed rows / 🟡 Modified rows
  - Orange-highlighted cells for changed fields
  - Toggle to show/hide unchanged rows
  - Raw JSON view available on demand
- 🎯 **Quick filters**:
  - Hide inactive SSIDs that match the master (default)
  - Show only differences
  - Hide MISSING IN OTHER rows
  - Free-text search
- 🎛️ **Ignored fields manager**:
  - Ignore noisy fields by JSON path pattern (for example `radiusServers[*].id`)
  - Persist ignored patterns server-side via `ignored_paths.json`
  - Export/import ignore-pattern presets
  - Re-run comparisons with active ignore patterns in one click
- 💾 **Export** results as CSV or JSON.
- 🧩 **Easy to extend** — fully documented code with a 5-step recipe to add new comparison categories.

---

## 📦 Requirements

- Python **3.8+**
- A Meraki Dashboard API key with read access to the target organization
- The Meraki API key set as the environment variable **`MK_CSM_KEY`**

### Python dependencies

```
Flask==3.0.0
meraki==1.45.0
```

Install them via:

```bash
pip install -r requirements.txt
```

---

## 🚀 Quick Start

### macOS / Linux

```bash
# 1. Set your Meraki API key
export MK_CSM_KEY="your_meraki_api_key_here"

# 2. (Optional) create a virtual environment
python -m venv .venv
source .venv/bin/activate

# 3. Install dependencies
pip install -r requirements.txt

# 4. Run the app
python app.py
```

### Windows (PowerShell)

```powershell
# 1. Set your Meraki API key for this terminal session
$env:MK_CSM_KEY="your_meraki_api_key_here"

# 2. (Optional) create a virtual environment
python -m venv .venv
.\.venv\Scripts\Activate.ps1

# 3. Install dependencies
pip install -r requirements.txt

# 4. Run the app
python app.py
```

Then open your browser at: **http://localhost:5000**

---

## ✅ Smoke Test & Common Errors

After starting the app:

1. Open **http://localhost:5000**
2. Confirm the organization dropdown loads (proves API key + access work)
3. Select an org and verify wireless templates appear
4. Run one comparison and confirm results table renders

Common errors:

- `MK_CSM_KEY environment variable not set`  
  Set the variable in your current shell before running `python app.py`.
- Empty org/template lists  
  Verify the API key has read access to the target organization and wireless templates.
- API/permission errors on some categories  
  Some endpoints depend on org/license features; unsupported sections are skipped by design.

---

## 🖥️ How to Use

1. **Select an Organization** from the dropdown.
2. **Select the Main Template** (baseline) — only wireless-capable templates are listed.
3. Click **▶ Run Comparison**. A progress bar will show real-time advancement.
4. Browse the **summary table**. Click any row to see its detailed differences in the bottom panel.
5. Use the **filter bar** to focus on what matters:
   - *Hide inactive SSIDs matching master* (ON by default)
   - *Only differences*
   - *Hide MISSING IN OTHER*
   - Free-text search
6. (Optional) Open **Ignored fields** and add patterns to suppress noisy diffs (IDs/timestamps/etc.).
7. Click **Re-run with ignores** after changing ignored patterns.
8. **Export** your results as CSV or JSON.

---

## 🚫 Ignored Fields (Path Patterns)

Ignored fields let you hide expected/non-actionable differences while keeping the rest of the comparison strict.

- Pattern examples:
  - `radiusServers[*].id` (ignore RADIUS server object IDs)
  - `radiusAccountingServers[*].id`
  - `**.id` (ignore any field named `id` at any depth)
- The ignore list is persisted in `ignored_paths.json` on the server.
- If `ignored_paths` is omitted from `/api/compare/start`, the persisted list is used automatically.
- The result payload includes `ignored_paths` so exports are traceable.

Detailed reference: `docs/ignored-fields.md`

---

## 🔌 Meraki API Endpoints Used

All calls are **read-only** (`GET` requests). The tool **does not modify** any Meraki configuration.

| Purpose | Meraki SDK Method / Local Route | Underlying Endpoint |
|---|---|---|
| List organizations | `dashboard.organizations.getOrganizations` | `GET /organizations` |
| List config templates in an org | `dashboard.organizations.getOrganizationConfigTemplates` | `GET /organizations/{organizationId}/configTemplates` |
| Get all SSIDs of a template/network | `dashboard.wireless.getNetworkWirelessSsids` | `GET /networks/{networkId}/wireless/ssids` |
| Get L3 firewall rules of an SSID | `dashboard.wireless.getNetworkWirelessSsidFirewallL3FirewallRules` | `GET /networks/{networkId}/wireless/ssids/{number}/firewall/l3FirewallRules` |
| Get L7 firewall rules of an SSID | `dashboard.wireless.getNetworkWirelessSsidFirewallL7FirewallRules` | `GET /networks/{networkId}/wireless/ssids/{number}/firewall/l7FirewallRules` |
| Get traffic shaping rules of an SSID | `dashboard.wireless.getNetworkWirelessSsidTrafficShapingRules` | `GET /networks/{networkId}/wireless/ssids/{number}/trafficShaping/rules` |
| Load persisted ignored patterns | `GET /api/ignored-paths` | Local Flask route |
| Save/replace ignored patterns | `PUT /api/ignored-paths` | Local Flask route |
| Clear ignored patterns | `DELETE /api/ignored-paths` | Local Flask route |

> 📚 Full Meraki API reference: <https://developer.cisco.com/meraki/api-v1/>

---

## 🗂️ Project Structure

```
meraki-template-comparator/
├── app.py                  # Flask backend
├── generate_templates.py   # Optional script to create lab templates
├── ignored_paths.json      # Persisted ignore patterns (runtime data)
├── templates/
│   └── index.html          # Frontend
├── docs/
│   ├── ignored-fields.md
│   └── test-template-generator.md
├── README.md               # Project documentation
├── LICENSE                 # MIT license
└── requirements.txt        # Python dependencies
```

---

## 🧩 Extending the Comparator

Both `app.py` and `templates/index.html` include a documented **5-step recipe** at the top to add a new comparison category (e.g., splash page settings, Bonjour forwarding, VPN, schedules…).

**Backend (`app.py`)**:
1. Add an API helper (`api_get_xxx`)
2. Add a new key to the report dict in `compare_ssid()`
3. Add the comparison logic
4. Update the CSV export header/row

**Frontend (`index.html`)**:
1. Add a column header in the summary table
2. Add a `<td>` cell in the row HTML
3. Add a new tab in the detail panel
4. Populate the tab inside `showDetail()`
5. Update `diffCount()` and the Overview table

Look for `// NOTE:` markers in the source code to find the exact extension points.

---

## 🛡️ Security Notes

- The Meraki API key is **never hard-coded** — it must be supplied via the `MK_CSM_KEY` environment variable.
- The application is intended for **local / internal use** only. There is **no authentication** layer; do not expose it directly to the internet.
- All API calls are **read-only**.
- Ignore-pattern persistence endpoints are also unauthenticated; run only in trusted/internal environments.

---

## 🐞 Known Limitations

- Only **wireless** templates are listed and compared.
- The **`passphrase`** field is generally redacted by the Meraki API (`****`) and so will appear as identical even if it differs.
- Some endpoints may return permission-denied or 404 depending on the org's licensing — those are handled gracefully (the related diff is simply skipped).
- The application stores the **last comparison result in memory** for export — restarting the server clears it.
- Ignore patterns are persisted server-side and shared by users of the same running instance.
- **No authentication** is implemented; intended for trusted environments.

---

## 📄 License

```
MIT License

Copyright (c) 2026 SandroN

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```

---

## 🙏 Acknowledgements

- [Cisco Meraki Dashboard API](https://developer.cisco.com/meraki/api-v1/)
- [Meraki Python SDK](https://github.com/meraki/dashboard-api-python)
- [Flask](https://flask.palletsprojects.com/)
- [Bootstrap 5](https://getbootstrap.com/)
- [Bootstrap Icons](https://icons.getbootstrap.com/)

---

## ⚡ Reminder

> 🚧 **This is an unofficial, community-style tool. Not for production use. Use at your own risk.** 🚧

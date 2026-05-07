"""
=========================================================================
 Meraki Test Templates Generator (Idempotent)
=========================================================================

 PURPOSE
 -------
 Creates 5 wireless configuration templates in a Meraki organization to
 test the Meraki Template Comparator under different scenarios.

 SSID NAMING
 -----------
 All templates use the SAME SSID names so the comparator can focus on
 configuration differences (auth, firewall, traffic shaping…) rather than
 trivial name mismatches:

   SSID 0 -> "Guest"
   SSID 1 -> "Corp"

 Only the STRUCTURAL-DIFF template (#5) intentionally renames SSID 1 to
 demonstrate name divergence detection.

 IDEMPOTENCY
 -----------
 The script is safe to re-run. If a template with the same name already
 exists, it will ask whether to:
   - SKIP   : leave existing template alone
   - REPLACE: delete and recreate it
   - ABORT  : stop the whole run

 You can also pass --force to auto-replace, or --skip to auto-skip.

 USAGE
 -----
   export MK_CSM_KEY="your_meraki_api_key"
  python generate_templates.py
  python generate_templates.py --force     # auto-replace
  python generate_templates.py --skip      # auto-skip existing

 DISCLAIMER
 ----------
 ⚠️  Creates resources in your Meraki organization.
 ⚠️  Use only in a TEST/LAB organization. Not for production.
=========================================================================
"""

import os
import sys
import random
import string
import time
import argparse
import meraki

# -------------------------------------------------------------------------
# SETUP
# -------------------------------------------------------------------------
api_key = os.getenv("MK_CSM_KEY")
if not api_key:
    print("ERROR: MK_CSM_KEY environment variable not set.")
    sys.exit(1)

dashboard = meraki.DashboardAPI(api_key, suppress_logging=True)

TEMPLATE_PREFIX = "TEST-COMPARATOR-"

# -------------------------------------------------------------------------
# SSID NAMES — kept identical across all templates (except STRUCTURAL-DIFF)
# -------------------------------------------------------------------------
SSID0_NAME = "Guest"
SSID1_NAME = "Corp"


# -------------------------------------------------------------------------
# CLI
# -------------------------------------------------------------------------
def parse_args():
    p = argparse.ArgumentParser(description="Generate test wireless templates in Meraki.")
    p.add_argument("--force", action="store_true",
                   help="Automatically delete & recreate existing test templates.")
    p.add_argument("--skip", action="store_true",
                   help="Automatically skip templates that already exist.")
    return p.parse_args()


# -------------------------------------------------------------------------
# HELPERS
# -------------------------------------------------------------------------
def random_ip():
    return f"10.{random.randint(0,255)}.{random.randint(0,255)}.{random.randint(1,254)}"


def random_secret(length=16):
    return ''.join(random.choices(string.ascii_letters + string.digits, k=length))


def random_psk(length=12):
    return ''.join(random.choices(string.ascii_letters + string.digits, k=length))


def select_organization():
    orgs = dashboard.organizations.getOrganizations()
    print("\n=== Available Organizations ===")
    for idx, o in enumerate(orgs):
        print(f"{idx + 1}. {o['name']} (ID: {o['id']})")
    while True:
        try:
            choice = int(input("\nSelect organization number: ")) - 1
            if 0 <= choice < len(orgs):
                return orgs[choice]
        except ValueError:
            pass
        print("Invalid selection, try again.")


def get_existing_templates(org_id):
    """Return all existing config templates as a name -> template dict."""
    return {t['name']: t for t in dashboard.organizations.getOrganizationConfigTemplates(org_id)}


def delete_template(org_id, tpl_id, name):
    print(f"  🗑  Deleting existing template '{name}'...")
    dashboard.organizations.deleteOrganizationConfigTemplate(org_id, tpl_id)
    time.sleep(2)


def create_template(org_id, name):
    print(f"  ➤ Creating template '{name}'...")
    return dashboard.organizations.createOrganizationConfigTemplate(
        organizationId=org_id,
        name=name,
        productTypes=["wireless"]
    )


def handle_existing(org_id, name, existing, args):
    """Decide what to do when a template with the same name already exists."""
    if name not in existing:
        return "create"

    print(f"\n  ⚠️  Template '{name}' already exists.")
    if args.force:
        return "replace"
    if args.skip:
        return "skip"

    while True:
        choice = input(
            "     Choose: [S]kip / [R]eplace / [A]bort all  → "
        ).strip().lower()
        if choice in ("s", "skip"):
            return "skip"
        if choice in ("r", "replace"):
            return "replace"
        if choice in ("a", "abort"):
            return "abort"


# -------------------------------------------------------------------------
# SSID configuration helpers
# -------------------------------------------------------------------------

def configure_ssid_psk(net_id, number, ssid_name, enabled=True, psk=None):
    return dashboard.wireless.updateNetworkWirelessSsid(
        networkId=net_id, number=number,
        name=ssid_name, enabled=enabled,
        authMode="psk", encryptionMode="wpa",
        wpaEncryptionMode="WPA2 only",
        psk=psk or random_psk(),
        ipAssignmentMode="NAT mode",
        minBitrate=11,
        bandSelection="Dual band operation"
    )


def configure_ssid_radius(net_id, number, ssid_name, radius_ip, secret, enabled=True):
    return dashboard.wireless.updateNetworkWirelessSsid(
        networkId=net_id, number=number,
        name=ssid_name, enabled=enabled,
        authMode="8021x-radius", encryptionMode="wpa",
        wpaEncryptionMode="WPA2 only",
        radiusServers=[{"host": radius_ip, "port": 1812, "secret": secret}],
        radiusAccountingEnabled=False,
        ipAssignmentMode="Bridge mode",
        minBitrate=12,
        bandSelection="5 GHz band only"
    )


def configure_ssid_open(net_id, number, ssid_name, enabled=True):
    return dashboard.wireless.updateNetworkWirelessSsid(
        networkId=net_id, number=number,
        name=ssid_name, enabled=enabled,
        authMode="open",
        ipAssignmentMode="NAT mode",
        minBitrate=11,
        bandSelection="Dual band operation"
    )


def set_l3_rules(net_id, number, rules, allow_lan=True):
    return dashboard.wireless.updateNetworkWirelessSsidFirewallL3FirewallRules(
        networkId=net_id, number=number,
        rules=rules, allowLanAccess=allow_lan
    )


def set_l7_rules(net_id, number, rules):
    return dashboard.wireless.updateNetworkWirelessSsidFirewallL7FirewallRules(
        networkId=net_id, number=number, rules=rules
    )


def set_traffic_shaping(net_id, number, enabled=True, default=False, rules=None):
    return dashboard.wireless.updateNetworkWirelessSsidTrafficShapingRules(
        networkId=net_id, number=number,
        trafficShapingEnabled=enabled,
        defaultRulesEnabled=default,
        rules=rules or []
    )


# -------------------------------------------------------------------------
# BASELINE values (shared by Templates 1 and 2 for an exact match)
# -------------------------------------------------------------------------
BASELINE_RADIUS_IP = random_ip()
BASELINE_RADIUS_SECRET = random_secret()
BASELINE_PSK = random_psk()

BASELINE_L3_RULES_SSID0 = [
    {"comment": "Block private 10/8", "policy": "deny",
     "protocol": "any", "destPort": "any", "destCidr": "10.0.0.0/8"},
    {"comment": "Allow DNS", "policy": "allow",
     "protocol": "udp", "destPort": "53", "destCidr": "any"}
]
BASELINE_L7_RULES_SSID0 = [
    {"policy": "deny", "type": "application", "value": {"id": "meraki:layer7/application/4"}}
]
BASELINE_TS_RULES_SSID0 = [{
    "definitions": [{"type": "application", "value": {"id": "meraki:layer7/application/2"}}],
    "perClientBandwidthLimits": {
        "settings": "custom",
        "bandwidthLimits": {"limitUp": 5000, "limitDown": 10000}
    },
    "dscpTagValue": None, "pcpTagValue": None
}]

BASELINE_L3_RULES_SSID1 = [
    {"comment": "Allow internal subnet", "policy": "allow",
     "protocol": "any", "destPort": "any", "destCidr": "192.168.0.0/16"}
]
BASELINE_L7_RULES_SSID1 = []
BASELINE_TS_RULES_SSID1 = [{
    "definitions": [{"type": "applicationCategory", "value": {"id": "meraki:layer7/category/1"}}],
    "perClientBandwidthLimits": {
        "settings": "custom",
        "bandwidthLimits": {"limitUp": 2000, "limitDown": 5000}
    },
    "dscpTagValue": None, "pcpTagValue": None
}]


# -------------------------------------------------------------------------
# TEMPLATE CONFIG FUNCTIONS
# -------------------------------------------------------------------------

def apply_baseline_config(net_id):
    """Template 1 & 2 - baseline configuration."""
    print(f"  ➤ Configuring SSIDs - BASELINE...")

    # SSID 0 = Guest (PSK)
    configure_ssid_psk(net_id, 0, SSID0_NAME, psk=BASELINE_PSK)
    set_l3_rules(net_id, 0, BASELINE_L3_RULES_SSID0, allow_lan=True)
    set_l7_rules(net_id, 0, BASELINE_L7_RULES_SSID0)
    set_traffic_shaping(net_id, 0, enabled=True, default=False, rules=BASELINE_TS_RULES_SSID0)

    # SSID 1 = Corp (8021x RADIUS)
    configure_ssid_radius(net_id, 1, SSID1_NAME,
                          radius_ip=BASELINE_RADIUS_IP, secret=BASELINE_RADIUS_SECRET)
    set_l3_rules(net_id, 1, BASELINE_L3_RULES_SSID1, allow_lan=False)
    set_l7_rules(net_id, 1, BASELINE_L7_RULES_SSID1)
    set_traffic_shaping(net_id, 1, enabled=True, default=False, rules=BASELINE_TS_RULES_SSID1)


def apply_minor_diff_config(net_id):
    """Template 3 - small differences (extra L3 rule, different bandwidth)."""
    print(f"  ➤ Configuring SSIDs - MINOR-DIFF...")

    # SSID 0 - same name, same auth, but extra L3 rule + different bandwidth
    configure_ssid_psk(net_id, 0, SSID0_NAME, psk=BASELINE_PSK)

    extra_rules = list(BASELINE_L3_RULES_SSID0) + [{
        "comment": "Block IoT subnet (extra)", "policy": "deny",
        "protocol": "any", "destPort": "any", "destCidr": "172.20.0.0/16"
    }]
    set_l3_rules(net_id, 0, extra_rules, allow_lan=True)
    set_l7_rules(net_id, 0, BASELINE_L7_RULES_SSID0)

    modified_ts = [{
        "definitions": [{"type": "application", "value": {"id": "meraki:layer7/application/2"}}],
        "perClientBandwidthLimits": {
            "settings": "custom",
            "bandwidthLimits": {"limitUp": 8000, "limitDown": 20000}  # different
        },
        "dscpTagValue": None, "pcpTagValue": None
    }]
    set_traffic_shaping(net_id, 0, enabled=True, default=False, rules=modified_ts)

    # SSID 1 - identical to baseline
    configure_ssid_radius(net_id, 1, SSID1_NAME,
                          radius_ip=BASELINE_RADIUS_IP, secret=BASELINE_RADIUS_SECRET)
    set_l3_rules(net_id, 1, BASELINE_L3_RULES_SSID1, allow_lan=False)
    set_l7_rules(net_id, 1, BASELINE_L7_RULES_SSID1)
    set_traffic_shaping(net_id, 1, enabled=True, default=False, rules=BASELINE_TS_RULES_SSID1)


def apply_major_diff_config(net_id):
    """Template 4 - major differences (auth modes swapped, no L7, new RADIUS IP)."""
    print(f"  ➤ Configuring SSIDs - MAJOR-DIFF...")

    # SSID 0 - same name "Guest" but auth changed PSK -> Open
    configure_ssid_open(net_id, 0, SSID0_NAME)
    set_l3_rules(net_id, 0, BASELINE_L3_RULES_SSID0, allow_lan=True)
    set_l7_rules(net_id, 0, [])  # removed L7 rules
    set_traffic_shaping(net_id, 0, enabled=True, default=False, rules=BASELINE_TS_RULES_SSID0)

    # SSID 1 - same name "Corp" but auth changed RADIUS -> PSK
    configure_ssid_psk(net_id, 1, SSID1_NAME, psk=random_psk())
    set_l3_rules(net_id, 1, BASELINE_L3_RULES_SSID1, allow_lan=False)
    set_l7_rules(net_id, 1, BASELINE_L7_RULES_SSID1)
    set_traffic_shaping(net_id, 1, enabled=True, default=False, rules=BASELINE_TS_RULES_SSID1)


def apply_structural_diff_config(net_id):
    """Template 5 - structural mismatch (SSID disabled / renamed)."""
    print(f"  ➤ Configuring SSIDs - STRUCTURAL-DIFF...")

    # SSID 0 - same name "Guest" but DISABLED (active mismatch vs baseline)
    configure_ssid_psk(net_id, 0, SSID0_NAME, psk=BASELINE_PSK, enabled=False)

    # SSID 1 - intentionally RENAMED (to demonstrate name detection)
    #          + new RADIUS IP + empty firewalls + traffic shaping disabled
    configure_ssid_radius(net_id, 1, "Corp-Renamed",
                          radius_ip=random_ip(), secret=random_secret())
    set_l3_rules(net_id, 1, [], allow_lan=True)
    set_l7_rules(net_id, 1, [])
    set_traffic_shaping(net_id, 1, enabled=False, default=True, rules=[])


# -------------------------------------------------------------------------
# MAIN
# -------------------------------------------------------------------------
def main():
    args = parse_args()

    print("=" * 70)
    print("  Meraki Test Templates Generator (Idempotent)")
    print("=" * 70)
    print("⚠️  This will CREATE 5 templates in your selected organization.")
    print("⚠️  Use a LAB / TEST organization only.\n")
    print(f"   SSID 0 will be named: '{SSID0_NAME}'")
    print(f"   SSID 1 will be named: '{SSID1_NAME}'")
    print("   (SSID 1 in the STRUCTURAL-DIFF template is renamed on purpose)\n")

    org = select_organization()
    print(f"\nSelected organization: {org['name']} ({org['id']})")

    confirm = input("\nProceed with creation/update of 5 test templates? (yes/no): ").strip().lower()
    if confirm not in ("yes", "y"):
        print("Aborted.")
        return

    # Plan: (full_template_name, configure_fn)
    plan = [
        (f"{TEMPLATE_PREFIX}01-BASELINE",        apply_baseline_config),
        (f"{TEMPLATE_PREFIX}02-IDENTICAL-CLONE", apply_baseline_config),
        (f"{TEMPLATE_PREFIX}03-MINOR-DIFF",      apply_minor_diff_config),
        (f"{TEMPLATE_PREFIX}04-MAJOR-DIFF",      apply_major_diff_config),
        (f"{TEMPLATE_PREFIX}05-STRUCT-DIFF",     apply_structural_diff_config),
    ]

    print("\n" + "=" * 70)
    print(f" Baseline RADIUS server: {BASELINE_RADIUS_IP}")
    print(f" Baseline PSK:           {BASELINE_PSK}")
    print("=" * 70)

    existing = get_existing_templates(org['id'])
    created, skipped, replaced, failed = [], [], [], []

    for tpl_name, configure_fn in plan:
        action = handle_existing(org['id'], tpl_name, existing, args)

        if action == "abort":
            print("\n❌ Aborting whole run as requested.")
            break

        if action == "skip":
            print(f"  ⏭  Skipping '{tpl_name}'.")
            skipped.append(tpl_name)
            continue

        try:
            if action == "replace":
                delete_template(org['id'], existing[tpl_name]['id'], tpl_name)
                replaced.append(tpl_name)

            tpl = create_template(org['id'], tpl_name)
            net_id = tpl['id']

            time.sleep(2)  # let backend provision the template skeleton

            configure_fn(net_id)
            created.append(tpl_name)
            print(f"  ✅ Done: {tpl_name}\n")
        except meraki.APIError as e:
            print(f"  ❌ Error on {tpl_name}: {e}\n")
            failed.append(tpl_name)

    # -------- Final summary --------
    print("=" * 70)
    print(" SUMMARY")
    print("=" * 70)
    print(f" Created/Updated : {len(created)}")
    for n in created: print(f"   ✅ {n}")
    if replaced:
        print(f" Replaced        : {len(replaced)}")
        for n in replaced: print(f"   ♻️  {n}")
    if skipped:
        print(f" Skipped         : {len(skipped)}")
        for n in skipped: print(f"   ⏭  {n}")
    if failed:
        print(f" Failed          : {len(failed)}")
        for n in failed: print(f"   ❌ {n}")
    print("=" * 70)
    print("\n💡 Run the comparator and pick one of these as the master.")
    print(f"🧹 Clean up: search the dashboard for the prefix '{TEMPLATE_PREFIX}'.")


if __name__ == "__main__":
    main()
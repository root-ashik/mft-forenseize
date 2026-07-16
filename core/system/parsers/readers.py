"""Pure text/JSON parsing helpers for :class:`AndroidSystemParser`.

Every function here takes raw ADB command output (already acquired to disk
by :class:`~core.acquisition.system_artifacts_collector.SystemArtifactsCollector`)
or a local file and returns plain dicts/values -- no SQL, no database
access, no framework dataclasses. :mod:`android_system_parser` is the only
module that turns these into :mod:`core.system.models` instances.

Every raw source here is something ``adb shell`` can read without root or
privilege escalation (``dumpsys``, ``getprop``, ``pm list packages``,
``df``) plus files already pulled onto disk by the existing acquisition
collectors (Downloads/Documents/Media). Nothing here parses credentials,
authentication tokens, or root-only artifacts.
"""

from __future__ import annotations

import mimetypes
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

# ---------------------------------------------------------------------------
# Applications + permissions (``dumpsys package packages``)
# ---------------------------------------------------------------------------

_PACKAGE_HEADER_RE = re.compile(r"^\s*Package\s+\[([\w\.\-]+)\]")
_VERSION_NAME_RE = re.compile(r"versionName=(\S+)")
_FIRST_INSTALL_RE = re.compile(r"firstInstallTime=([\d\-]+\s[\d:]+)")
_LAST_UPDATE_RE = re.compile(r"lastUpdateTime=([\d\-]+\s[\d:]+)")
_PERMISSION_LINE_RE = re.compile(r"^\s*(android\.permission\.[\w.]+|[\w.]+\.permission\.[\w.]+)(?::\s*granted=(true|false))?")


def parse_dumpsys_packages(text: str) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """Parse ``adb shell dumpsys package packages`` into (applications, permissions)."""
    applications: List[Dict[str, Any]] = []
    permissions: List[Dict[str, Any]] = []
    if not text:
        return applications, permissions

    lines = text.splitlines()
    current: Optional[Dict[str, Any]] = None
    in_permission_block = False

    def _flush() -> None:
        if current is not None:
            applications.append(current)

    for line in lines:
        header_match = _PACKAGE_HEADER_RE.match(line)
        if header_match:
            _flush()
            current = {
                "package_name": header_match.group(1),
                "app_label": None,
                "version_name": None,
                "install_time": None,
                "update_time": None,
            }
            in_permission_block = False
            continue
        if current is None:
            continue

        stripped = line.strip()
        if current.get("app_label") is None:
            for pattern in (
                re.compile(r"application-label(?:-loc)?='([^']+)'"),
                re.compile(r'application-label(?:-loc)?="([^"]+)"'),
                re.compile(r"application-label(?:-loc)?=([^\s,]+)"),
                re.compile(r"nonLocalizedLabel=([^\s,]+)"),
                re.compile(r"\blabel=([^\s,]+)"),
            ):
                label_match = pattern.search(line)
                if label_match:
                    label = label_match.group(1).strip()
                    if label and not label.startswith("0x"):
                        current["app_label"] = label
                        break

        if stripped.startswith(("requested permissions:", "runtime permissions:", "install permissions:", "User 0:")):
            in_permission_block = stripped.startswith(("requested permissions:", "runtime permissions:", "install permissions:"))
            continue
        if in_permission_block:
            perm_match = _PERMISSION_LINE_RE.match(line)
            if perm_match:
                granted = perm_match.group(2)
                permissions.append(
                    {
                        "package_name": current["package_name"],
                        "permission_name": perm_match.group(1),
                        "granted_flag": 1 if granted in (None, "true") else 0,
                    }
                )
                continue
            if stripped and not stripped[0].isalpha() and not stripped.startswith("android"):
                in_permission_block = False

        if current["version_name"] is None:
            version_match = _VERSION_NAME_RE.search(line)
            if version_match:
                current["version_name"] = version_match.group(1)
        if current["install_time"] is None:
            install_match = _FIRST_INSTALL_RE.search(line)
            if install_match:
                current["install_time"] = install_match.group(1)
        if current["update_time"] is None:
            update_match = _LAST_UPDATE_RE.search(line)
            if update_match:
                current["update_time"] = update_match.group(1)

    _flush()
    return applications, permissions


# ---------------------------------------------------------------------------
# Storage (``df``)
# ---------------------------------------------------------------------------


def parse_df_output(text: str) -> List[Dict[str, Any]]:
    """Parse ``adb shell df`` (toybox/busybox 1K-block table) into volume dicts."""
    volumes: List[Dict[str, Any]] = []
    if not text:
        return volumes
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped or stripped.lower().startswith("filesystem"):
            continue
        parts = stripped.split()
        if len(parts) < 6:
            continue
        filesystem, total_str, used_str, avail_str, use_pct, *mount_parts = parts
        mount_path = " ".join(mount_parts)
        try:
            total_bytes = int(total_str) * 1024
            free_bytes = int(avail_str) * 1024
        except ValueError:
            continue
        volumes.append(
            {
                "volume_label": filesystem,
                "mount_path": mount_path,
                "total_bytes": total_bytes,
                "free_bytes": free_bytes,
            }
        )
    return volumes


# ---------------------------------------------------------------------------
# Device properties (``getprop``)
# ---------------------------------------------------------------------------

_GETPROP_LINE_RE = re.compile(r"^\[([^\]]+)\]:\s*\[([^\]]*)\]")

#: Device-identity properties worth surfacing as ``DeviceInfo`` rows --
#: everything else in a raw ``getprop`` dump is acquired-but-not-parsed.
_DEVICE_PROPERTY_KEYS = {
    "ro.product.model": "model",
    "ro.product.manufacturer": "manufacturer",
    "ro.product.brand": "brand",
    "ro.product.board": "board",
    "ro.hardware": "hardware",
    "ro.build.version.release": "android_version",
    "ro.build.version.sdk": "sdk_version",
    "ro.build.fingerprint": "build_fingerprint",
    "ro.serialno": "serial_number",
    "ro.build.id": "build_id",
    "ro.build.date": "build_date",
}


def parse_getprop(text: str) -> Dict[str, str]:
    """Parse ``adb shell getprop`` output into a ``{property: value}`` dict."""
    properties: Dict[str, str] = {}
    if not text:
        return properties
    for line in text.splitlines():
        match = _GETPROP_LINE_RE.match(line.strip())
        if match:
            properties[match.group(1)] = match.group(2)
    return properties


def device_info_from_properties(properties: Dict[str, str]) -> List[Dict[str, Any]]:
    entries: List[Dict[str, Any]] = []
    for prop_key, info_key in _DEVICE_PROPERTY_KEYS.items():
        value = properties.get(prop_key)
        if value:
            entries.append({"info_key": info_key, "info_value": value})
    return entries


# ---------------------------------------------------------------------------
# SIM (``getprop`` gsm.* properties, non-root, no auth credentials)
# ---------------------------------------------------------------------------

#: Android multi-SIM devices report per-slot properties as a single
#: comma-separated ``getprop`` value (e.g. ``gsm.sim.state`` ->
#: ``"READY,ABSENT"`` for slot 0/slot 1); single-SIM devices simply report
#: one value. Splitting on ``,`` handles both without guessing a slot count.
def _split_slots(raw: Optional[str]) -> List[str]:
    if not raw:
        return []
    return [part.strip() for part in raw.split(",")]


def _value_for_slot(values: List[str], slot: int) -> Optional[str]:
    if slot < len(values) and values[slot]:
        return values[slot]
    if len(values) == 1 and values[0]:
        return values[0]
    return None


_ACTIVE_SIM_STATES = {"READY", "LOADED"}
_TRUE_STRINGS = {"true", "1", "yes"}


def parse_sim_properties(properties: Dict[str, str]) -> List[Dict[str, Any]]:
    """Build SIM metadata from ``getprop`` gsm.* properties (non-root).

    Supports single- and dual-SIM devices: Android exposes one entry per
    slot as a comma-separated ``getprop`` value, so ``"READY,ABSENT"``
    yields two :class:`~core.system.models.SimInfo` candidates (slot 0 and
    slot 1) instead of only ever reporting slot 0.

    ICCID is exposed by AOSP under the same property as the "SIM serial
    number" (there is no separate non-root ``getprop`` for it), so
    ``iccid`` mirrors ``sim_serial``. IMSI is normally hidden from
    ``getprop`` entirely on modern Android (it requires the
    ``READ_PHONE_STATE``/``READ_PRIVILEGED_PHONE_STATE`` API, not a shell
    property) -- it is only populated here if a device/OEM build happens
    to expose it as a property; it is never fabricated.
    """
    sim_states = _split_slots(properties.get("gsm.sim.state"))
    if not sim_states:
        return []
    carriers = _split_slots(properties.get("gsm.operator.alpha") or properties.get("gsm.sim.operator.alpha"))
    numerics = _split_slots(properties.get("gsm.sim.operator.numeric") or properties.get("gsm.operator.numeric"))
    countries = _split_slots(properties.get("gsm.sim.operator.iso-country") or properties.get("gsm.operator.iso-country"))
    serials = _split_slots(properties.get("gsm.sim.serial"))
    phone_numbers = _split_slots(properties.get("gsm.sim.phone-number"))
    imsis = _split_slots(properties.get("gsm.sim.imsi") or properties.get("persist.radio.imsi"))
    roaming_flags = _split_slots(properties.get("gsm.network.roaming") or properties.get("gsm.roaming"))

    results: List[Dict[str, Any]] = []
    for slot, sim_state in enumerate(sim_states):
        if not sim_state:
            continue
        numeric = _value_for_slot(numerics, slot)
        mcc = numeric[:3] if numeric and len(numeric) >= 3 else None
        mnc = numeric[3:] if numeric and len(numeric) > 3 else None
        serial = _value_for_slot(serials, slot)
        roaming_value = _value_for_slot(roaming_flags, slot)
        results.append(
            {
                "external_sim_id": f"sim-slot-{slot}",
                "carrier_name": _value_for_slot(carriers, slot),
                "sim_serial": serial,
                "iccid": serial,
                "imsi": _value_for_slot(imsis, slot),
                "phone_number": _value_for_slot(phone_numbers, slot),
                "sim_state": sim_state,
                "country": _value_for_slot(countries, slot),
                "mcc": mcc,
                "mnc": mnc,
                "slot": slot,
                "roaming_state": roaming_value.strip().lower() in _TRUE_STRINGS if roaming_value else None,
                "active_state": sim_state.strip().upper() in _ACTIVE_SIM_STATES,
            }
        )
    return results


# ---------------------------------------------------------------------------
# Wi-Fi (``dumpsys wifi``)
# ---------------------------------------------------------------------------

_WIFI_CONFIG_HEADER_RE = re.compile(r'SSID:\s*"?([^",]+)"?')
_WIFI_BSSID_RE = re.compile(r"\bBSSID:\s*([0-9a-fA-F:]{17})")
_WIFI_FREQ_RE = re.compile(r"\bFreq:\s*(\d+)")
_WIFI_LEVEL_RE = re.compile(r"\blevel[:=]\s*(-?\d+)")
_WIFI_SECURITY_RE = re.compile(r"KeyMgmt:\s*\[([^\]]*)\]")
_WIFI_PRIORITY_RE = re.compile(r"\bPRIORITY:\s*(\d+)", re.IGNORECASE)

#: "Current connection" fields only make sense for whichever network the
#: device is actually associated with right now -- they are read once from
#: the whole dump (not per scan-result/config line) and then attached only
#: to the network entry whose SSID matches ``mWifiInfo``'s SSID.
_WIFI_CURRENT_SSID_RE = re.compile(r"mWifiInfo.*?SSID:\s*\"?([^\",]+)\"?", re.IGNORECASE)
_WIFI_DEVICE_MAC_RE = re.compile(r"\bmac(?:[_ ]?address)?[:=]\s*([0-9a-fA-F:]{17})", re.IGNORECASE)
_WIFI_IP_ASSIGNMENT_RE = re.compile(r"IP assignment:\s*(\w+)", re.IGNORECASE)
_WIFI_LINK_ADDRESS_RE = re.compile(r"LinkAddresses:\s*\[\s*/?([\d.]+)(?:/\d+)?")
_WIFI_GATEWAY_RE = re.compile(r"Gateways:\s*\[\s*/?([\d.]+)")
_WIFI_DNS_RE = re.compile(r"DnsAddresses:\s*\[([^\]]*)\]")


def _parse_current_wifi_connection(text: str) -> Dict[str, Any]:
    """Best-effort snapshot of "whatever Wi-Fi network is connected right now".

    ``dumpsys wifi`` surfaces the live connection (SSID, IP config,
    gateway, DNS, device MAC) in an ``mWifiInfo``/``LinkProperties``-style
    block that is unrelated to the per-network "Configured networks"/"Scan
    results" lines this module otherwise parses line-by-line. Every field
    here is ``None`` when not present in the dump -- nothing is guessed.
    """
    connection: Dict[str, Any] = {
        "ssid": None,
        "ip_address": None,
        "gateway": None,
        "dns_servers": None,
        "mac_address": None,
        "ip_assignment": None,
    }
    if not text:
        return connection

    ssid_match = _WIFI_CURRENT_SSID_RE.search(text)
    if ssid_match:
        connection["ssid"] = ssid_match.group(1).strip() or None
    mac_match = _WIFI_DEVICE_MAC_RE.search(text)
    if mac_match:
        connection["mac_address"] = mac_match.group(1).upper()
    ip_match = _WIFI_LINK_ADDRESS_RE.search(text)
    if ip_match:
        connection["ip_address"] = ip_match.group(1)
    gateway_match = _WIFI_GATEWAY_RE.search(text)
    if gateway_match:
        connection["gateway"] = gateway_match.group(1)
    dns_match = _WIFI_DNS_RE.search(text)
    if dns_match:
        dns_servers = [entry.strip().lstrip("/") for entry in dns_match.group(1).split(",") if entry.strip()]
        connection["dns_servers"] = dns_servers or None
    assignment_match = _WIFI_IP_ASSIGNMENT_RE.search(text)
    if assignment_match:
        connection["ip_assignment"] = assignment_match.group(1).upper()
    return connection


def parse_wifi_dumpsys(text: str) -> List[Dict[str, Any]]:
    """Parse ``adb shell dumpsys wifi`` into Wi-Fi network dicts.

    ``dumpsys wifi`` output varies significantly across OEMs/Android
    versions, so this is intentionally line-oriented and best-effort: every
    field is only populated when actually present in the dump, never
    guessed or fabricated. Two sections are recognized: "Configured
    networks" (saved profiles -> ``configured=True``) and scan-result style
    blocks containing both ``SSID:`` and ``BSSID:`` (``configured=False``).
    Whichever network matches the dump's live ``mWifiInfo`` SSID is marked
    ``is_connected=True`` and carries the current IP/gateway/DNS/MAC
    snapshot (see :func:`_parse_current_wifi_connection`).
    """
    networks: List[Dict[str, Any]] = []
    if not text:
        return networks

    current_connection = _parse_current_wifi_connection(text)
    current_ssid = current_connection["ssid"]

    in_configured_section = False
    seen_keys = set()
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if line.lower().startswith("configured networks"):
            in_configured_section = True
            continue
        if line.lower().startswith(("scan results", "wifi is")):
            in_configured_section = False
        if "mwifiinfo" in line.lower() or "linkproperties" in line.lower():
            # Live-connection status/IP-config lines, not a configured-network
            # or scan-result row -- already folded into ``current_connection``.
            continue

        ssid_match = _WIFI_CONFIG_HEADER_RE.search(line)
        if not ssid_match or "ssid" not in line.lower():
            continue
        ssid = ssid_match.group(1).strip()
        if not ssid:
            continue
        bssid_match = _WIFI_BSSID_RE.search(line)
        bssid = bssid_match.group(1) if bssid_match else None
        freq_match = _WIFI_FREQ_RE.search(line)
        level_match = _WIFI_LEVEL_RE.search(line)
        security_match = _WIFI_SECURITY_RE.search(line)
        priority_match = _WIFI_PRIORITY_RE.search(line)
        hidden = "hidden" in line.lower() and "hiddenssid=true" in line.lower().replace(" ", "")

        dedup_key = (ssid, bssid)
        if dedup_key in seen_keys:
            continue
        seen_keys.add(dedup_key)

        is_connected = bool(current_ssid) and ssid == current_ssid
        networks.append(
            {
                "external_wifi_id": bssid or ssid,
                "ssid": ssid,
                "bssid": bssid,
                "security_type": security_match.group(1) if security_match else None,
                "hidden": hidden,
                "frequency_mhz": int(freq_match.group(1)) if freq_match else None,
                "signal_level_dbm": int(level_match.group(1)) if level_match else None,
                "priority": int(priority_match.group(1)) if priority_match else None,
                "configured": in_configured_section,
                "is_connected": is_connected,
                "ip_address": current_connection["ip_address"] if is_connected else None,
                "gateway": current_connection["gateway"] if is_connected else None,
                "dns_servers": current_connection["dns_servers"] if is_connected else None,
                "mac_address": current_connection["mac_address"] if is_connected else None,
                "ip_assignment": current_connection["ip_assignment"] if is_connected else None,
                "last_connected": None,
            }
        )
    return networks


# ---------------------------------------------------------------------------
# Bluetooth (``dumpsys bluetooth_manager``)
# ---------------------------------------------------------------------------

_BT_DEVICE_LINE_RE = re.compile(
    r"(?P<mac>(?:[0-9A-Fa-f]{2}:){5}[0-9A-Fa-f]{2})"
    r"(?:.*?\[ACL:\s*(?P<acl>CONNECTED|DISCONNECTED))?"
    r"(?:.*?\bname[:=]\s*(?P<name>[^,\]]+))?"
    r"(?:.*?\bbondState[:=]\s*(?P<bond>\w+))?"
    r"(?:.*?\bdeviceClass[:=]\s*(?P<devclass>0[xX][0-9a-fA-F]+|\d+))?",
    re.IGNORECASE,
)

#: Small, intentionally non-exhaustive OUI (first 3 octets of a MAC
#: address) -> vendor lookup for a best-effort "manufacturer" hint.
#: Real forensic tooling would consult the full IEEE OUI registry; this
#: table only covers a handful of common consumer-device vendors so a
#: manufacturer can still be surfaced without adding a large data file or
#: network dependency. Returns ``None`` (never a guess) for unknown OUIs.
_BT_OUI_VENDORS: Dict[str, str] = {
    "3C:5A:B4": "Google",
    "F4:F5:D8": "Google",
    "94:EB:2C": "Google",
    "AC:37:43": "Samsung",
    "8C:79:F5": "Samsung",
    "9C:B6:D0": "Samsung",
    "E8:50:8B": "Samsung",
    "F0:79:59": "Apple",
    "F4:0F:24": "Apple",
    "28:6A:BA": "Apple",
    "A4:B1:97": "Apple",
    "64:16:66": "Xiaomi",
    "34:CE:00": "Xiaomi",
    "8C:BE:BE": "Xiaomi",
    "00:1B:63": "Apple",
}


def bluetooth_manufacturer_from_mac(mac_address: Optional[str]) -> Optional[str]:
    """Best-effort vendor lookup from a MAC address's OUI prefix; ``None`` if unknown."""
    if not mac_address or len(mac_address) < 8:
        return None
    return _BT_OUI_VENDORS.get(mac_address.upper()[:8])


def parse_bluetooth_dumpsys(text: str) -> List[Dict[str, Any]]:
    """Parse ``adb shell dumpsys bluetooth_manager`` into paired/known device dicts.

    ``first_paired``/``connection_history`` are not reported by a single
    non-root ``dumpsys bluetooth_manager`` snapshot (that would require
    parsing device-side connection logs, which are not accessible without
    root) -- both fields are always present in the returned dict for a
    stable shape, but are only ever ``None``/``[]`` here rather than
    fabricated.
    """
    devices: List[Dict[str, Any]] = []
    if not text:
        return devices

    seen = set()
    for raw_line in text.splitlines():
        match = _BT_DEVICE_LINE_RE.search(raw_line)
        if not match:
            continue
        mac = match.group("mac").upper()
        if mac in seen:
            continue
        seen.add(mac)
        name = (match.group("name") or "").strip() or None
        bond_raw = (match.group("bond") or "").strip().upper()
        bond_state = "BONDED" if "BOND_BONDED" in bond_raw or bond_raw == "BONDED" else (bond_raw or "UNKNOWN")
        acl_raw = (match.group("acl") or "").strip().upper()
        devices.append(
            {
                "external_bluetooth_id": mac,
                "device_name": name,
                "device_address": mac,
                "bond_state": bond_state,
                "device_class": match.group("devclass"),
                "manufacturer": bluetooth_manufacturer_from_mac(mac),
                "is_connected": acl_raw == "CONNECTED",
                "first_paired": None,
                "connection_history": [],
                "last_connected": None,
            }
        )
    return devices


# ---------------------------------------------------------------------------
# Accounts (``dumpsys account``) -- metadata only, never tokens
# ---------------------------------------------------------------------------

_ACCOUNT_LINE_RE = re.compile(r"Account\s*\{name=(?P<name>[^,]+),\s*type=(?P<type>[^}]+)\}")

#: Known account-authenticator-type substrings -> the human-facing provider
#: name the spec asks accounts to be classified into. Checked in order, so
#: more specific substrings (e.g. Facebook Messenger's ``com.facebook.orca``
#: authenticator type) are matched before the generic ``facebook`` one.
_ACCOUNT_PROVIDER_PATTERNS: Tuple[Tuple[str, str], ...] = (
    # Telegram's actual Android package/account-authenticator type is
    # ``org.telegram.messenger`` -- it must be matched before the generic
    # "messenger" substring below or it would be misclassified.
    ("telegram", "Telegram"),
    ("orca", "Messenger"),
    ("messenger", "Messenger"),
    ("thoughtcrime", "Signal"),
    ("signal", "Signal"),
    ("whatsapp", "WhatsApp"),
    ("instagram", "Instagram"),
    ("facebook", "Facebook"),
    ("xiaomi", "Xiaomi"),
    ("miui", "Xiaomi"),
    ("samsung", "Samsung"),
    ("microsoft", "Microsoft"),
    ("live.com", "Microsoft"),
    ("google", "Google"),
)


def classify_account_provider(account_type: Optional[str]) -> Optional[str]:
    """Map an Android account-authenticator ``type`` to a known provider name.

    Returns ``None`` for any account type that does not match a known
    provider rather than guessing -- an unrecognized account is still
    stored (with its raw ``account_type``), just without a classified
    ``provider`` label.
    """
    if not account_type:
        return None
    lowered = account_type.lower()
    for needle, provider in _ACCOUNT_PROVIDER_PATTERNS:
        if needle in lowered:
            return provider
    return None


def parse_accounts_dumpsys(text: str) -> List[Dict[str, Any]]:
    """Parse ``adb shell dumpsys account`` into account metadata dicts.

    Only ``name``/``type`` (and, when present, whether sync is enabled) are
    captured -- ``dumpsys account`` never exposes auth tokens, so there is
    nothing to filter there, but this parser would ignore any such field
    even if a device-specific build added one. ``provider`` classifies the
    account type against the well-known providers this phase must support
    (Google/Samsung/Xiaomi/Microsoft/Facebook/Telegram/WhatsApp/Signal/
    Instagram/Messenger) -- see :func:`classify_account_provider`.
    """
    accounts: List[Dict[str, Any]] = []
    if not text:
        return accounts

    seen = set()
    sync_enabled_hint = "sync is enabled" if "sync is enabled" in text.lower() else None
    for match in _ACCOUNT_LINE_RE.finditer(text):
        name = match.group("name").strip()
        account_type = match.group("type").strip()
        key = (name, account_type)
        if key in seen:
            continue
        seen.add(key)
        accounts.append(
            {
                "external_account_id": f"{account_type}:{name}",
                "account_type": account_type,
                "account_name": name,
                "sync_enabled": 1 if sync_enabled_hint else None,
                "provider": classify_account_provider(account_type),
            }
        )
    return accounts


# ---------------------------------------------------------------------------
# Downloads / Recent Documents / Media -- from already-acquired evidence files
# ---------------------------------------------------------------------------


def iter_local_files(root: Path) -> List[Path]:
    if not root.exists():
        return []
    return sorted(path for path in root.rglob("*") if path.is_file())


def file_metadata(path: Path) -> Dict[str, Any]:
    """Best-effort local filesystem metadata for a pulled file.

    ``adb pull`` preserves the device-side modification time but not a true
    creation time (the host filesystem's own ctime/birthtime is simply
    "whenever this acquisition happened"), so ``created_time`` is set equal
    to ``modified_time`` here -- there is no lawfully-available, non-root
    way to recover the device's original creation timestamp from a pulled
    file alone.
    """
    from datetime import datetime

    stat_result = path.stat()
    modified = datetime.fromtimestamp(stat_result.st_mtime).strftime("%Y-%m-%d %H:%M:%S")
    return {
        "file_name": path.name,
        "file_path": str(path),
        "file_size": stat_result.st_size,
        "extension": path.suffix.lower().lstrip("."),
        "created_time": modified,
        "modified_time": modified,
    }


#: Filename suffixes browsers/download managers use for a download that is
#: still in progress or was interrupted before completion.
_INCOMPLETE_DOWNLOAD_SUFFIXES = (".crdownload", ".part", ".partial", ".tmp", ".download")


def download_completion_state(file_name: str) -> str:
    """Best-effort completion state from a filename alone: ``"completed"``/``"interrupted"``.

    Without access to the device's ``DownloadManager`` provider (root-only)
    there is no authoritative "was this download finished" flag; a file
    still carrying a browser/download-manager "in progress" suffix is the
    only lawfully-observable, non-root signal that it was interrupted.
    """
    lowered = (file_name or "").lower()
    if lowered.endswith(_INCOMPLETE_DOWNLOAD_SUFFIXES):
        return "interrupted"
    return "completed"


def guess_mime_type(file_name: str) -> Optional[str]:
    """MIME type guessed from a file's extension (stdlib ``mimetypes``, no content sniffing)."""
    mime_type, _ = mimetypes.guess_type(file_name or "")
    return mime_type


def image_resolution(path: Path) -> Optional[Tuple[int, int]]:
    """Best-effort image resolution via Pillow; returns ``None`` if unavailable."""
    try:
        from PIL import Image
    except ImportError:
        return None
    try:
        with Image.open(path) as image:
            return image.size
    except Exception:
        return None


def _convert_gps_coordinate(value: Any, ref: Any) -> Optional[float]:
    """Convert an EXIF ``((deg, 1), (min, 1), (sec, N))``-style GPS rational to signed decimal degrees."""
    if not value or not ref:
        return None
    try:
        degrees, minutes, seconds = (float(component) for component in value)
        decimal = degrees + minutes / 60.0 + seconds / 3600.0
    except (TypeError, ValueError, ZeroDivisionError):
        return None
    if str(ref).upper() in ("S", "W"):
        decimal = -decimal
    return decimal


def image_gps_coordinates(path: Path) -> Optional[Dict[str, float]]:
    """Best-effort EXIF GPS coordinates via Pillow; ``None`` if unavailable or absent.

    Only ever returns real EXIF-embedded coordinates -- never a guess. Most
    images (including anything without a GPS-capable camera/app) simply
    have no ``GPSInfo`` IFD, which is the normal, expected case.
    """
    try:
        from PIL import ExifTags, Image
    except ImportError:
        return None
    try:
        with Image.open(path) as image:
            exif = image.getexif()
            if not exif:
                return None
            gps_ifd = exif.get_ifd(ExifTags.IFD.GPSInfo) if hasattr(ExifTags, "IFD") else None
            if not gps_ifd:
                return None
            gps_tags = {ExifTags.GPSTAGS.get(tag_id, tag_id): value for tag_id, value in gps_ifd.items()}
            latitude = _convert_gps_coordinate(gps_tags.get("GPSLatitude"), gps_tags.get("GPSLatitudeRef"))
            longitude = _convert_gps_coordinate(gps_tags.get("GPSLongitude"), gps_tags.get("GPSLongitudeRef"))
            if latitude is None or longitude is None:
                return None
            return {"latitude": latitude, "longitude": longitude}
    except Exception:
        return None


def audio_video_technical_metadata(path: Path) -> Dict[str, Any]:
    """Best-effort duration/codec/bitrate for audio/video files via ``mutagen``.

    ``mutagen`` supports most common audio containers (MP3/M4A/OGG/FLAC/WAV)
    and MP4-family video containers, but not every video container (e.g.
    AVI/MKV) -- for anything it cannot open, this returns ``{}`` rather than
    guessing, matching :func:`image_resolution`'s "unavailable -> empty"
    convention.
    """
    try:
        import mutagen
    except ImportError:
        return {}
    try:
        handle = mutagen.File(path)
    except Exception:
        return {}
    if handle is None or getattr(handle, "info", None) is None:
        return {}
    info = handle.info
    metadata: Dict[str, Any] = {}
    duration = getattr(info, "length", None)
    if duration is not None:
        metadata["duration_seconds"] = round(float(duration), 3)
    codec = getattr(info, "codec", None) or path.suffix.lstrip(".").upper() or None
    if codec:
        metadata["codec"] = codec
    bitrate = getattr(info, "bitrate", None)
    if bitrate:
        metadata["bitrate"] = bitrate
    return metadata


def media_technical_metadata(path: Path, media_type: str) -> Dict[str, Any]:
    """Dispatch to the right best-effort technical-metadata extractor for ``media_type``.

    Used by :meth:`~core.system.parsers.android_system_parser.AndroidSystemParser._parse_media`
    so image/video/audio extraction logic lives in one pure, easily-tested
    place instead of inline in the parser.
    """
    if media_type == "image":
        metadata: Dict[str, Any] = {}
        size = image_resolution(path)
        if size:
            metadata["width"], metadata["height"] = size
        gps = image_gps_coordinates(path)
        if gps:
            metadata["gps"] = gps
        return metadata
    if media_type in ("video", "audio"):
        return audio_video_technical_metadata(path)
    return {}


def relative_to_device_root(evidence_root: str, file_path: Path) -> Optional[str]:
    """Mirror ``BaseCollector._append_evidence_index_entry``'s relative-path convention.

    ``evidence.path`` is stored relative to ``device_root`` (the parent of
    ``evidence_root``), so this is what :meth:`EvidenceRepository.find_by_case_and_path`
    needs to link a locally re-discovered file back to its evidence row.
    """
    device_root = Path(evidence_root).parent
    try:
        return file_path.resolve().relative_to(device_root.resolve()).as_posix()
    except ValueError:
        return None

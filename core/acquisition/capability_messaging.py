"""Messaging app capability evaluation for the wizard scan."""



from __future__ import annotations



import re

from typing import Any, Callable, Dict, List, Optional, Set



from core.acquisition.path_probe import PathProbeCache

from core.acquisition.shell_utils import FAILURE_SANDBOX_RESTRICTED, is_sandbox_path

from core.android.android_profile import AndroidProfile

from core.android.capability_matrix import evaluate_collector_support

from core.android.storage_profiles import StorageLayout





def package_version(run_adb: Callable[..., str], package_name: str, timeout: int) -> str:

    try:

        output = run_adb(["shell", "dumpsys", "package", package_name], timeout=timeout) or ""

        match = re.search(r"versionName=([^\s]+)", output)

        if match:

            return match.group(1).strip()

    except Exception:

        pass

    return "Unknown"





def evaluate_messaging_app(

    run_adb: Callable[..., str],

    *,

    app_key: str,

    package_module: Any,

    package: Any,

    installed_packages: Set[str],

    storage_root: str,

    android_profile: Optional[AndroidProfile],

    storage_layout: Optional[StorageLayout],

    timeout: int,

    path_probe: Optional[PathProbeCache] = None,

) -> Dict[str, Any]:

    """Return Installed, Package, Version, Capabilities, Restrictions, Parser Ready."""

    is_installed = package.package_name in installed_packages

    result: Dict[str, Any] = {

        "installed": is_installed,

        "package": package.package_name,

        "package_name": package.package_name,

        "display_name": package.display_name,

        "version": "Unknown",

        "capabilities": [],

        "restrictions": [],

        "parser_ready": False,

        "parser_ready_reason": None,

        "targets": {},

        "scan_deferred": False,

    }

    if not is_installed:

        result["parser_ready_reason"] = "app not installed"

        return result



    result["version"] = package_version(run_adb, package.package_name, timeout)

    stage_name = f"{app_key}_media"

    if android_profile is not None:

        support = evaluate_collector_support(android_profile, stage_name)

        if support.get("supported"):

            result["capabilities"].append("adb_pull")

        result["restrictions"].extend(list(support.get("restrictions") or []))



    if android_profile is not None and android_profile.scoped_storage:

        result["restrictions"].append("scoped_storage_active")

    if android_profile is not None and android_profile.root_state != "ROOTED":

        result["restrictions"].append("sandbox_chat_db_requires_backup_or_export")



    target_kwargs: Dict[str, Any] = {}

    if android_profile is not None and storage_layout is not None:

        target_kwargs = {"android_profile": android_profile, "storage_layout": storage_layout}



    accessible_paths: List[str] = []

    db_accessible = False

    media_accessible = False

    probed_paths: Set[str] = set()



    for target in package_module.artifact_targets(storage_root, package, **target_kwargs):

        target_entry = {

            "label": target.label,

            "available": False,

            "paths": [],

            "estimated_files": 0,

            "reason": None,

        }

        candidate_paths = list(target.remote_paths)

        if path_probe is not None:

            candidate_paths = path_probe.dedupe_paths(candidate_paths)



        for remote_path in candidate_paths:

            if remote_path in probed_paths:

                continue

            probed_paths.add(remote_path)



            probe = {

                "path": remote_path,

                "accessible": False,

                "reason_unavailable": None,

            }

            accessible = path_probe.exists(remote_path) if path_probe is not None else _path_exists(

                run_adb, remote_path, timeout

            )

            if accessible:

                probe["accessible"] = True

                accessible_paths.append(remote_path)

                target_entry["available"] = True

                if "database" in target.key.lower():

                    db_accessible = True

                if "media" in target.key.lower():

                    media_accessible = True

            elif is_sandbox_path(remote_path):

                probe["reason_unavailable"] = FAILURE_SANDBOX_RESTRICTED

            else:

                probe["reason_unavailable"] = "Missing"

            target_entry["paths"].append(probe)



        result["targets"][target.key] = target_entry



    if db_accessible:

        result["capabilities"].append("database_external")

        result["parser_ready"] = True

        result["parser_ready_reason"] = "database path accessible"

    elif media_accessible:

        result["capabilities"].append("media_external")

        result["parser_ready"] = True

        result["parser_ready_reason"] = "media path accessible"

    else:

        result["parser_ready"] = False

        result["parser_ready_reason"] = "no accessible parser paths"



    if not accessible_paths:

        result["restrictions"].append("no_accessible_artifact_paths")



    if (

        app_key == "whatsapp"

        and android_profile is not None

        and android_profile.root_state != "ROOTED"

    ):

        from core.messaging.whatsapp_non_root import (

            WHATSAPP_NON_ROOT_CHAT_STEPS,

            WHATSAPP_NON_ROOT_CHAT_SUMMARY,

        )



        result["non_root_chat_steps"] = list(WHATSAPP_NON_ROOT_CHAT_STEPS)

        if not db_accessible:

            if media_accessible:

                result["parser_ready_reason"] = (

                    "media accessible; chats need local backup or exported chat file (root not required)"

                )

            else:

                result["parser_ready_reason"] = WHATSAPP_NON_ROOT_CHAT_SUMMARY



    return result





def _path_exists(run_adb: Callable[..., str], path: str, timeout: int) -> bool:

    from core.acquisition.shell_utils import run_shell_path_exists



    return run_shell_path_exists(run_adb, path, timeout)





def build_messaging_capabilities(

    run_adb: Callable[..., str],

    *,

    installed_packages: Set[str],

    storage_root: str,

    android_profile: Optional[AndroidProfile],

    storage_layout: Optional[StorageLayout],

    timeout: int,

    modules: tuple,

    path_probe: Optional[PathProbeCache] = None,

    progress_callback: Optional[Callable[[str, str], None]] = None,

) -> Dict[str, Any]:

    """Evaluate messaging apps sequentially with live progress messages."""

    messaging: Dict[str, Any] = {}

    labels = {

        "whatsapp": "WhatsApp",

        "telegram": "Telegram",

        "signal": "Signal",

        "messenger": "Messenger",

        "instagram": "Instagram",

    }

    for app_key, package_module in modules:

        if progress_callback:

            progress_callback(app_key, f"Discovering {labels.get(app_key, app_key.title())}")

        packages_report: Dict[str, Any] = {}

        for package in package_module.iter_active_packages():

            packages_report[package.app_key] = evaluate_messaging_app(

                run_adb,

                app_key=app_key,

                package_module=package_module,

                package=package,

                installed_packages=installed_packages,

                storage_root=storage_root,

                android_profile=android_profile,

                storage_layout=storage_layout,

                timeout=timeout,

                path_probe=path_probe,

            )

        messaging[app_key] = {

            "installed": any(item.get("installed") for item in packages_report.values()),

            "packages": packages_report,

        }

    return messaging



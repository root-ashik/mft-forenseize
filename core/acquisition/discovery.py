"""Automatic storage discovery and the pre-acquisition artifact discovery pass."""



from __future__ import annotations



from typing import TYPE_CHECKING, Any, Callable, Dict, List, Optional



from core.acquisition.path_probe import PathProbeCache

from core.acquisition.scheduler import MESSAGING_STAGE_NAMES

from core.acquisition.shell_utils import (
    classify_adb_failure,
    discovery_find_limits,
    log_level_for_failure,
    run_shell_count_files,
)

from core.android.storage_profiles import dedupe_paths



if TYPE_CHECKING:

    from core.acquisition.base import BaseCollector, CollectorContext

    from core.android.android_profile import AndroidProfile

    from core.android.storage_profiles import StorageLayout



DEFAULT_STORAGE_CANDIDATES = ("/storage/emulated/0", "/sdcard", "/storage/self/primary")



MESSAGING_DISCOVERY_LABELS = {

    "whatsapp_media": "WhatsApp",

    "telegram_media": "Telegram",

    "signal_media": "Signal",

    "messenger_media": "Messenger",

    "instagram_media": "Instagram",

}





def discover_storage_root(

    run_adb: Callable[..., str],

    timeout: int = 30,

    *,

    android_profile: Optional["AndroidProfile"] = None,

    storage_layout: Optional["StorageLayout"] = None,

) -> str:

    """Resolve the device's primary external storage root."""

    if storage_layout is not None and storage_layout.primary_root:

        return storage_layout.primary_root



    if android_profile is not None:

        try:

            from core.android.compatibility_engine import CompatibilityEngine

            from core.android.manufacturer_profiles import resolve_manufacturer_profile



            manufacturer = resolve_manufacturer_profile(android_profile.manufacturer, android_profile.brand)

            layout = CompatibilityEngine(run_adb, timeout=timeout).discover_storage(android_profile)

            if layout.primary_root:

                return layout.primary_root

        except Exception:

            pass



    try:

        output = run_adb(["shell", "echo", "$EXTERNAL_STORAGE"], timeout=timeout)

        candidate = (output or "").strip()

        if candidate.startswith("/"):

            return candidate

    except Exception:

        pass



    for candidate in DEFAULT_STORAGE_CANDIDATES:

        try:

            from core.acquisition.shell_utils import shell_is_directory_command



            output = run_adb(["shell", shell_is_directory_command(candidate)], timeout=timeout)

            if (output or "").strip() == "OK":

                return candidate

        except Exception:

            continue



    return DEFAULT_STORAGE_CANDIDATES[0]





def _inventory_remote_root(ctx: "CollectorContext", root_path: str) -> tuple[int, int]:
    """Estimate file count and bytes for one root without caching full path lists."""
    probe = getattr(ctx, "path_probe", None)
    if probe is not None and not probe.exists(root_path):
        ctx.diagnostic("INFO", f"DISCOVERY SKIP missing: {root_path}")
        return 0, 0

    max_depth, _ = discovery_find_limits(root_path)
    ctx.diagnostic("INFO", f"DISCOVERY INVENTORY START timeout={ctx.discovery_timeout}s: {root_path}")
    file_count, failure_reason = run_shell_count_files(
        ctx.run_adb,
        root_path,
        ctx.discovery_timeout,
        max_depth=max_depth,
    )
    if failure_reason:
        level = log_level_for_failure(failure_reason)
        ctx.diagnostic(level, f"DISCOVERY COUNT FAILED: {root_path} :: {failure_reason}")
        file_count = 0

    estimated_size_bytes = _estimate_remote_size_bytes(ctx, root_path)
    ctx.diagnostic(
        "INFO",
        f"DISCOVERY INVENTORY END: {root_path} files={file_count} size={estimated_size_bytes}",
    )
    return file_count, estimated_size_bytes





def _estimate_remote_size_bytes(ctx: "CollectorContext", root_path: str) -> int:

    probe = getattr(ctx, "path_probe", None)

    if probe is not None:

        return probe.du_bytes(root_path)

    try:

        from core.acquisition.shell_utils import shell_du_command



        output = ctx.run_adb(["shell", shell_du_command(root_path)], timeout=ctx.discovery_timeout)

        first_token = (output or "").strip().split()[0]

        return int(first_token) * 1024

    except Exception as exc:

        reason = classify_adb_failure(exc, root_path)

        level = log_level_for_failure(reason)

        ctx.diagnostic(level, f"DISCOVERY SIZE ESTIMATE FAILED: {root_path} :: {reason}")

        return 0





def _dedupe_collector_roots(ctx: "CollectorContext", roots: List[str]) -> List[str]:

    probe = getattr(ctx, "path_probe", None)

    if probe is not None:

        return probe.dedupe_paths(roots)

    return dedupe_paths(roots)





def _filter_accessible_roots(ctx: "CollectorContext", roots: List[str]) -> List[str]:

    probe = getattr(ctx, "path_probe", None)

    if probe is None:

        return roots

    accessible: List[str] = []

    for root in roots:

        if probe.exists(root):

            accessible.append(root)

    return accessible





def run_discovery_pass(

    ctx: "CollectorContext",

    collectors: Dict[str, "BaseCollector"],

    stage_names: List[str],

    *,

    progress_callback: Optional[Callable[[str, str, float], None]] = None,

) -> Dict[str, Any]:

    """Enumerate remote files for every pull-based stage in ``stage_names``.



    Messaging collectors run sequentially so Telegram/Signal/Instagram discovery

    does not begin until the prior application's discovery phase completes.

    """

    summary: Dict[str, Any] = {}

    messaging_set = set(MESSAGING_STAGE_NAMES)

    non_messaging = [name for name in stage_names if name not in messaging_set]

    messaging_ordered = [name for name in MESSAGING_STAGE_NAMES if name in stage_names]

    ordered_stages = non_messaging + messaging_ordered

    total_stages = max(len(ordered_stages), 1)



    for index, stage_name in enumerate(ordered_stages):

        collector = collectors.get(stage_name)

        if collector is None:

            continue



        label = MESSAGING_DISCOVERY_LABELS.get(stage_name, collector.label)

        if stage_name in messaging_set:

            message = f"Discovering {label}"

        else:

            message = f"Discovering {collector.label}"



        if progress_callback:

            progress_callback(stage_name, message, index / total_stages)

        try:
            from core.acquisition.collector_trace import collector_trace

            collector_trace.touch_activity(message=message)
        except Exception:
            pass



        roots = _dedupe_collector_roots(ctx, list(collector.get_remote_roots()))

        roots = _filter_accessible_roots(ctx, roots)

        if not roots:

            continue



        file_count = 0
        estimated_size_bytes = 0
        root_total = max(len(roots), 1)

        for root_index, root in enumerate(roots):
            if progress_callback:
                stage_fraction = (index + ((root_index + 0.25) / root_total)) / total_stages
                root_label = root.rstrip("/").split("/")[-1] or root
                progress_callback(stage_name, f"{message}: {root_label}", stage_fraction)

            count_delta, size_delta = _inventory_remote_root(ctx, root)
            file_count += count_delta
            estimated_size_bytes += size_delta

            if progress_callback:
                stage_fraction = (index + ((root_index + 1) / root_total)) / total_stages
                progress_callback(stage_name, message, stage_fraction)



        summary[stage_name] = {

            "label": collector.label,

            "roots": list(roots),

            "file_count": file_count,

            "estimated_size_bytes": estimated_size_bytes,

        }

        ctx.diagnostic(

            "INFO",

            f"DISCOVERY SUMMARY: {collector.label} files={file_count} estimated_size={estimated_size_bytes}",

        )



        if progress_callback:

            progress_callback(stage_name, message, (index + 1) / total_stages)



    return summary



"""Full recursive storage discovery inventory (Phase 7.6)."""



from __future__ import annotations



from typing import TYPE_CHECKING, Any, Callable, Dict, List, Optional



from core.acquisition.path_probe import PathProbeCache

from core.acquisition.shell_utils import (

    FAILURE_MISSING,

    FAILURE_PERMISSION_DENIED,

    FAILURE_SANDBOX_RESTRICTED,

    classify_adb_failure,

    is_sandbox_path,

    run_shell_find_files,

    run_shell_path_exists,

)

from core.android.storage_profiles import dedupe_paths



if TYPE_CHECKING:

    from core.android.storage_profiles import StorageLayout



DEFAULT_DISCOVERY_PATHS: tuple = (

    "/storage/emulated/0",

    "/storage/emulated/0/DCIM",

    "/storage/emulated/0/Download",

    "/storage/emulated/0/Documents",

    "/storage/emulated/0/Music",

    "/storage/emulated/0/Pictures",

    "/storage/emulated/0/Movies",

    "/storage/emulated/0/Android/data",

    "/storage/emulated/0/Android/obb",

    "/data/data",

    "/data/media/0",

)





def discovery_paths_from_layout(storage_layout: "StorageLayout") -> List[str]:

    """Build probe paths from a dynamically discovered storage layout."""

    paths: List[str] = []

    folders = (

        "Download",

        "DCIM",

        "Pictures",

        "Movies",

        "Music",

        "Documents",

        "Recordings",

        "LOST.DIR",

        "Screenshots",

        "Android/media",

        "Android/data",

        "Android/obb",

        "Cache",

    )

    for root in storage_layout.unique_accessible_roots():

        root = root.rstrip("/")

        paths.append(root)

        for folder in folders:

            paths.append(f"{root}/{folder}")

    for volume in storage_layout.volumes:

        cleaned = volume.path.rstrip("/")

        if cleaned:

            paths.append(cleaned)

    for path in ("/data/data", "/data/media/0"):

        paths.append(path)

    return dedupe_paths(paths)





def _probe_path(

    run_adb: Callable[..., str],

    path: str,

    timeout: int,

    *,

    path_probe: Optional[PathProbeCache] = None,

) -> Dict[str, Any]:

    entry: Dict[str, Any] = {

        "path": path,

        "accessible": False,

        "estimated_files": 0,

        "estimated_bytes": 0,

        "reason_skipped": None,

    }



    if is_sandbox_path(path):

        entry["reason_skipped"] = FAILURE_SANDBOX_RESTRICTED

        if path_probe is not None:

            path_probe.exists(path)

        return entry



    if path_probe is not None:

        if not path_probe.exists(path):

            entry["reason_skipped"] = FAILURE_MISSING

            return entry

    elif not run_shell_path_exists(run_adb, path, timeout):

        entry["reason_skipped"] = FAILURE_MISSING

        return entry



    entry["accessible"] = True

    files, failure_reason = run_shell_find_files(run_adb, path, timeout)

    if failure_reason:

        entry["accessible"] = False

        entry["reason_skipped"] = failure_reason

        return entry



    entry["estimated_files"] = len(files)



    if entry["estimated_files"] == 0:

        entry["reason_skipped"] = "empty folder"



    if path_probe is not None:

        entry["estimated_bytes"] = path_probe.du_bytes(path)

    else:

        try:

            from core.acquisition.shell_utils import shell_du_command



            du_output = (run_adb(["shell", shell_du_command(path)], timeout=timeout) or "").strip()

            if du_output:

                entry["estimated_bytes"] = int(du_output.split()[0]) * 1024

        except Exception as exc:

            reason = classify_adb_failure(exc, path)

            if reason in {FAILURE_PERMISSION_DENIED, FAILURE_SANDBOX_RESTRICTED}:

                entry["accessible"] = False

                entry["reason_skipped"] = reason



    return entry





def build_discovery_inventory(

    run_adb: Callable[..., str],

    storage_root: str,

    *,

    timeout: int = 30,

    extra_paths: Optional[List[str]] = None,

    storage_layout: Optional["StorageLayout"] = None,

    progress_callback: Optional[Callable[[Dict[str, Any]], None]] = None,

    path_probe: Optional[PathProbeCache] = None,

) -> Dict[str, Any]:

    """Recursively probe known paths and return a discovery inventory payload."""

    if storage_layout is not None:

        paths = discovery_paths_from_layout(storage_layout)

    else:

        paths = list(DEFAULT_DISCOVERY_PATHS)

        if storage_root and storage_root not in paths:

            paths.insert(0, storage_root)

    if extra_paths:

        paths.extend(extra_paths)

    paths = dedupe_paths(paths)

    if path_probe is not None:

        paths = path_probe.dedupe_paths(paths)



    entries: List[Dict[str, Any]] = []

    total_files = 0

    total_bytes = 0

    for index, path in enumerate(paths, start=1):

        entry = _probe_path(run_adb, path, timeout, path_probe=path_probe)

        entries.append(entry)

        if entry.get("accessible"):

            total_files += int(entry.get("estimated_files") or 0)

            total_bytes += int(entry.get("estimated_bytes") or 0)

        if progress_callback:

            progress_callback(

                {

                    "paths_scanned": index,

                    "paths_total": len(paths),

                    "current_path": path,

                    "total_files": total_files,

                    "total_bytes": total_bytes,

                }

            )



    return {

        "storage_root": storage_root,

        "paths_scanned": len(paths),

        "total_estimated_files": total_files,

        "total_estimated_bytes": total_bytes,

        "entries": entries,

        "storage_layout": storage_layout.as_dict() if storage_layout is not None else None,

    }



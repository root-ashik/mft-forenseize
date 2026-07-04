import csv
import hashlib
import json
from pathlib import Path
from typing import Any, Dict, List, Optional


class HashingManager:
    def __init__(self, root_dir: Optional[str] = None):
        self.root_dir = Path(root_dir) if root_dir else Path(".")
        self.hashes_dir = self.root_dir / "hashes"
        self.hashes_dir.mkdir(parents=True, exist_ok=True)

    def _maybe_register_evidence(self, file_path: Path, result: Dict[str, Any], case_number: Optional[str] = None, device_uid: Optional[str] = None) -> None:
        if not case_number or not device_uid:
            return

        try:
            from core.evidence_manager import EvidenceManager

            EvidenceManager().register_file(
                case_number,
                device_uid,
                file_path,
                sha256=result.get("sha256"),
                md5=result.get("md5"),
                size=int(result.get("size", 0)),
            )
        except Exception:
            return

    def hash_file(
        self,
        file_path: str | Path,
        case_number: Optional[str] = None,
        device_uid: Optional[str] = None,
    ) -> Dict[str, str]:
        path = Path(file_path)
        if not path.exists():
            raise FileNotFoundError(f"File not found: {path}")

        sha256 = hashlib.sha256(path.read_bytes()).hexdigest()
        md5 = hashlib.md5(path.read_bytes()).hexdigest()
        result = {
            "path": str(path),
            "sha256": sha256,
            "md5": md5,
            "size": str(path.stat().st_size),
        }
        self._maybe_register_evidence(path, result, case_number=case_number, device_uid=device_uid)
        return result

    def hash_directory(
        self,
        directory: str | Path,
        case_number: Optional[str] = None,
        device_uid: Optional[str] = None,
    ) -> List[Dict[str, str]]:
        directory_path = Path(directory)
        if not directory_path.exists():
            raise FileNotFoundError(f"Directory not found: {directory_path}")

        results = []
        for file_path in sorted(directory_path.rglob("*")):
            if file_path.is_file():
                results.append(self.hash_file(file_path, case_number=case_number, device_uid=device_uid))
        return results

    def write_manifest(self, manifest_path: Optional[str | Path | List[Dict[str, str]]] = None, entries: Optional[List[Dict[str, str]]] = None) -> Dict[str, Any]:
        if isinstance(manifest_path, list):
            entries = manifest_path
            manifest_path = None

        target_path = Path(manifest_path) if manifest_path else self.hashes_dir / "manifest.json"
        target_path.parent.mkdir(parents=True, exist_ok=True)
        data = entries or []
        with target_path.open("w", encoding="utf-8") as handle:
            json.dump(data, handle, indent=2)

        csv_path = target_path.with_suffix(".csv")
        with csv_path.open("w", encoding="utf-8", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=["path", "sha256", "md5", "size"])
            writer.writeheader()
            writer.writerows(data)

        return {
            "manifest_json": str(target_path),
            "manifest_csv": str(csv_path),
            "entries": len(data),
        }

    def verify_file(self, file_path: str | Path, expected_sha256: Optional[str] = None, expected_md5: Optional[str] = None) -> Dict[str, Any]:
        hashes = self.hash_file(file_path)
        return {
            "path": hashes["path"],
            "sha256_match": expected_sha256 is None or hashes["sha256"] == expected_sha256,
            "md5_match": expected_md5 is None or hashes["md5"] == expected_md5,
            "sha256": hashes["sha256"],
            "md5": hashes["md5"],
        }


def hash_file(
    file_path: str | Path,
    root_dir: Optional[str] = None,
    case_number: Optional[str] = None,
    device_uid: Optional[str] = None,
) -> Dict[str, str]:
    return HashingManager(root_dir=root_dir).hash_file(file_path, case_number=case_number, device_uid=device_uid)


def hash_directory(
    directory: str | Path,
    root_dir: Optional[str] = None,
    case_number: Optional[str] = None,
    device_uid: Optional[str] = None,
) -> List[Dict[str, str]]:
    return HashingManager(root_dir=root_dir).hash_directory(directory, case_number=case_number, device_uid=device_uid)


def write_manifest(entries: List[Dict[str, str]], root_dir: Optional[str] = None) -> Dict[str, Any]:
    return HashingManager(root_dir=root_dir).write_manifest(entries=entries)


def verify_file(file_path: str | Path, expected_sha256: Optional[str] = None, expected_md5: Optional[str] = None) -> Dict[str, Any]:
    return HashingManager().verify_file(file_path, expected_sha256, expected_md5)

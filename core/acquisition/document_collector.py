"""Collects office/PDF/text documents from device storage."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List

from core.acquisition.base import BaseCollector


class DocumentCollector(BaseCollector):
    """Discovers and pulls document-type files from shared storage."""

    name = "documents"
    label = "Documents"
    EXTENSIONS = ["pdf", "doc", "docx", "xls", "xlsx", "ppt", "pptx", "txt"]

    def get_remote_roots(self) -> List[str]:
        return [self.ctx.storage_root]

    def collect(self) -> Dict[str, Any]:
        target_dir = self._ensure_dir(self.ctx.evidence_root / "documents")
        remote_root = self.ctx.storage_root
        try:
            files = self._list_remote_files(remote_root, self.EXTENSIONS)
            self.ctx.diagnostic("INFO", f"Documents: pull loop START files={len(files)}")
            for index, remote_path in enumerate(files, start=1):
                relative_path = Path(remote_path.replace(f"{remote_root}/", "", 1))
                local_path = target_dir / relative_path

                if self.ctx.resume_completed_paths:
                    category, subcategory = self._categorize_artifact(remote_path, Path(remote_path))
                    prospective_target = self.ctx.evidence_root / subcategory / Path(remote_path).name
                    try:
                        prospective_relative = prospective_target.relative_to(self.ctx.device_root).as_posix()
                    except ValueError:
                        prospective_relative = None
                    if prospective_relative and prospective_relative in self.ctx.resume_completed_paths:
                        self.ctx.diagnostic("INFO", f"RESUME SKIP (already acquired): {remote_path}")
                        if self.ctx.report_file_skipped is not None:
                            try:
                                self.ctx.report_file_skipped(remote_path)
                            except Exception:
                                pass
                        continue

                local_path.parent.mkdir(parents=True, exist_ok=True)
                self.ctx.diagnostic(
                    "INFO",
                    f"Documents: pull file START timeout={self.ctx.pull_timeout}s {index}/{len(files)} -> {remote_path}",
                )
                try:
                    self.ctx.run_adb(["pull", remote_path, str(local_path)], timeout=self.ctx.pull_timeout)
                except Exception as exc:
                    # Best-effort, matching BaseCollector._pull_remote_path: one
                    # bad file does not abandon the rest of the document scan.
                    self.ctx.diagnostic("ADB ERROR", f"Documents file failed: {remote_path} :: {exc}")
                    if self.ctx.report_file_failed is not None:
                        try:
                            self.ctx.report_file_failed(remote_path, str(exc))
                        except Exception:
                            pass
                    continue
                if local_path.exists():
                    category, subcategory = self._categorize_artifact(remote_path, local_path)
                    self._append_evidence_index_entry(local_path, category, subcategory, remote_path, source_path=remote_path)
                self.ctx.diagnostic(
                    "INFO",
                    f"Documents: pull file END timeout={self.ctx.pull_timeout}s {index}/{len(files)} -> {remote_path}",
                )
            self.ctx.diagnostic("INFO", f"Documents: pull loop END files={len(files)}")
            self.ctx.write_log("extract_documents", "success")
            self.ctx.log("SUCCESS", f"Documents saved to {target_dir}")
            return {"status": "success", "path": str(target_dir), "logs": [self.ctx.log("INFO", "Extracting documents")]}
        except Exception as exc:
            self.ctx.log("ERROR", f"Documents extraction failed: {exc}")
            return {
                "status": "error",
                "path": str(target_dir),
                "error": str(exc),
                "logs": [self.ctx.log("ERROR", f"Documents extraction failed: {exc}")],
            }

"""Helpers for ADB mock objects in acquisition tests."""

from __future__ import annotations

import re
from typing import Iterable, List, Optional, Set, Union


def _command_args(command: Union[str, List[str]]) -> List[str]:
    if isinstance(command, list):
        return [str(part) for part in command]
    return command.split()


def parse_shell_find_root(command: Union[str, List[str]]) -> Optional[str]:
    args = _command_args(command)
    if not args or args[0] != "shell":
        return None
    if len(args) >= 3 and args[1] == "find":
        return args[2]
    text = args[1] if len(args) == 2 else " ".join(args[1:])
    match = re.search(r"find '((?:\\'|[^'])*)'", text)
    if match:
        return match.group(1).replace("\\'", "'")
    return None


def is_shell_count_command(command: Union[str, List[str]]) -> bool:
    args = _command_args(command)
    if not args or args[0] != "shell":
        return False
    text = args[1] if len(args) == 2 else " ".join(args[1:])
    return "| wc -l" in text


def parse_shell_exists_path(command: Union[str, List[str]]) -> Optional[str]:
    args = _command_args(command)
    if not args or args[0] != "shell":
        return None
    text = args[1] if len(args) == 2 else " ".join(args[1:])
    match = re.search(r"\[ -e '((?:\\'|[^'])*)' \]", text)
    if match:
        return match.group(1).replace("\\'", "'")
    return None


def is_shell_du_command(command: Union[str, List[str]]) -> bool:
    args = _command_args(command)
    return bool(args and args[0] == "shell" and len(args) == 2 and args[1].startswith("du -sk"))


def path_exists_in_set(path: str, existing_paths: Iterable[str]) -> bool:
    """True when ``path`` or any descendant appears in ``existing_paths``."""
    normalized = (path or "").rstrip("/")
    if normalized in existing_paths:
        return True
    prefix = normalized + "/"
    return any(item.startswith(prefix) for item in existing_paths)


def find_files_under_root(root: str, accessible_paths: Iterable[str]) -> List[str]:
    normalized = (root or "").rstrip("/")
    return sorted(path for path in accessible_paths if path.startswith(normalized))


def respond_shell_exists(path: str, existing_paths: Set[str]) -> str:
    return "OK" if path_exists_in_set(path, existing_paths) else ""


def respond_shell_find(root: str, accessible_paths: Set[str]) -> str:
    return "\n".join(find_files_under_root(root, accessible_paths))

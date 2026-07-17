"""Mail parser exports."""

from core.mail.parsers.maildir_parser import parse_maildir
from core.mail.parsers.mbox_parser import parse_mbox_file
from core.mail.parsers.msg_parser import parse_msg_file
from core.mail.parsers.rfc822_parser import parse_eml_file, parse_rfc822_bytes

__all__ = [
    "parse_eml_file",
    "parse_rfc822_bytes",
    "parse_mbox_file",
    "parse_maildir",
    "parse_msg_file",
]

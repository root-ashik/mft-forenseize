"""Build participants from WhatsApp JIDs and group membership."""

from __future__ import annotations

from typing import List, Optional, Set

from core.chat_parser.models import RecoveryParticipant
from core.messaging.models import Participant
from core.messaging.parsers.whatsapp_db_reader import WhatsAppDatabaseReader, WhatsAppParticipantRow, jid_to_profile_id


class ParticipantBuilder:
    def build_from_jid(
        self,
        reader: WhatsAppDatabaseReader,
        jid: Optional[str],
        *,
        role: Optional[str] = None,
    ) -> Optional[RecoveryParticipant]:
        if not jid:
            return None
        profile = reader.profile_for_jid(jid)
        profile_id = jid_to_profile_id(jid) or jid
        push_name = profile.push_name if profile else None
        display = (profile.display_name if profile else None) or push_name or profile_id
        return RecoveryParticipant(
            jid=jid,
            display_name=display,
            phone=profile_id if profile_id.isdigit() else None,
            role=role,
            metadata={"push_name": push_name},
        )

    def build_framework_participant(
        self,
        reader: WhatsAppDatabaseReader,
        jid: Optional[str],
        *,
        role: Optional[str] = None,
        is_admin: bool = False,
    ) -> Participant:
        rec = self.build_from_jid(reader, jid, role=role or ("admin" if is_admin else "member"))
        profile_id = jid_to_profile_id(jid) or jid or "unknown"
        profile = reader.profile_for_jid(jid)
        return Participant(
            display_name=rec.display_name if rec else profile_id,
            phone=rec.phone if rec else None,
            username=rec.metadata.get("push_name") if rec else (profile.push_name if profile else None),
            profile_identifier=profile_id,
            metadata={"jid": jid, "role": role, "is_admin": is_admin},
        )

    def build_group_participants(
        self,
        reader: WhatsAppDatabaseReader,
        group_jid: str,
    ) -> tuple[List[RecoveryParticipant], List[Participant]]:
        recovery: List[RecoveryParticipant] = []
        framework: List[Participant] = []
        seen: Set[str] = set()
        for row in reader.iter_group_participants(group_jid):
            profile_id = jid_to_profile_id(row.participant_jid) or row.participant_jid
            if profile_id in seen:
                continue
            seen.add(profile_id)
            recovery.append(
                RecoveryParticipant(
                    jid=row.participant_jid,
                    display_name=row.display_name or row.push_name or profile_id,
                    phone=profile_id if profile_id.isdigit() else None,
                    role="admin" if row.is_admin else "member",
                    metadata={"join_time": row.join_time, "leave_time": row.leave_time},
                )
            )
            framework.append(
                self.build_framework_participant(
                    reader, row.participant_jid, is_admin=row.is_admin
                )
            )
        return recovery, framework

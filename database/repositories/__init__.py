"""Repository layer -- the only place raw SQL against the evidence database is allowed.

UI code and higher-level managers must go through these repositories
instead of holding a ``sqlite3`` connection directly, so the schema (and
the query logic against it) has exactly one implementation each.
"""

from database.repositories.acquisition_repository import AcquisitionRepository
from database.repositories.attachment_repository import AttachmentRepository
from database.repositories.bookmark_repository import BookmarkRepository
from database.repositories.conversation_repository import ConversationMemberRepository, ConversationRepository
from database.repositories.evidence_repository import EvidenceRepository
from database.repositories.message_call_repository import MessageCallRepository
from database.repositories.message_location_repository import MessageLocationRepository
from database.repositories.message_reaction_repository import MessageReactionRepository
from database.repositories.message_repository import MessageRepository
from database.repositories.messaging_search_repository import MessagingSearchFilters, MessagingSearchRepository
from database.repositories.migration_repository import EvidenceMigrationRepository
from database.repositories.note_repository import NoteRepository
from database.repositories.participant_repository import ParticipantRepository
from database.repositories.timeline_bookmark_repository import TimelineBookmarkRepository
from database.repositories.timeline_repository import TimelineRepository
from database.repositories.timeline_source_repository import TimelineSourceRepository

__all__ = [
    "AcquisitionRepository",
    "AttachmentRepository",
    "BookmarkRepository",
    "ConversationMemberRepository",
    "ConversationRepository",
    "EvidenceMigrationRepository",
    "EvidenceRepository",
    "MessageCallRepository",
    "MessageLocationRepository",
    "MessageReactionRepository",
    "MessageRepository",
    "MessagingSearchFilters",
    "MessagingSearchRepository",
    "MessagingAppRepository",
    "NoteRepository",
    "ParticipantRepository",
    "TimelineBookmarkRepository",
    "TimelineRepository",
    "TimelineSourceRepository",
]

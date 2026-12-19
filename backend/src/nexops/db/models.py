"""Import every model so ``Base.metadata`` is complete (used by Alembic and tests)."""

from nexops.ai_platform import models as ai_platform_models
from nexops.core import blobs as blob_models
from nexops.db.base import Base
from nexops.modules.audit.infrastructure import models as audit_models
from nexops.modules.identity.infrastructure import models as identity_models
from nexops.modules.knowledge.infrastructure import models as knowledge_models
from nexops.modules.notifications.infrastructure import models as notification_models
from nexops.modules.tickets.infrastructure import models as ticket_models
from nexops.services.workflow_automation import models as automation_models

__all__ = [
    "Base",
    "ai_platform_models",
    "audit_models",
    "automation_models",
    "blob_models",
    "identity_models",
    "knowledge_models",
    "notification_models",
    "ticket_models",
]

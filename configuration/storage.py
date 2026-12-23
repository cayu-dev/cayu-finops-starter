"""The application's stores: sessions, tasks and the settled steps of a task.

CAYU_DATABASE_URL selects PostgreSQL for deployments. Without it the stores use local SQLite at
data/cayu.db under the project root, whatever the working directory. The Cayu CLI reads
CAYU_DATABASE_URL first too, then [tool.cayu.session_store], so the app, `cayu session` and
`cayu serve` use the same database.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from cayu.sessions import SessionStore
from cayu.storage import ApplicationStores, configured_database_url, open_application_stores
from cayu.tasks import TaskStore

from configuration.settings import configured_public_authority_alias_codec

LOCAL_DATABASE_PATH = Path(__file__).resolve().parents[1] / "data" / "cayu.db"


@dataclass(frozen=True, slots=True)
class ProjectStores:
    session_store: SessionStore
    task_store: TaskStore
    # Stores built here and their shared connection pool; close() releases them.
    configured: ApplicationStores | None


def build_stores(*, session_store: SessionStore | None = None, task_store: TaskStore | None = None) -> ProjectStores:
    """Build the configured stores unless a caller injects test stores."""

    if session_store is not None and task_store is not None:
        return ProjectStores(session_store, task_store, configured=None)
    configured = open_application_stores(
        configured_database_url(),
        sqlite_path=LOCAL_DATABASE_PATH,
        tasks=task_store is None,
        public_authority_alias_codec=configured_public_authority_alias_codec(),
    )
    return ProjectStores(
        session_store=session_store if session_store is not None else configured.session_store,
        task_store=task_store if task_store is not None else configured.task_store,
        configured=configured,
    )

import logging
from collections.abc import Callable
from threading import Thread
from uuid import UUID

from kombu.exceptions import KombuError

from app.core.config import settings
from app.workers.tasks import execute_action_task, run_agent_task

logger = logging.getLogger(__name__)


def _run_in_background(service_fn: Callable[[str], None], task_id: str) -> None:
    """Run work locally without blocking the request that queued it."""
    Thread(
        target=service_fn,
        args=(task_id,),
        name=f"inline-{service_fn.__name__}-{task_id}",
        daemon=True,
    ).start()


def _dispatch(
    celery_task,
    service_fn: Callable[[str], None],
    task_id: UUID | str,
    label: str,
) -> None:
    task_id = str(task_id)
    if settings.celery_task_always_eager:
        service_fn(task_id)
        return
    try:
        celery_task.delay(task_id)
    except (KombuError, OSError):
        # A broker outage must not fail the request or strand the row in
        # `pending`. Fall back to an inline background thread so the demo keeps
        # working even when Redis/Celery is unavailable.
        logger.warning("%s broker unavailable; running inline: %s", label, task_id, exc_info=True)
        _run_in_background(service_fn, task_id)


def dispatch_agent_task(task_id: UUID | str) -> None:
    from app.services.agent import run_task_sync

    _dispatch(run_agent_task, run_task_sync, task_id, "Agent task")


def dispatch_execution(execution_id: UUID | str) -> None:
    from app.services.execution import execute_action_sync

    _dispatch(execute_action_task, execute_action_sync, execution_id, "Execution")

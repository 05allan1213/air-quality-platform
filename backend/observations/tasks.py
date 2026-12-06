from celery import shared_task
from celery.utils.log import get_task_logger

from .history import consume, expire_stages
from .research_disposition import cleanup_expired

logger = get_task_logger(__name__)


@shared_task(
    name="observations.import_history",
    acks_late=True,
    reject_on_worker_lost=True,
    ignore_result=True,
)
def process_history(attempt_id):
    try:
        state = consume(attempt_id)
    except Exception:
        raise RuntimeError("history_reconciliation_required") from None
    logger.info("history_end attempt=%s state=%s", attempt_id, state)


@shared_task(name="observations.expire_research", ignore_result=True)
def expire_research():
    cleanup_expired()


@shared_task(name="observations.expire_stages", ignore_result=True)
def expire_import_stages():
    expire_stages()

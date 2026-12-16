from celery import Celery

from app.config import Settings

celery_app = Celery('codetrail', broker=Settings().redis_url.get_secret_value(),
                    include=['app.workers.tasks'])
celery_app.conf.update(
    task_serializer='json', accept_content=['json'], task_ignore_result=True,
    task_default_queue='codetrail', worker_prefetch_multiplier=1,
    broker_connection_timeout=2, task_publish_retry=False,
    broker_transport_options={'visibility_timeout': 600, 'socket_connect_timeout': 2, 'socket_timeout': 2},
    task_acks_late=True, task_reject_on_worker_lost=True,
    task_acks_on_timeout=False, worker_cancel_long_running_tasks_on_connection_loss=True,
    task_soft_time_limit=150, task_time_limit=180,
)

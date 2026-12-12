from celery import shared_task

from .payouts import pay_pending


@shared_task(name='trivia.pay_rewards')
def pay_rewards():
    return pay_pending()

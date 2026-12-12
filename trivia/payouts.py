"""Sends airtime through Prime Airtime (ERC).

A reward is claimed before the provider is called, and anything uncertain (a timeout, an
unreadable reply) goes to "Check with provider" instead of being retried. That way a slow
network can never credit someone twice.
"""
import logging

import requests
from django.conf import settings

from .models import Campaign, Reward

log = logging.getLogger(__name__)
TIMEOUT = 30


class NotSent(Exception):
    """Nothing was sent; safe to try again later."""


class Rejected(Exception):
    """The provider refused this top-up."""


class Uncertain(Exception):
    """The top-up may or may not have gone through."""


def has_credentials():
    return bool(settings.ERC_USER and settings.ERC_PASS)


def _login(session):
    try:
        reply = session.post(
            settings.ERC_LOGIN_URL, json={'username': settings.ERC_USER, 'password': settings.ERC_PASS}, timeout=TIMEOUT)
        token = reply.json().get('token')
    except (requests.RequestException, ValueError, AttributeError) as error:
        raise NotSent('Could not log in to the provider (%s).' % type(error).__name__)
    if not token:
        raise NotSent('The provider refused the login (HTTP %s).' % reply.status_code)
    session.headers['Authorization'] = 'Bearer %s' % token


def _product_for(session, phone):
    """The old code always used MFIN-5-OR. Ask which product fits this line's network instead."""
    if settings.ERC_PRODUCT_ID:
        return settings.ERC_PRODUCT_ID
    try:
        reply = session.get(settings.ERC_TOPUP_INFO % {'msisdn': phone}, timeout=TIMEOUT)
        products = reply.json().get('products') or []
        open_range = [p for p in products if p.get('openRange')]
        return (open_range or products)[0]['product_id']
    except requests.RequestException as error:
        raise NotSent('Could not look up the network (%s).' % type(error).__name__)
    except (ValueError, AttributeError, IndexError, KeyError, TypeError):
        raise Rejected('The provider listed no airtime product for this number (HTTP %s).' % reply.status_code)


def send_airtime(phone, amount, sms_text):
    """Send airtime now. Returns the provider's reference."""
    with requests.Session() as session:
        _login(session)
        product = _product_for(session, phone)
        payload = {'product_id': product, 'denomination': amount, 'send_sms': True, 'sms_text': sms_text}
        try:
            reply = session.post(settings.ERC_TOPUP_URL % {'msisdn': phone}, data=payload, timeout=TIMEOUT)
        except requests.RequestException as error:
            raise Uncertain('No reply from the provider (%s).' % type(error).__name__)
        try:
            body = reply.json()
            status = int(body.get('status', reply.status_code))
        except (ValueError, AttributeError, TypeError):
            raise Uncertain('Unreadable reply from the provider (HTTP %s).' % reply.status_code)
        message = str(body.get('message', ''))[:300]
        if status == 201:
            return str(body.get('reference', ''))[:100]
        if 400 <= status < 500:
            raise Rejected(message or 'Refused with status %s.' % status)
        raise Uncertain(message or 'Unexpected status %s.' % status)


def pay(reward):
    """Pay one reward. Returns its new status, or None if someone else already took it."""
    S = Reward.Status
    if not Reward.objects.filter(pk=reward.pk, status=S.PENDING).update(status=S.SENDING):
        return None
    reward.refresh_from_db()
    try:
        reward.reference = send_airtime(
            reward.phone, reward.amount,
            'Congratulations! You earned N%s airtime on Free Airtime Trivia.' % format(reward.amount, ','))
        reward.status, reward.detail = S.PAID, ''
    except NotSent as error:
        reward.status, reward.detail = S.PENDING, str(error)
    except Rejected as error:
        reward.status, reward.detail = S.FAILED, str(error)
    except Exception as error:  # includes Uncertain: never retry something that may have been sent
        log.exception('Airtime reward %s needs checking', reward.pk)
        reward.status, reward.detail = S.REVIEW, str(error) or type(error).__name__
    reward.save()
    return reward.status


def pay_pending():
    if not Campaign.current().payouts_enabled or not has_credentials():
        return 'Payouts are off.'
    results = []
    for reward in Reward.objects.filter(status=Reward.Status.PENDING).order_by('created_at')[:50]:
        status = pay(reward)
        results.append(status)
        if status == Reward.Status.PENDING:  # provider unreachable: stop and wait for the next run
            break
    return 'Processed %d, sent %d.' % (len(results), results.count(Reward.Status.PAID))

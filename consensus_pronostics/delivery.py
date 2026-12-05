"""Validate archived Telegram timing at the precision provided by Telegram."""
from datetime import datetime
import math


def confirmed_timing(snapshot, notification):
    try:
        if notification.get('delivery') != 'SENT' or notification.get('snapshot_capture') != snapshot['captured_at']:
            return False
        captured = datetime.fromisoformat(snapshot['captured_at'])
        departure = datetime.fromisoformat(snapshot['race']['departure'])
        sent = datetime.fromisoformat(notification['sent_at'])
        if any(t.tzinfo is None for t in (captured, departure, sent)):
            return False
        # Telegram dates are integral seconds; never round the departure forward.
        earliest = math.floor(captured.timestamp())
        receipts = notification.get('receipts', [])
        return (captured < departure and earliest <= sent.timestamp() < departure.timestamp()
                and bool(receipts) and all(
                    type(r.get('message_id')) is int and r['message_id'] > 0
                    and type(r.get('date')) is int
                    and earliest <= r['date'] <= sent.timestamp()
                    and r['date'] < departure.timestamp() for r in receipts))
    except (KeyError, TypeError, ValueError, OverflowError):
        return False

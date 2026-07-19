"""Header/rule-based categorization.

Deterministic, fast, private (no message bodies, no external calls). The single
strongest signal for "bulk vs. a real person" is the presence of List-* headers,
which legitimate senders add and individuals do not.
"""
from __future__ import annotations

from typing import List

from .providers.base import MessageMeta

# Category constants (also the group keys the frontend renders).
PROMOTIONS = "Promotions"
NEWSLETTERS = "Newsletters"
SOCIAL = "Social"
FINANCE = "Finance & Receipts"
SHIPPING = "Shipping & Orders"
TRAVEL = "Travel"
NOTIFICATIONS = "Notifications"
PEOPLE = "People"
UNCATEGORIZED = "Uncategorized"

# Order matters: the frontend can render groups in this order.
CATEGORY_ORDER = [
    PROMOTIONS,
    NEWSLETTERS,
    SOCIAL,
    FINANCE,
    SHIPPING,
    TRAVEL,
    NOTIFICATIONS,
    PEOPLE,
    UNCATEGORIZED,
]

_SOCIAL_DOMAINS = (
    "facebookmail.com", "facebook.com", "linkedin.com", "twitter.com", "x.com",
    "instagram.com", "reddit.com", "pinterest.com", "tiktok.com", "nextdoor.com",
    "youtube.com", "meetup.com", "discord.com",
)
_FINANCE_DOMAINS = (
    "paypal.com", "intuit.com", "chase.com", "bankofamerica.com", "wellsfargo.com",
    "americanexpress.com", "citi.com", "capitalone.com", "venmo.com", "stripe.com",
    "square.com", "coinbase.com", "fidelity.com", "schwab.com", "vanguard.com",
)
_SHIPPING_DOMAINS = (
    "amazon.com", "ups.com", "fedex.com", "usps.com", "dhl.com", "shopify.com",
    "etsy.com", "ebay.com", "shipment-tracking",
)
_TRAVEL_DOMAINS = (
    "united.com", "delta.com", "aa.com", "southwest.com", "booking.com",
    "airbnb.com", "expedia.com", "hotels.com", "marriott.com", "hilton.com",
    "uber.com", "lyft.com", "tripit.com", "kayak.com",
)

_FINANCE_KW = ("invoice", "receipt", "statement", "payment", "transaction", "bill", "refund")
_SHIPPING_KW = ("shipped", "tracking", "delivered", "order confirmation", "your order", "out for delivery")
_TRAVEL_KW = ("itinerary", "boarding pass", "reservation", "check-in", "flight", "booking confirmation")
_PROMO_KW = ("sale", "% off", "deal", "coupon", "discount", "offer", "save", "shop now", "limited time")


def _domain(email: str) -> str:
    return email.split("@")[-1].lower() if "@" in email else ""


def _matches(text: str, needles) -> bool:
    return any(n in text for n in needles)


def categorize(m: MessageMeta) -> str:
    domain = _domain(m.from_email)
    subject = m.subject.lower()
    local = m.from_email.split("@")[0].lower() if "@" in m.from_email else ""
    has_list_unsub = "list-unsubscribe" in m.headers
    has_list_id = "list-id" in m.headers
    is_automated = (
        "auto-submitted" in m.headers
        or m.headers.get("precedence", "").lower() in ("bulk", "list", "auto_reply")
        or any(tok in local for tok in ("noreply", "no-reply", "donotreply", "notifications"))
    )
    bulk = has_list_unsub or has_list_id or is_automated

    # Domain-based buckets first (most specific).
    if _domain_in(domain, _SOCIAL_DOMAINS):
        return SOCIAL
    if _domain_in(domain, _FINANCE_DOMAINS) or _matches(subject, _FINANCE_KW):
        return FINANCE
    if _domain_in(domain, _SHIPPING_DOMAINS) or _matches(subject, _SHIPPING_KW):
        return SHIPPING
    if _domain_in(domain, _TRAVEL_DOMAINS) or _matches(subject, _TRAVEL_KW):
        return TRAVEL

    # Bulk mail: split promotions vs. newsletters.
    if bulk:
        if _matches(subject, _PROMO_KW):
            return PROMOTIONS
        if has_list_id and not has_list_unsub:
            return NEWSLETTERS
        if has_list_unsub:
            return NEWSLETTERS if not is_automated else NOTIFICATIONS
        return NOTIFICATIONS

    # No bulk signals, real-looking address -> from a person.
    if "@" in m.from_email:
        return PEOPLE
    return UNCATEGORIZED


def _domain_in(domain: str, candidates) -> bool:
    return any(domain == c or domain.endswith("." + c) or c in domain for c in candidates)


# Categories whose whole groups are safe to offer for bulk deletion.
DELETABLE_CATEGORIES = {PROMOTIONS, NEWSLETTERS, SOCIAL, NOTIFICATIONS}

# Categories that represent mail from real people (offered for archiving).
PEOPLE_CATEGORIES = {PEOPLE}


def summarize(messages: List[MessageMeta]) -> dict:
    """Categorize + aggregate by category and by sender within each category."""
    groups: dict = {}
    for m in messages:
        cat = categorize(m)
        g = groups.setdefault(cat, {"senders": {}})
        s = g["senders"].setdefault(
            m.sender_key,
            {"email": m.from_email, "name": m.from_name, "count": 0, "size_bytes": 0, "ids": []},
        )
        s["count"] += 1
        s["size_bytes"] += m.size_bytes
        s["ids"].append(m.id)
    return groups

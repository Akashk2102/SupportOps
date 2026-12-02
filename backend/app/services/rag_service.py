import re
from typing import Any

KNOWLEDGE_BASE: list[dict[str, Any]] = [
    {
        "title": "Duplicate Charge & Refund Policy",
        "category": "Billing & Refunds",
        "routing_team": "Billing",
        "keywords": {"duplicate", "charged", "twice", "refund", "billing", "card", "invoice", "payment", "overcharged"},
        "snippet": (
            "If a customer reports a duplicate charge, verify both transaction IDs in the billing ledger. "
            "Duplicate charges are eligible for an immediate full refund, which settles to the original "
            "payment method within 3 to 5 business days."
        ),
    },
    {
        "title": "Invoice VAT, Tax & PDF Download Guide",
        "category": "Billing & Refunds",
        "routing_team": "Billing",
        "keywords": {"invoice", "vat", "tax", "pdf", "receipt", "billing", "download", "statement"},
        "snippet": (
            "Customers can download itemized PDF invoices from Billing > History. Tax/VAT rates are "
            "applied based on the workspace billing address and validated Tax ID on file."
        ),
    },
    {
        "title": "SSO / SAML Login & 500 Callback Troubleshooting",
        "category": "Security & Auth",
        "routing_team": "Security",
        "keywords": {"sso", "saml", "login", "2fa", "mfa", "authenticator", "token", "password", "reset", "500", "auth"},
        "snippet": (
            "SAML 500 callback errors typically indicate an expired IdP X.509 certificate or mismatched ACS URL. "
            "For expired password reset links or 2FA token rejections, verify system clock sync and issue a fresh token."
        ),
    },
    {
        "title": "API Webhook Timeouts & 504 Gateway Errors",
        "category": "Technical Support",
        "routing_team": "Technical",
        "keywords": {"webhook", "api", "timeout", "504", "502", "500", "export", "csv", "database", "latency", "down", "outage"},
        "snippet": (
            "Webhook deliveries enforce a 5-second connection and read timeout with 3 exponential retries. "
            "For 504 timeouts on large CSV exports, recommend asynchronous batch export or date-range filtering."
        ),
    },
    {
        "title": "Workspace Roles, Seat Upgrades & Invitations",
        "category": "Account Management",
        "routing_team": "General Support",
        "keywords": {"seat", "invite", "role", "permission", "account", "member", "team", "upgrade", "workspace"},
        "snippet": (
            "Workspace administrators can invite members and adjust roles under Settings > Team. "
            "Pending invitations expire after 7 days and can be resent directly from the team table."
        ),
    },
]

_STOPWORDS = {"the", "and", "for", "with", "that", "this", "from", "have", "are", "was", "not", "can", "my", "our"}


def _tokenize(text: str) -> set[str]:
    tokens = re.findall(r"[a-z0-9]+", text.lower())
    return {t for t in tokens if len(t) > 1 and t not in _STOPWORDS}


def retrieve_relevant_articles(query: str, top_k: int = 3) -> list[dict[str, Any]]:
    """Retrieve the top-k relevant support KB articles using keyword & content overlap scoring."""
    query_tokens = _tokenize(query)
    if not query_tokens:
        return []

    scored: list[tuple[float, dict[str, Any]]] = []
    for article in KNOWLEDGE_BASE:
        kw_hits = len(query_tokens & article["keywords"])
        body_tokens = _tokenize(f"{article['title']} {article['snippet']}")
        body_hits = len(query_tokens & body_tokens)

        raw_score = (kw_hits * 2.0) + (body_hits * 0.5)
        if raw_score > 0:
            normalized_score = round(min(0.99, raw_score / max(3.0, len(query_tokens) * 0.8)), 2)
            scored.append(
                (
                    normalized_score,
                    {
                        "title": article["title"],
                        "category": article["category"],
                        "routing_team": article["routing_team"],
                        "snippet": article["snippet"],
                        "score": normalized_score,
                    },
                )
            )

    scored.sort(key=lambda pair: pair[0], reverse=True)
    return [item for _, item in scored[:top_k]]

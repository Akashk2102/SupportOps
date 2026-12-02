import json
import logging
import re
from typing import Any
import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.config import settings
from app.models.ai_suggestion import TicketAISuggestion
from app.models.category import Category
from app.models.enums import SuggestionStatus, TicketPriority, UserRole
from app.models.message import TicketMessage
from app.models.ticket import Ticket
from app.models.user import User
from app.schemas.ai import AIAnalysisResult
from app.services.rag_service import retrieve_relevant_articles

logger = logging.getLogger("supportops.ai")


def _strip_json_fences(raw_text: str) -> str:
    """Strip markdown code fences if an LLM wraps JSON in ```json ... ```."""
    cleaned = raw_text.strip()
    fence_match = re.match(r"^```(?:json)?\s*(.*?)\s*```$", cleaned, flags=re.DOTALL | re.IGNORECASE)
    if fence_match:
        return fence_match.group(1).strip()
    return cleaned


def _build_triage_prompt(
    ticket: Ticket,
    categories: list[Category],
    messages: list[TicketMessage],
    kb_articles: list[dict[str, Any]],
) -> str:
    cat_list = ", ".join(f"{c.name} (team: {c.default_routing_team})" for c in categories) or (
        "Billing & Refunds, Security & Auth, Technical Support, Account Management"
    )
    history_lines = [
        f"- [{'INTERNAL' if m.is_internal else 'PUBLIC'}] {m.body}" for m in messages[-6:]
    ]
    kb_lines = [f"- {a['title']}: {a['snippet']}" for a in kb_articles]

    return (
        "You are an expert customer support triage assistant. Analyze the ticket and return ONLY valid JSON "
        "matching this exact schema:\n"
        '{"predicted_category": str, "predicted_priority": "LOW|MEDIUM|HIGH|URGENT", '
        '"confidence_score": float (0.0-1.0), "summary": str, "suggested_routing": str, '
        '"suggested_response": str}\n\n'
        f"Available categories: {cat_list}\n"
        f"Ticket Number: {ticket.ticket_number}\n"
        f"Title: {ticket.title}\n"
        f"Description: {ticket.description}\n"
        f"Recent messages:\n{chr(10).join(history_lines) if history_lines else 'None'}\n\n"
        f"Relevant Knowledge Base policies:\n{chr(10).join(kb_lines) if kb_lines else 'None'}\n\n"
        "Safety rules: Draft a polite, helpful response grounded in the Knowledge Base policies. "
        "Do not invent refund confirmations or unverified account actions; an agent will review before sending."
    )


def _run_mock_llm(
    ticket: Ticket,
    categories: list[Category],
    kb_articles: list[dict[str, Any]],
) -> AIAnalysisResult:
    """Deterministic local triage & grounded draft synthesizer for offline/mock testing."""
    text = f"{ticket.title} {ticket.description}".lower()

    # Determine category & routing from KB hits or keyword rules
    if kb_articles:
        predicted_category = kb_articles[0]["category"]
        suggested_routing = kb_articles[0]["routing_team"]
    elif any(w in text for w in ("charge", "refund", "invoice", "billing", "payment", "vat")):
        predicted_category = "Billing & Refunds"
        suggested_routing = "Billing"
    elif any(w in text for w in ("sso", "saml", "login", "password", "2fa", "mfa", "security")):
        predicted_category = "Security & Auth"
        suggested_routing = "Security"
    elif any(w in text for w in ("api", "webhook", "504", "500", "timeout", "crash", "bug", "error")):
        predicted_category = "Technical Support"
        suggested_routing = "Technical"
    else:
        predicted_category = categories[0].name if categories else "General Support"
        suggested_routing = categories[0].default_routing_team if categories else "General Support"

    # Match against existing category names if present
    for cat in categories:
        if cat.name.lower() == predicted_category.lower() or predicted_category.lower() in cat.name.lower():
            predicted_category = cat.name
            suggested_routing = cat.default_routing_team
            break

    # Priority detection
    if any(w in text for w in ("outage", "production down", "breach", "unauthorized", "504", "critical")):
        predicted_priority = TicketPriority.URGENT
    elif any(w in text for w in ("twice", "duplicate", "500", "failing", "blocked", "cannot login", "urgent")):
        predicted_priority = TicketPriority.HIGH
    elif any(w in text for w in ("question", "how to", "missing pdf", "minor")):
        predicted_priority = TicketPriority.LOW
    else:
        predicted_priority = TicketPriority.MEDIUM

    confidence = 0.91 if kb_articles else 0.78
    customer_name = ticket.customer.full_name.split()[0] if ticket.customer else "there"

    kb_guidance = (
        f" Based on our {kb_articles[0]['title']}: {kb_articles[0]['snippet']}"
        if kb_articles
        else " Our support team is reviewing the details and will follow up with next steps shortly."
    )

    suggested_response = (
        f"Hi {customer_name},\n\n"
        f"Thank you for reaching out regarding \"{ticket.title}\". "
        f"I have routed your request to our {suggested_routing} team for review.{kb_guidance}\n\n"
        "Please let us know if you have any additional details or screenshots to share.\n\n"
        "Best regards,\nSupportOps Team"
    )

    summary = (
        f"[{predicted_priority.value}] {predicted_category} issue: {ticket.title}. "
        f"Recommended routing: {suggested_routing}."
    )

    return AIAnalysisResult(
        predicted_category=predicted_category,
        predicted_priority=predicted_priority,
        confidence_score=confidence,
        summary=summary,
        suggested_routing=suggested_routing,
        suggested_response=suggested_response,
    )


async def _call_openai(prompt: str) -> str:
    async with httpx.AsyncClient(timeout=20.0) as client:
        res = await client.post(
            "https://api.openai.com/v1/chat/completions",
            headers={
                "Authorization": f"Bearer {settings.OPENAI_API_KEY}",
                "Content-Type": "application/json",
            },
            json={
                "model": settings.LLM_MODEL,
                "response_format": {"type": "json_object"},
                "temperature": 0.2,
                "messages": [
                    {"role": "system", "content": "You output strict JSON for support ticket triage."},
                    {"role": "user", "content": prompt},
                ],
            },
        )
        res.raise_for_status()
        data = res.json()
        return data["choices"][0]["message"]["content"]


async def _call_gemini(prompt: str) -> str:
    model = settings.LLM_MODEL if "gemini" in settings.LLM_MODEL.lower() else "gemini-2.0-flash"
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
    async with httpx.AsyncClient(timeout=20.0) as client:
        res = await client.post(
            url,
            params={"key": settings.GEMINI_API_KEY},
            json={
                "contents": [{"parts": [{"text": prompt}]}],
                "generationConfig": {"responseMimeType": "application/json", "temperature": 0.2},
            },
        )
        res.raise_for_status()
        data = res.json()
        return data["candidates"][0]["content"]["parts"][0]["text"]


async def analyze_ticket(db: AsyncSession, ticket: Ticket) -> TicketAISuggestion:
    """Run RAG + LLM triage on a ticket and persist a quarantined PENDING_APPROVAL suggestion."""
    # Ensure customer and messages are loaded
    ticket_res = await db.execute(
        select(Ticket)
        .options(selectinload(Ticket.customer), selectinload(Ticket.messages))
        .where(Ticket.id == ticket.id)
    )
    loaded_ticket = ticket_res.scalar_one()

    categories = list(
        (await db.execute(select(Category).where(Category.is_active.is_(True)))).scalars().all()
    )

    query_text = f"{loaded_ticket.title} {loaded_ticket.description}"
    kb_articles = retrieve_relevant_articles(query_text, top_k=3)

    provider = settings.LLM_PROVIDER.lower().strip()
    model_used = settings.LLM_MODEL if provider != "mock" else "supportops-mock-v1"

    if provider == "openai":
        prompt = _build_triage_prompt(loaded_ticket, categories, loaded_ticket.messages, kb_articles)
        raw_json = await _call_openai(prompt)
        parsed = AIAnalysisResult.model_validate(json.loads(_strip_json_fences(raw_json)))
    elif provider == "gemini":
        prompt = _build_triage_prompt(loaded_ticket, categories, loaded_ticket.messages, kb_articles)
        raw_json = await _call_gemini(prompt)
        parsed = AIAnalysisResult.model_validate(json.loads(_strip_json_fences(raw_json)))
    else:
        parsed = _run_mock_llm(loaded_ticket, categories, kb_articles)

    # Enrich suggested routing with an active agent from that team if available
    routing_label = parsed.suggested_routing
    agent_res = await db.execute(
        select(User).where(
            User.is_active.is_(True),
            User.role.in_([UserRole.AGENT, UserRole.ADMIN]),
            User.team == parsed.suggested_routing,
        )
    )
    team_agent = agent_res.scalars().first()
    if team_agent is not None:
        routing_label = f"{parsed.suggested_routing} (Suggested Agent: {team_agent.full_name})"

    # Safe metadata enrichment on ticket (never touches customer-facing messages!)
    if loaded_ticket.category_id is None:
        for cat in categories:
            if cat.name.lower() == parsed.predicted_category.lower():
                loaded_ticket.category_id = cat.id
                break

    if (
        loaded_ticket.priority == TicketPriority.MEDIUM
        and parsed.confidence_score >= 0.75
        and parsed.predicted_priority in (TicketPriority.HIGH, TicketPriority.URGENT)
    ):
        loaded_ticket.priority = parsed.predicted_priority

    suggestion = TicketAISuggestion(
        ticket_id=loaded_ticket.id,
        predicted_category=parsed.predicted_category,
        predicted_priority=parsed.predicted_priority.value,
        confidence_score=parsed.confidence_score,
        summary=parsed.summary,
        suggested_response=parsed.suggested_response,
        suggested_routing=routing_label[:100],
        retrieved_sources=kb_articles,
        status=SuggestionStatus.PENDING_APPROVAL,
        model_name=model_used,
    )
    db.add(suggestion)
    await db.flush()
    logger.info(
        f"Created AI suggestion {suggestion.id} for {loaded_ticket.ticket_number} "
        f"[{parsed.predicted_category} | {parsed.predicted_priority.value}]"
    )
    return suggestion

from __future__ import annotations

from decimal import Decimal
import logging
from typing import Any

import httpx

from app.core.config import get_settings
from app.models import Business
from app.services.insights import format_snapshot_for_hindsight

logger = logging.getLogger(__name__)


def hindsight_bank_id(business_id: int) -> str:
    """Strictly isolated Hindsight memory bank ID per tenant business."""
    return f"jobills-biz-{business_id}"


def is_hindsight_configured() -> bool:
    settings = get_settings()
    return bool((settings.hindsight_api_key or "").strip())


def _headers() -> dict[str, str]:
    settings = get_settings()
    return {
        "Authorization": f"Bearer {settings.hindsight_api_key.strip()}",
        "Content-Type": "application/json",
    }


def _base_url() -> str:
    settings = get_settings()
    return (settings.hindsight_base_url or "https://api.hindsight.ai").rstrip("/")


def retain_memory(business: Business, content: str, metadata: dict[str, Any] | None = None) -> dict[str, Any]:
    """Store verified facts or owner notes into this business's Hindsight memory bank."""
    if not is_hindsight_configured():
        return {"ok": False, "configured": False, "error": "HINDSIGHT_API_KEY is not configured."}

    bank_id = hindsight_bank_id(business.id)
    url = f"{_base_url()}/v1/default/banks/{bank_id}/memories"
    payload: dict[str, Any] = {
        "items": [
            {
                "content": content,
                **({"metadata": metadata} if metadata else {}),
            }
        ]
    }
    try:
        with httpx.Client(timeout=20.0) as client:
            resp = client.post(url, headers=_headers(), json=payload)
        if resp.status_code >= 400:
            logger.warning("Hindsight retain failed (%s): %s", resp.status_code, resp.text[:300])
            return {"ok": False, "configured": True, "error": f"Hindsight returned HTTP {resp.status_code}."}
        return {"ok": True, "configured": True, "bank_id": bank_id}
    except Exception as exc:
        logger.warning("Hindsight retain error: %s", exc)
        return {"ok": False, "configured": True, "error": "Could not reach Hindsight API."}


def _local_sql_answer(question: str, insights: dict[str, Any]) -> str:
    """Friendly, deterministic fallback answer computed solely from verified SQL analytics."""
    q = question.lower().strip()
    products = insights["products"]
    slow = insights["slow_movers"]
    customers = insights["top_customers"]
    period = insights["period_label"]

    if any(q == g or q.startswith(g + " ") or q.startswith(g + "!") or q.startswith(g + ",") for g in ("hi", "hello", "hey", "good morning", "good afternoon", "good evening")):
        return (
            f"Hey! Happy to help 😊 For **{period}**, I can look at your **{insights['invoice_count']} issued invoice(s)** "
            "and tell you which products sell best, which ones are slowing down, who your top customers are, or where to focus next. What would you like to check?"
        )

    if any(k in q for k in ("thank", "thanks", "thx", "awesome", "great")):
        return "You're welcome! Anytime you want to check sales trends or customer performance, just ask. 😊"

    if not products:
        return (
            f"It looks like there aren't any issued invoices in **{period}** yet, so I don't have sales numbers to analyze. "
            "Once you issue a few invoices, I'll happily break down your best sellers and trends!"
        )

    top = products[0]
    if any(k in q for k in ("slow", "dormant", "not sell", "worst", "dead", "zero", "unused")):
        if not slow:
            return f"Good news! Every active product in your catalog recorded at least one sale in **{period}** 🎉 Keep an eye on any declining trends so you can catch slowdowns early."
        names = ", ".join(s["name"] for s in slow[:8])
        return (
            f"I spotted **{len(slow)} active catalog product(s)** with zero sales in **{period}**: {names}.\n\n"
            "You might try bundling them with your top seller (**" + top["name"] + "**), offering a quick promo, or checking if any should be retired."
        )

    if any(k in q for k in ("customer", "buyer", "client", "party")):
        if not customers:
            return f"I didn't find any customer-linked issued invoices in **{period}**."
        lines = [
            f"- **{c['name']}** — ₹{Decimal(c['total_invoiced']):,.2f} ({c['invoice_count']} invoice(s))"
            for c in customers
        ]
        return f"Here are your top customers in **{period}**:\n" + "\n".join(lines) + "\n\nKeeping close touch with your top buyers is usually the easiest way to grow repeat sales!"

    if any(k in q for k in ("focus", "concentrate", "promote", "recommend", "strategy", "next")):
        top_list = ", ".join(
            f"**{p['name']}** ({p['revenue_share_pct']:.1f}%)" for p in products[:3]
        )
        parts = [
            f"Here's what I'd focus on for **{period}** ({insights['invoice_count']} issued invoices, ₹{Decimal(insights['total_revenue']):,.2f} total):",
            f"1. **Protect your core winners:** {top_list} — your top {insights['pareto_top_count']} product(s) drive **{insights['pareto_revenue_pct']:.1f}%** of revenue.",
        ]
        rising = [p for p in products if p["status"] == "RISING"]
        if rising:
            parts.append(
                f"2. **Ride the momentum:** {', '.join(p['name'] for p in rising[:3])} grew ≥15% compared to the previous period."
            )
        if slow:
            parts.append(
                f"3. **Wake up quiet items:** {len(slow)} catalog product(s) had zero sales (like {', '.join(s['name'] for s in slow[:3])})."
            )
        return "\n".join(parts)

    # Default: top-selling products ranking
    lines = [
        f"{i}. **{p['name']}** — ₹{Decimal(p['total_revenue']):,.2f} ({p['revenue_share_pct']:.1f}% share, qty {p['total_quantity']}, {p['invoice_count']} inv)"
        for i, p in enumerate(products[:5], start=1)
    ]
    return (
        f"Here are your top-selling products in **{period}** (from {insights['invoice_count']} issued invoices):\n"
        + "\n".join(lines)
        + f"\n\n**{top['name']}** is leading the pack right now! Want me to suggest what to focus on next?"
    )


def ask_advisor(
    business: Business,
    question: str,
    insights: dict[str, Any],
) -> dict[str, Any]:
    """Answer a business question using Hindsight reflect() when configured, else exact SQL insights."""
    snapshot_text = format_snapshot_for_hindsight(business.name, insights)

    if is_hindsight_configured():
        bank_id = hindsight_bank_id(business.id)
        url = f"{_base_url()}/v1/default/banks/{bank_id}/reflect"
        query = (
            f"You are JOBILLS AI Business Advisor for {business.name}. "
            "Use the verified invoice numbers below for all math (do not invent numbers) "
            "combined with any saved memories about this business.\n\n"
            f"{snapshot_text}\n\n"
            f"User question: {question.strip()}"
        )
        try:
            with httpx.Client(timeout=30.0) as client:
                resp = client.post(
                    url,
                    headers=_headers(),
                    json={"query": query, "budget": "mid"},
                )
            if resp.status_code < 400:
                data = resp.json()
                answer_text = (data.get("text") or data.get("answer") or "").strip()
                if answer_text:
                    return {
                        "answer": answer_text,
                        "engine": "hindsight",
                        "period_label": insights["period_label"],
                        "invoice_count": insights["invoice_count"],
                        "based_on": data.get("based_on"),
                    }
            logger.warning("Hindsight reflect failed (%s): %s", resp.status_code, resp.text[:300])
        except Exception as exc:
            logger.warning("Hindsight reflect error: %s", exc)

    return {
        "answer": _local_sql_answer(question, insights),
        "engine": "sql_analytics",
        "period_label": insights["period_label"],
        "invoice_count": insights["invoice_count"],
        "based_on": None,
    }

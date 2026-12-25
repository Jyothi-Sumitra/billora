from __future__ import annotations

from decimal import Decimal
import hashlib
import logging
from typing import Any

import httpx

from app.core.config import get_settings
from app.models import Business
from app.services.insights import format_snapshot_for_hindsight

logger = logging.getLogger(__name__)

# In-process cache of the last synced snapshot hash per business so we only
# retain() when the verified invoice numbers actually change (saves credits).
_LAST_SYNCED_HASH: dict[int, str] = {}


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


def _ensure_snapshot_retained(business: Business, insights: dict[str, Any], snapshot_text: str) -> None:
    """Keep the business's Hindsight memory bank up to date without duplicate retains."""
    if insights.get("invoice_count", 0) == 0:
        return
    digest = hashlib.sha256(snapshot_text.encode("utf-8")).hexdigest()
    if _LAST_SYNCED_HASH.get(business.id) == digest:
        return
    res = retain_memory(
        business,
        snapshot_text,
        metadata={
            "source": "jobills_auto_snapshot",
            "period": insights["period_label"],
            "invoice_count": insights["invoice_count"],
        },
    )
    if res.get("ok"):
        _LAST_SYNCED_HASH[business.id] = digest


def _small_talk_reply(question: str, insights: dict[str, Any]) -> str | None:
    """Fast, natural replies for greetings and thanks (avoids weird memory reflections)."""
    q = question.lower().strip().rstrip("!.?")
    period = insights["period_label"]
    inv_count = insights["invoice_count"]

    if q in {"hi", "hello", "hey", "hii", "hiii", "yo", "good morning", "good afternoon", "good evening", "namaste"}:
        return (
            f"Hey! 😊 I'm ready to help with **{period}** ({inv_count} issued invoice(s)). "
            "You can ask me about your best sellers, total revenue, slow-moving items, or top customers!"
        )
    if q in {"how are you", "how are you doing", "whats up", "what's up", "sup"}:
        return "Doing great, thanks for asking! What would you like to check in your sales today?"
    if q in {"thanks", "thank you", "thx", "ty", "awesome", "great", "cool", "nice", "ok", "okay"}:
        return "Anytime! Let me know if you want to dig into another product, customer, or period. 😊"
    if any(p in q for p in ("who are you", "what can you do", "help")):
        return (
            "I'm your **Jobills Business Assistant**! I look at your real issued invoices and can help with:\n"
            "- **Best-selling products** (by revenue, qty, and share)\n"
            "- **Growth & declining trends**\n"
            "- **Slow-moving or zero-sale catalog products**\n"
            "- **Top customers & revenue totals**\n"
            "- **Where to focus next** — just ask in plain English!"
        )
    return None


def _local_sql_answer(question: str, insights: dict[str, Any]) -> str:
    """Friendly, deterministic fallback answer computed solely from verified SQL analytics."""
    small = _small_talk_reply(question, insights)
    if small:
        return small

    q = question.lower().strip()
    products = insights["products"]
    slow = insights["slow_movers"]
    customers = insights["top_customers"]
    period = insights["period_label"]

    if not products:
        return (
            f"It looks like there aren't any issued invoices in **{period}** yet, so I don't have sales numbers to analyze. "
            "Once you issue a few invoices, I'll happily break down your best sellers and trends!"
        )

    top = products[0]

    # Specific product lookup by name
    for p in products:
        pname = p["name"].lower()
        if len(pname) >= 3 and pname in q:
            trend_txt = (
                f" It's **{p['trend_pct']:+.1f}%** compared to the previous period."
                if p["trend_pct"] is not None
                else ""
            )
            return (
                f"Here's how **{p['name']}** performed in **{period}**:\n"
                f"- **Revenue (incl. GST):** ₹{Decimal(p['total_revenue']):,.2f} ({p['revenue_share_pct']:.1f}% of total)\n"
                f"- **Quantity sold:** {p['total_quantity']}\n"
                f"- **Invoices:** {p['invoice_count']} across {p['customer_count']} customer(s)\n"
                f"- **Avg. rate:** ₹{Decimal(p['avg_rate']):,.2f}\n"
                f"- **Last sold:** {p['last_sold_date']}{trend_txt}"
            )

    if any(k in q for k in ("total revenue", "total sales", "how much did i sell", "how much revenue", "overall sales", "turnover")):
        return (
            f"In **{period}**, you generated **₹{Decimal(insights['total_revenue']):,.2f}** (incl. GST) "
            f"from **{insights['invoice_count']} issued invoice(s)** across **{insights['unique_products_sold']} product(s)**."
        )

    if any(k in q for k in ("gst", "tax")):
        total_gst = sum((Decimal(p["gst_total"]) for p in products), Decimal("0.00"))
        total_taxable = sum((Decimal(p["taxable_value"]) for p in products), Decimal("0.00"))
        return (
            f"For **{period}**:\n"
            f"- **Taxable value:** ₹{total_taxable:,.2f}\n"
            f"- **Total GST:** ₹{total_gst:,.2f}\n"
            f"- **Grand total (incl. GST):** ₹{Decimal(insights['total_revenue']):,.2f}"
        )

    if any(k in q for k in ("rising", "growing", "growth", "trending", "fast")):
        rising = [p for p in products if p["status"] == "RISING"]
        if not rising:
            return f"No products crossed the +15% growth mark in **{period}** yet (or there isn't enough previous-period data to compare)."
        lines = [f"- **{p['name']}**: {p['trend_pct']:+.1f}% (₹{Decimal(p['total_revenue']):,.2f})" for p in rising]
        return f"These products are growing fast in **{period}**:\n" + "\n".join(lines)

    if any(k in q for k in ("declin", "drop", "falling", "down")):
        declining = [p for p in products if p["status"] == "DECLINING"]
        if not declining:
            return f"Good news — no products dropped by ≥15% compared to the previous period in **{period}**!"
        lines = [f"- **{p['name']}**: {p['trend_pct']:+.1f}% (₹{Decimal(p['total_revenue']):,.2f})" for p in declining]
        return f"These products dipped compared to the previous period in **{period}**:\n" + "\n".join(lines)

    if any(k in q for k in ("slow", "dormant", "not sell", "worst", "dead", "zero", "unused")):
        if not slow:
            return f"Good news! Every active product in your catalog recorded at least one sale in **{period}** 🎉"
        names = ", ".join(s["name"] for s in slow[:8])
        return (
            f"I spotted **{len(slow)} active catalog product(s)** with zero sales in **{period}**: {names}.\n\n"
            f"You could bundle them with **{top['name']}**, run a short promo, or check if any should be retired."
        )

    if any(k in q for k in ("customer", "buyer", "client", "party")):
        if not customers:
            return f"I didn't find any customer-linked issued invoices in **{period}**."
        lines = [
            f"- **{c['name']}** — ₹{Decimal(c['total_invoiced']):,.2f} ({c['invoice_count']} invoice(s))"
            for c in customers
        ]
        return f"Here are your top customers in **{period}**:\n" + "\n".join(lines)

    if any(k in q for k in ("focus", "concentrate", "promote", "recommend", "strategy", "next")):
        top_list = ", ".join(f"**{p['name']}** ({p['revenue_share_pct']:.1f}%)" for p in products[:3])
        parts = [
            f"Here's what I'd focus on for **{period}** ({insights['invoice_count']} issued invoices, ₹{Decimal(insights['total_revenue']):,.2f} total):",
            f"1. **Protect your core winners:** {top_list} — your top {insights['pareto_top_count']} product(s) drive **{insights['pareto_revenue_pct']:.1f}%** of revenue.",
        ]
        rising = [p for p in products if p["status"] == "RISING"]
        if rising:
            parts.append(f"2. **Ride the momentum:** {', '.join(p['name'] for p in rising[:3])} grew ≥15% vs the previous period.")
        if slow:
            parts.append(f"3. **Wake up quiet items:** {len(slow)} catalog product(s) had zero sales (like {', '.join(s['name'] for s in slow[:3])}).")
        return "\n".join(parts)

    lines = [
        f"{i}. **{p['name']}** — ₹{Decimal(p['total_revenue']):,.2f} ({p['revenue_share_pct']:.1f}% share, qty {p['total_quantity']}, {p['invoice_count']} inv)"
        for i, p in enumerate(products[:5], start=1)
    ]
    return (
        f"Here are your top-selling products in **{period}** (from {insights['invoice_count']} issued invoices):\n"
        + "\n".join(lines)
        + f"\n\n**{top['name']}** is leading right now!"
    )


def _format_history(history: list[dict[str, str]] | None) -> str:
    if not history:
        return ""
    lines: list[str] = []
    for msg in history[-6:]:
        role = "User" if msg.get("role") == "user" else "Assistant"
        text = (msg.get("text") or "").strip()
        if text:
            lines.append(f"{role}: {text[:350]}")
    return "\n".join(lines)


def ask_advisor(
    business: Business,
    question: str,
    insights: dict[str, Any],
    history: list[dict[str, str]] | None = None,
) -> dict[str, Any]:
    """Answer a business question using Hindsight reflect() when configured, else exact SQL insights."""
    small = _small_talk_reply(question, insights)
    if small:
        return {
            "answer": small,
            "engine": "sql_analytics",
            "period_label": insights["period_label"],
            "invoice_count": insights["invoice_count"],
            "based_on": None,
        }

    snapshot_text = format_snapshot_for_hindsight(business.name, insights)

    if is_hindsight_configured():
        _ensure_snapshot_retained(business, insights, snapshot_text)
        bank_id = hindsight_bank_id(business.id)
        url = f"{_base_url()}/v1/default/banks/{bank_id}/reflect"
        hist_text = _format_history(history)
        hist_block = f"\nRecent conversation (avoid repeating what you already said):\n{hist_text}\n" if hist_text else ""

        # Put the user's actual question FIRST so Hindsight focuses directly on it
        query = (
            f"Question: {question.strip()}\n\n"
            "Instructions: Answer ONLY the question above directly, concisely, and in a friendly tone. "
            "Use exact INR numbers from the verified data below — do not invent figures, and do not dump unrelated metrics."
            f"{hist_block}\n"
            f"Verified current data:\n{snapshot_text}"
        )
        try:
            with httpx.Client(timeout=30.0) as client:
                resp = client.post(
                    url,
                    headers=_headers(),
                    json={"query": query, "budget": "low"},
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

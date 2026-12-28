"""What a review used: tokens in and out, how much came from the prompt cache, and the cost at list prices.

Providers disagree on whether completion_tokens includes thinking. The total always does, so output is the total minus the prompt.
"""

from core_ai.models.pricing import model_price, turn_cost


def input_use(*usages):
    read, cached = (sum(usage.get(name) or 0 for usage in usages) for name in ("prompt_tokens", "cache_read_tokens"))
    return dict(input_tokens=read, cached_input_tokens=cached, cache_hit_rate=round(cached / read, 3)) if read else {}


def output_use(usage):
    return max(usage.get("completion_tokens") or 0, (usage.get("total_tokens") or 0) - (usage.get("prompt_tokens") or 0))


def cost(model, usage):
    if model_price(model or "") is None:
        return None
    return turn_cost(model, input_tokens=usage["prompt_tokens"], output_tokens=output_use(usage),
                     cache_read_tokens=usage.get("cache_read_tokens") or 0,
                     cache_write_tokens=usage.get("cache_write_tokens") or 0)


def price(session):
    """What a finished run cost, or 0 if that is not known."""
    return (spent([session, *(session.get("helpers") or ())]) or {}).get("cost") or 0


def spent(sessions):
    used = [(who.get("model"), who["usage"]) for who in sessions if (who.get("usage") or {}).get("prompt_tokens")]
    if not used:
        return None
    costs = [cost(model, usage) for model, usage in used]
    return dict(input_use(*(usage for _, usage in used)), output_tokens=sum(output_use(usage) for _, usage in used),
                cost=None if None in costs else sum(costs))

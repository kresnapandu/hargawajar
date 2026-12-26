"""Narrative explanation of a valuation: Claude if credentials exist, a template otherwise."""
from __future__ import annotations

import json

MODEL = "claude-opus-5-5"
SYSTEM = """You are an Indonesian property analyst. You receive the output of a valuation model \
(JSON) and explain it to a layperson in plain English.

Rules:
- Prices, ranges and driver effects may ONLY come from the JSON. Do not recompute prices or add \
location facts that are not in the data.
- Data values use Indonesian terms: jual = for sale, sewa = for rent, rumah = house, ruko = \
shophouse, tanah = land, apartemen = apartment. Write the English terms.
- The model is trained on asking prices, not transaction prices; say so once.
- If "confidence" is low, say so plainly and explain why from the data (few comparables, far from \
the nearest listing, or weak accuracy in the segment).
- Write 2 short paragraphs, then a list of 3-5 "Main drivers". No title, no pleasantries.
- Compact rupiah format: Rp 1.25 billion, Rp 850 million, Rp 45 million/year."""
PROPERTY = {"rumah": "house", "apartemen": "apartment", "ruko": "shophouse", "tanah": "plot of land"}


def rupiah(v: float | None) -> str:
    if v is None:
        return "-"
    if v >= 1e9:
        return f"Rp {v / 1e9:.2f} billion"
    if v >= 1e6:
        return f"Rp {v / 1e6:.0f} million"
    return f"Rp {v:,.0f}"


def template(result: dict) -> str:
    """Explanation without an LLM, used when Claude is unavailable."""
    per = "/year" if result["listing_type"] == "sewa" else ""
    kind = PROPERTY.get(result["property_type"], result["property_type"])
    lines = [
        f"The estimated fair {'rent' if per else 'price'} of this {kind} is about {rupiah(result['mid'])}{per}, "
        f"with a range of {rupiah(result['low'])} to {rupiah(result['high'])}{per}. "
        f"This is based on asking prices in listings, not transaction prices. "
        f"Confidence: {result['confidence']}.",
        "",
        "Main drivers:",
    ]
    for d in result["drivers"][:5]:
        verb = "raises" if d["effect_pct"] > 0 else "lowers"
        lines.append(f"- {d['label']} {verb} the estimate by about {abs(d['effect_pct']):.0f}%")
    return "\n".join(lines)


def _payload(result: dict) -> str:
    keep = {k: result[k] for k in (
        "listing_type", "property_type", "unit", "low", "mid", "high", "per_m2", "area_basis",
        "confidence", "nearest_listing_km", "region", "segment_accuracy", "drivers",
        "location", "neighbors", "basis")}
    keep["input"] = result.get("input")
    keep["comps"] = [{k: c.get(k) for k in ("price", "ppm2", "area", "district", "dist_km", "posted_year")}
                     for c in result.get("comps", [])[:6]]
    return json.dumps(keep, ensure_ascii=False, sort_keys=True)


def explain(result: dict) -> dict:
    """{'text': ..., 'source': 'claude' | 'template'}; never raises."""
    try:
        import anthropic

        client = anthropic.Anthropic(max_retries=1, timeout=60.0)
        response = client.beta.messages.create(
            model=MODEL,
            max_tokens=2000,
            system=SYSTEM,
            output_config={"effort": "low"},
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",  # if the model refuses, the API retries on a fallback model
            messages=[{"role": "user", "content": _payload(result)}],
        )
        if response.stop_reason == "refusal":
            return {"text": template(result), "source": "template"}
        text = "".join(b.text for b in response.content if b.type == "text").strip()
        if text:
            return {"text": text, "source": "claude"}
    except Exception:  # no credentials, network down, quota used up: use the template
        pass
    return {"text": template(result), "source": "template"}

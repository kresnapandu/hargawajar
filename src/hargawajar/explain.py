"""Narrative explanation of a valuation: Claude if credentials exist, a template otherwise."""
from __future__ import annotations

import json

MODEL = "claude-opus-5-5"
SYSTEM = """You are an Indonesian property analyst. You receive the output of a valuation model \
(JSON) and explain it to a layperson in plain English.

Rules:
- Prices, ranges and driver effects may ONLY come from the JSON. Do not recompute prices or add \
location facts that are not in the data.
- The model is trained on asking prices, not transaction prices; say so once.
- "mid" is the market estimate from ads; "after_risk" is that estimate minus "risk_deduction". Asking prices \
hardly reflect flood risk, so the deduction comes from published studies: say that it is an assumption and name \
the hazards in "because". Mention other risks rated high. If nothing is deducted, do not call the place safe.
- "benchmarks" (sales only) shows what seized property was offered for by banks selling directly, and what it \
fetched at auction, compared with this model. It is rough evidence that asking prices can be above fair value. \
Auctions are forced sales, never call them the fair price. Do not combine these with the risk deduction.
- If "confidence" is low, say so plainly and explain why from the data (few comparables, far from \
the nearest listing, or weak accuracy in the segment).
- If "price_check" is present, start with its verdict (overpriced / high / normal / low / very_low, compared with \
similar ads) and the reasons that support it. A very low price can mean a hidden problem.
- If "outlook" is present, say how the value may change over "years" with the range, how that compares with other \
places, and why. It is a rough projection, not a promise. If "score_matters" is false, say that ads of this type do \
not clearly show faster price growth in fast-growing areas. Never tell the reader to buy or not to buy.
- Write 2 short paragraphs, then a list of 3-5 "Main drivers". No title, no pleasantries.
- Compact rupiah format: Rp 1.25 billion, Rp 850 million, Rp 45 million/year."""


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
    per = "/year" if result["listing_type"] == "rent" else ""
    kind = "plot of land" if result["property_type"] == "land" else result["property_type"]
    lines = [
        f"The estimated fair {'rent' if per else 'price'} of this {kind} is about {rupiah(result['mid'])}{per}, "
        f"with a range of {rupiah(result['low'])} to {rupiah(result['high'])}{per}. "
        f"This is based on asking prices in listings, not transaction prices. "
        f"Confidence: {result['confidence']}.",
    ]
    c, o = result.get("price_check"), result.get("outlook")
    if c:
        word = {"overpriced": "looks overpriced", "high": "is on the expensive side", "normal": "is in the normal range",
                "low": "is on the cheap side", "very_low": "is unusually low, so check for hidden problems"}[c["verdict"]]
        lines += ["", f"The asking price of {rupiah(c['asking'])}{per} {word}: about {c['share_cheaper']:.0%} of similar ads ask less."]
    if o:
        lines += ["", f"Over {o['years']} years the value may change by about {o['rate']:+.1%} a year (likely between {o['rate_low']:+.1%} and "
                  f"{o['rate_high']:+.1%}). This is a rough projection from past ads, not a promise."]
    lines += ["", "Main drivers:"]
    for d in result["drivers"][:5]:
        verb = "raises" if d["effect_pct"] > 0 else "lowers"
        lines.append(f"- {d['label']} {verb} the estimate by about {abs(d['effect_pct']):.0f}%")
    direct = (result.get("benchmarks") or {}).get("direct_sale") or {}
    if direct.get("mid"):
        lines += ["", f"Asking prices can be too high. Similar seized property sold directly by banks was offered at about "
                  f"{direct['share']:.0%} of this model's estimate, which would be {rupiah(direct['mid'])} here "
                  f"(based on only {direct['n']} properties)."]
    cut = result.get("risk_deduction") or {}
    if cut.get("share"):
        lines += ["", f"After a {cut['share']:.0%} deduction for {', '.join(cut['because']).lower()}, the estimate is about "
                  f"{rupiah(result['after_risk']['mid'])}{per}. The deduction comes from published studies, not from the ads."]
    high = [r["name"].lower() for r in result.get("risks", []) if r["level"] == "high" and not r["deducted"]]
    if high:
        lines += ["", f"Also rated high here, without a price deduction: {', '.join(high)}."]
    return "\n".join(lines)


def _payload(result: dict) -> str:
    keep = {k: result[k] for k in (
        "listing_type", "property_type", "unit", "low", "mid", "high", "per_m2", "area_basis",
        "confidence", "nearest_listing_km", "region", "segment_accuracy", "drivers",
        "location", "neighbors", "basis", "after_risk", "risk_deduction", "benchmarks")}
    if result.get("price_check"):
        keep["price_check"] = result["price_check"]
    if result.get("outlook"):
        keep["outlook"] = {k: v for k, v in result["outlook"].items() if k != "path"}
    keep["risks"] = [r for r in result["risks"] if r["level"] != "low"]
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

"""Association-versus-causation handling (CONSTR_45).

For causal questions the pipeline reports the observed association and its uncertainty.
A temporal association never, by code, becomes a causal claim: causal_conclusion is only
ever not_assessed or not_established here. supported_by_external_evidence is never set from
timing alone.
"""
from __future__ import annotations

# Values accepted by the starter pack's answer schema.
NOT_ASSESSED = "not_assessed"
NOT_ESTABLISHED = "not_established"
SUPPORTED_BY_EXTERNAL_EVIDENCE = "supported_by_external_evidence"


def conclude(is_causal_question: bool) -> tuple[str, str | None]:
    """Return (causal_conclusion, caveat) for a question.

    A causal question yields not_established plus a caveat that separates association from
    causation; a non-causal question is not_assessed.
    """
    if not is_causal_question:
        return NOT_ASSESSED, None
    caveat = (
        "This answer reports an observed association between the periods, not a cause. A "
        "change after an event does not by itself show the event caused it; attribution "
        "would need controlled hydrological modelling beyond this evidence."
    )
    return NOT_ESTABLISHED, caveat

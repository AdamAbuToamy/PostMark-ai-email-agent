"""System review holds defer cleanup; they are never permanent user exclusions."""
SEMANTIC_REVIEW_HOLDS=frozenset({
    'Semantic sensitivity or unresolved meaning; retain for organization',
    'Content purpose not verified; retained during content review',
    'Full semantic organization; cleanup requires independent verification',
})
HISTORICAL_HOLD='Historical discovery; no historical cleanup approval'
SYSTEM_REVIEW_HOLDS=SEMANTIC_REVIEW_HOLDS|{HISTORICAL_HOLD}
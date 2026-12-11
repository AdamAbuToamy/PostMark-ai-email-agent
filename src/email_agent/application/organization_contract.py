"""Trusted local planning policy, separate from untrusted email fields."""
ORGANIZATION_PLANNING = (
    'Observe purpose and compare existing catalog meanings before assigning. Reuse a category only when its purpose fits. '
    'For a coherent multi-message specialized purpose without a suitable existing category, propose a concise create action '
    'covering the supported aliases. Do not bury specialized document collections in generic personal correspondence or Other. '
    'Use rename with the existing category ID when its evidence supports a clearer general name; never create a duplicate to rename it. A rename is a proposal requiring approval. Use refine for useful document subdivisions of a fitting category. Never create one category per sender. '
    'Keep company, document type, workflow and payment state independent. Return typed changes; only the backend can execute, '
    'authorize and verify them. For create actions choose icon_key semantically from the schema enum according to the category purpose; use null only when no supported icon fits. Never derive an icon from the sender alone. Never claim a tool ran. Preserve manual choices and uncertainty when evidence conflicts.'
)




class PublicationBusy(ValueError):
    """Transient local contention; retain the plan and retry without spent attempts."""


FRESH_REVIEW_POLICY=(
    'Fresh local review: only the supplied catalog is approved. A catalog with one category does NOT mean every email belongs there. When its purpose does not fit, return category_id null and broad missing-purpose attributes for later multi-message proposals. For a missing broad purpose, suggest a broad reusable category_name/category_scope. '
    'Root names are general human-readable areas, never snake_case message intents or company names. '
    'Infer general areas from diverse current evidence before proposing roots. Supplier, course, document and workflow slices can be internal groups when useful, not separate roots for each action. Use at most three navigation levels and one location per message. '
    'Keep each change reason under160 characters. For a grounded root proposal reserve three attributes: category_name, category_scope, category_kind=domain. Use frame.status for delivery/completion and the fourth attribute for evidenced payment_status. '
    'Preserve uncertainty and reject unsupported states. Never repeat rejected proposals or inherit archived assignments. Publication always awaits explicit user approval.'
)


class ScopeReviewPending(ValueError):
    """Fresh comparative review is pending; retain saved user consent."""

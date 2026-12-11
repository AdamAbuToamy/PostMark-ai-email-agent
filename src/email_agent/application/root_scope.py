"""Taxonomy level policy; the model supplies meanings, never a fixed category list."""
ROOT_SCOPE_CONTRACT='comparative-root-scope-8'
HIERARCHY_GUIDANCE=(
    'Navigation policy: prefer a small set of broad everyday user areas, approximately six or seven roots when the evidence permits, not a fixed quota or a predefined list of names. '
    'Root independence is NOT workflow independence. Multiple services, products, purposes, audiences and notification types can be distinct sections of one useful broad area. '
    'Evaluate the proposed PARENT scope, not whether all messages could share one leaf label. Preserve each source meaning in separate child sections; never relabel one purpose as another. '
    'Promotions and actual transactions may be separate branches beneath one coherent area when that parent explicitly covers both. Advertising must never become a purchase, obligation or submitted application. '
    'Before retaining separate roots or rejecting a merge, test whether their differences are useful child branches of a specific everyday parent. Different workflows alone are not an independent-area boundary. '
    'A catch-all for unrelated activities or an incidental keyword remains insufficient. Every source must fit the exact explicit parent scope, and all evidence, ownership and human approval requirements remain mandatory. '
)
SEPARATION_BASES=(
    'independent_area','relationship','purpose_or_stage','document_type',
    'industry_or_product_type','audience_or_department','delivery_channel',
)
ROOT_SCOPE_GUIDANCE=(
    HIERARCHY_GUIDANCE+
    'For every root check, explicitly return separation_basis for the distinction from the nearest root. '
    'Use independent_area only for genuinely separate durable user areas whose memberships cannot be useful sections of one coherent substantive parent. '
    'Different entities, product types, departments, document types or stages inside one user area are section-level distinctions; select their actual separation_basis even if the categories have different names. '
    'Distinguish persuasive offers from actual participation in the child labels and message evidence; this distinction does not by itself require separate roots. '
    'Compare an unapproved root or draft combination against published parents before choosing another collecting draft as its nearest alternative. Prefer the existing durable parent when its actual membership contains the proposed area; specific relationships and recurring purposes become sections beneath it. Do not create a parallel umbrella that duplicates an existing published parent. '
    'Three supporting messages prove recurrence, not top-level independence. A broader proposed name alone proves nothing. '
    'If related areas should be sections of one parent, give the grounded common parent name/scope and merge_justified=true; published categories still require human merge approval. '
    'For a first root with no peer, independent_area still requires the abstraction test across relationships and purposes. '
    'Assess the CURRENT scope. A generalized draft must pass a fresh comparison before it can be offered as a new root. '
)

def independent_scope(check):
    return (
        check.get('broad') is True
        and check.get('separation_basis')=='independent_area'
        and check.get('relation') in ('distinct','no_other_root')
    )

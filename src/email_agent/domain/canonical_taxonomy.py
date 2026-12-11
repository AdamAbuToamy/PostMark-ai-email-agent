"""Product taxonomy: mailbox views and workflow states are never category roots."""
from dataclasses import dataclass

@dataclass(frozen=True)
class PrimaryCategory:
    id: str
    name: str
    icon: str
    purpose: str

PRIMARY_CATEGORIES=(
    PrimaryCategory('people','People','message-circle','Friends, family and direct personal correspondence; not marketing or automated support.'),
    PrimaryCategory('education','Education','graduation-cap','Courses, assignments, exams and academic administration; security messages belong to security.'),
    PrimaryCategory('career','Career & Work','briefcase','Professional work, recruiting and submitted job applications; advertisements are not submitted applications.'),
    PrimaryCategory('finance','Finance & Bills','wallet','Invoices, receipts, statements, payment requests and financial records.'),
    PrimaryCategory('shopping','Shopping & Services','package','Orders, shipping, returns, travel bookings and customer service requests.'),
    PrimaryCategory('security','Accounts & Security','shield','Verification, authentication, sign-in alerts and account security changes.'),
    PrimaryCategory('promotions','Promotions & Newsletters','megaphone','Advertisements, offers, marketing and newsletters; exclude important transactional mail.'),
    PrimaryCategory('notifications','Notifications & Updates','bell','Community, application and platform updates without a stronger primary purpose.'),
)
PRIMARY_IDS=frozenset(c.id for c in PRIMARY_CATEGORIES)
# These are historical product IDs with defined semantics, never sender/name heuristics.
LEGACY_PRIMARY={'bills':'finance','orders':'shopping','job_applications':'career','university':'education','promotions':'promotions','security':'security'}

def primary_id(value):
    return value if value in PRIMARY_IDS else LEGACY_PRIMARY.get(value)


def required_sensitivities(category):
    """Conservative product policy, independent of a model's optional flags.

    These labels protect local actions; they never authorize cleanup or cloud
    access. In particular no category automatically receives promotional status.
    """
    root=primary_id(category) or ('people' if category=='correspondence' else None)
    return {'people':{'personal'},'education':{'personal'},'career':{'personal'},
            'finance':{'financial'},'shopping':{'transactional'},'security':{'security'}}.get(root,set())

def structural_change(operations):
    return any(op.get('kind') in ('create','rename','retire','profile') for op in operations)


def automatic_section(plan, roots):
    """Nested creation is reversible local work; new sidebar roots need a user."""
    parent=plan.get('parent_id');operations=plan.get('operations',[])
    return bool(parent in roots and plan.get('publication_kind')!='category'
        and (plan.get('publication_kind')=='section' or plan.get('source')=='verified_evidence')
        and plan.get('action')=='create' and operations
        and all(op.get('kind')=='create' and op.get('parent_id')==parent and op.get('id') not in roots for op in operations))


def valid_creation_scope(plan, roots):
    return all(op.get('kind')!='create' or (op.get('parent_id') is None if plan.get('publication_kind')=='category' else op.get('parent_id') in roots)
        for op in plan.get('operations',[]))

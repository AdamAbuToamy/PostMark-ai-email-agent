"""Independent scoring of model predictions. Never classifies production email."""
from collections import Counter, defaultdict
import math
import json
from email_agent.application import direct_review
from email_agent.application.semantic_mail import public_summary
from email_agent.application.evidence_references import spans

DOMAINS = {
    "people":"Direct private interpersonal correspondence.",
    "education":"Enrolled study and academic administration, not course advertisements.",
    "career":"Actual professional correspondence and submitted employment applications.",
    "finance":"Bills, financial accounts, standalone receipts and subscription charges.",
    "shopping":"Actual orders, bookings, delivery, returns and customer service.",
    "security":"Authentication, password and account-security notices.",
    "promotions":"Advertising, commercial newsletters and offers, including job/course advertising.",
    "notifications":"Automated service/account notices without a stronger purpose.",
}


def validate_dataset(dataset):
    cases = dataset["cases"]
    if len({c["id"] for c in cases}) != len(cases): raise ValueError("Duplicate case IDs")
    splits = defaultdict(set)
    for case in cases:
        if case["split"] not in ("development","holdout"): raise ValueError("Unknown split")
        splits[case["family"]].add(case["split"])
        if set(case["expected_domains"])-set(DOMAINS): raise ValueError("Unknown gold domain")
    if any(len(v)!=1 for v in splits.values()): raise ValueError("Family leaks across splits")
    return cases


def request(cases):
    summaries=[]
    for i,c in enumerate(cases):
        row=dict(account_id="evaluation",message_id=c["id"],sender="synthetic@example.invalid",
                 subject=c["subject"],body=c["body"],headers={},labels=[],internal_date_ms=0,
                 content_complete=True,decision={})
        summaries.append(public_summary(row,"m"+str(i),"full"))
    catalog=[dict(id=k,name=k.title(),purpose=v,kind="root",semantic_family=k) for k,v in DOMAINS.items()]
    vocabulary=[dict(category_id="notifications",name=name,support=1) for name in
                ("Subscription management","Account notifications")]
    vocabulary.append(dict(category_id="finance",name="Receipts",support=1))
    public=dict(messages=summaries,catalog=catalog,existing_internal_groups=vocabulary,
                rejected_categories=[],pending_categories=[],
                organization_scope={"synthetic":True,"mailbox_access":False})
    data,schema=direct_review.request(public)
    return summaries,data,schema


def score(cases, raw, summaries):
    try:
        value=json.loads(raw)
        frames=value["frames"]
        if value.get("changes")!=[] or not isinstance(frames,list): raise ValueError()
        by={f["id"]:f for f in frames}
        if len(by)!=len(cases) or len(frames)!=len(cases) or set(by)!={"m"+str(i) for i in range(len(cases))}: raise ValueError()
    except (ValueError,KeyError,TypeError):
        return [dict(id=c["id"],family=c["family"],split=c["split"],language=c["language"],
                     schema=False,domain=False,review=False,grounded=False,section=False,
                     section_required=bool(c["expected_section"]),predicted_domain=None,
                     expected_domains=c["expected_domains"]) for c in cases]
    outcomes=[]
    for i,c in enumerate(cases):
        f=by["m"+str(i)]
        try: direct_review.expand(json.dumps({"frames":[f],"changes":[]}),[summaries[i]],
                                  [dict(id=k,kind="root",semantic_family=k,name=k.title()) for k in DOMAINS]); valid=True
        except (ValueError,KeyError,TypeError): valid=False
        valid=valid and type(f.get("confidence")) in (int,float) and math.isfinite(f["confidence"]) and 0<=f["confidence"]<=1
        sources={id:field for id,field,text in spans(summaries[i]) if text.strip()}
        observed={id for id,field in sources.items() if field=="excerpt"}
        refs=f.get("evidence")
        grounded=isinstance(refs,list) and 1<=len(refs)<=4 and all(isinstance(r,dict) and set(r)=={"source_id"} and r["source_id"] in sources for r in refs) and any(r.get("source_id") in observed for r in refs)
        review=f.get("needs_review") is c["expected_review"]
        domain=f.get("category_domain") in c["expected_domains"] if c["expected_domains"] else f.get("category_domain") is None
        # A known supplied root must be selected, not invented as a competing proposal.
        if c["expected_domains"]: domain=domain and f.get("category_id")==f.get("category_domain")
        outcomes.append(dict(id=c["id"],family=c["family"],split=c["split"],language=c["language"],
            schema=valid,domain=bool(valid and domain),review=bool(valid and review),
            grounded=bool(valid and grounded),section=bool(valid and (not c["expected_section"] or f.get("section_name")==c["expected_section"])),
            section_required=bool(c["expected_section"]),predicted_domain=f.get("category_domain"),
            expected_domains=c["expected_domains"]))
    return outcomes


def summarize(outcomes):
    groups=defaultdict(list)
    for row in outcomes:
        for key in ("all",row["split"],row["language"],row["split"]+":"+row["language"]):groups[key].append(row)
    result={}
    for key,rows in groups.items():
        sections=[r for r in rows if r["section_required"]]
        result[key]=dict(cases=len(rows),schema=sum(r["schema"] for r in rows),
            domain_correct=sum(r["domain"] for r in rows),review_correct=sum(r["review"] for r in rows),
            grounded=sum(r["grounded"] for r in rows),
            section_correct=sum(r["section"] for r in sections),section_cases=len(sections),
            confusion=dict(Counter("/".join(r["expected_domains"])+" -> "+str(r["predicted_domain"]) for r in rows if not r["domain"])))
    return result


def paired_report(records, expected_ids=()):
    pairs=defaultdict(dict)
    for record in records:
        key=(record["batch"],record["provider"],record["model"],record["fingerprint"])
        pairs[key][record["variant"]]=record
    complete=[p for p in pairs.values() if set(p)=={"baseline","candidate"} and {r["id"] for r in p["baseline"]["outcomes"]}=={r["id"] for r in p["candidate"]["outcomes"]}]
    before=[r for pair in complete for r in pair["baseline"]["outcomes"]]
    after=[r for pair in complete for r in pair["candidate"]["outcomes"]]
    return dict(paired_batches=len(complete),unpaired_batches=len(pairs)-len(complete),
                baseline=summarize(before),candidate=summarize(after),
                comparison_valid=bool(complete) and bool(expected_ids) and {r["id"] for r in after}==set(expected_ids) and len(after)==len(expected_ids),production_accuracy="not measured")

"""Local attention state is independent of model-selected categories."""
from email_agent.application.semantic_organizer import row_fingerprint

def classification_finished(row):
    if not row or row["decision"]["status"]!="classified" or row["decision"]["category_id"]=="other":
        return False
    if row["decision"]["source"]=="manual":
        return True
    frame=row.get("semantic") or {}
    from email_agent.application.tag_analysis import VERSION as tag_version
    if frame.get('analysis_policy')==tag_version:
        destination=(frame.get('attributes') or {}).get('section_id') or frame.get('suggested_category_id')
        if frame.get('proposed_primary_missing') or destination!=row['decision']['category_id']:return False
    return bool(row.get("content_complete") and row.get("input_fingerprint")==row_fingerprint(row)
        and frame.get("understood") and frame.get("quality_verified")
        and not frame.get("analysis_reason") and not frame.get("review_required")
        and frame.get("input_coverage",{}).get("body_complete")
        and (not row.get("rebuild_id") or frame.get("rebuild_id")==row["rebuild_id"]))

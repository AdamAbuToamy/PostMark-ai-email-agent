"""Evidence-bound academic metadata; never chooses a category or section name."""
import re
from email_agent.application.message_text import current_text
FIELDS=("course_id","course_name","assignment_id","assignment_title","assignment_due","exam_date")
DOCUMENT_CONTEXT=(
    " For academic mail, distinguish an actual assigned coursework task (Hebrew מטלה/מטלות) "
    "from course advertising, an exam notice or a generic course announcement by meaning, not keywords. "
    "Use assignment as document type only for an evidenced coursework task. Extract up to four "
    "attributes from course_id, course_name, assignment_id, assignment_title, assignment_due, exam_date "
    "when explicitly present in CURRENT text. Prefer course identity, task identity and deadline for tasks. "
    "Copy values exactly; never invent, translate or borrow task/course/deadline from quoted history. "
    "Multiple courses or tasks without an unambiguous relationship must remain unknown. "
    "Do not invent section names; taxonomy discovery independently decides useful groups."
)
def grounded_attributes(body,attrs):
    if isinstance(attrs,list):attrs={v["key"]:v["value"] for v in attrs}
    text=current_text(body)
    return {key:value for key,value in attrs.items() if key in FIELDS and isinstance(value,str)
        and 1<=len(value.strip())<=60 and re.search(r"(?<!\w)"+re.escape(value)+r"(?!\w)",text,re.I)}

VERSION="academic-task-1"
def needs_academic_metadata(frame):
    from email_agent.domain.semantic_family import semantic_family
    academic=(frame.get("dimensions") or {}).get("primary_category")=="education" or semantic_family(frame,verified_only=True)=="education"
    return academic and frame.get("academic_metadata_version")!=VERSION

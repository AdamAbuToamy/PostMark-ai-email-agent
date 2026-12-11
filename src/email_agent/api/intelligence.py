"""Read-only views of local decisions. Mutations use the local audited CLI."""
from fastapi import HTTPException, Query, Request, Path as APIPath
from pydantic import BaseModel,ConfigDict,Field
from email_agent.infrastructure.database.sqlite_message_category_repository import SQLiteMessageCategoryRepository
from email_agent.infrastructure.database.sqlite_history_store import SQLiteHistoryStore


class ReclassifyMailboxRequest(BaseModel):
    model_config=ConfigDict(extra="forbid")
    run_id:str=Field(pattern=r"^[a-f0-9]{32}$")

def register_intelligence_routes(app, messages):
    assignments = SQLiteMessageCategoryRepository(messages.database_path)
    assignments.initialize()
    history = SQLiteHistoryStore(messages.database_path)

    def validate(account):
        if account not in ("personal", "university"):
            raise HTTPException(400, "Unknown account")

    from email_agent.infrastructure.database.decision_observatory import SQLiteDecisionObservatory
    observatory=SQLiteDecisionObservatory(messages.database_path)

    from email_agent.infrastructure.database.semantic_organizer_store import SQLiteSemanticOrganizerStore
    from email_agent.infrastructure.database.mail_lifecycle_store import MailLifecycleStore
    from email_agent.api.message_management import authorize_local_change
    lifecycle=MailLifecycleStore(SQLiteSemanticOrganizerStore(messages.database_path,messages.database_path.parent/"categories.db"))
    lifecycle.initialize()
    app.state.mailbox_lifecycle=lifecycle

    @app.get("/api/mail-lifecycle/{account_id}")
    def mailbox_lifecycle(account_id:str):
        validate(account_id)
        return lifecycle.status(account_id)

    @app.post("/api/mail-lifecycle/{account_id}/reclassify")
    def reclassify_mailbox(account_id:str,payload:ReclassifyMailboxRequest,request:Request):
        authorize_local_change(request)
        validate(account_id)
        try:
            result=lifecycle.reclassify(account_id,payload.run_id)
            invalidate=getattr(app.state,"invalidate_control_snapshot",lambda *_:None)
            invalidate(account_id)
            return result
        except ValueError as exc:raise HTTPException(409,str(exc)) from exc

    @app.get("/api/classification-quality/{account_id}")
    def quality_audit(account_id:str):
        validate(account_id)
        return observatory.audit(account_id)

    @app.get("/api/decision-traces/{account_id}/{message_id}")
    def decision_trace(account_id:str,message_id:str=APIPath(min_length=1,max_length=256,pattern=r"^[a-zA-Z0-9_-]+$")):
        validate(account_id)
        try:return observatory.trace(account_id,message_id)
        except LookupError as exc:raise HTTPException(404,str(exc)) from exc

    @app.get("/api/classifications/{account_id}/progress")
    def progress(account_id: str):
        validate(account_id)
        state = history.progress(account_id)
        return {**assignments.progress(account_id), "history": {
            "pages_completed": state["pages_completed"],
            "messages_processed": state["messages_processed"],
            "completed": bool(state["completed"]),
        }}

    @app.get("/api/classifications/{account_id}")
    def items(account_id: str, category: str | None = None, after: str = "",
              limit: int = Query(100, ge=1, le=100)):
        validate(account_id)
        rows = assignments.items(account_id, category, after, limit)
        return {"items": rows, "next_after": rows[-1]["message_id"] if len(rows) == limit else None}

    @app.get("/api/placement-reviews/{account_id}")
    def reviews(account_id: str, after: int = Query(0, ge=0), limit: int = Query(100, ge=1, le=100)):
        validate(account_id)
        rows = assignments.reviews(account_id, after, limit)
        return {"items": rows, "next_after": rows[-1]["id"] if len(rows) == limit else None}

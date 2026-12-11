"""Initial backlog Done, later arrivals New, and durable reclassification."""
import unittest,time
import test_direct_review as fixture
from email_agent.infrastructure.database.mail_lifecycle_store import MailLifecycleStore
from email_agent.infrastructure.database.sqlite_message_category_repository import SQLiteMessageCategoryRepository

class LifecycleTests(unittest.TestCase):
    setUp=fixture.DirectReviewTests.setUp
    step=fixture.DirectReviewTests.step
    def lifecycle(self):
        value=MailLifecycleStore(self.store);value.initialize()
        with self.store.connect() as db,db:
            db.execute("CREATE TABLE IF NOT EXISTS sync_runtime(account_id TEXT PRIMARY KEY,lease REAL)")
        return value
    def classify(self):
        for _ in range(4):self.step()
        for p in self.store.proposals("personal"):
            if p["status"]=="suggested":self.engine.decide("personal",p["id"],p["fingerprint"],True)
    def finish_inventory(self):
        with self.store.connect() as db,db:
            db.execute("INSERT OR REPLACE INTO history_progress(account_id,completed) VALUES('personal',1)")
            db.execute("UPDATE history_observation_runs SET legacy_pages=0 WHERE account_id='personal'")
            db.execute("INSERT OR REPLACE INTO automation_delta(account_id,start_history_id,next_token,last_success) VALUES('personal','1',NULL,'verified')")
    def states(self):
        with self.store.connect() as db,db:return dict(db.execute("SELECT message_id,state FROM local_message_state WHERE account_id='personal'").fetchall())
    def test_unclassified_and_proposal_waiting_are_not_done(self):
        life=self.lifecycle();life.tick("personal");self.step();life.tick("personal")
        self.assertEqual(self.states(),{})
        self.assertEqual(life.status("personal")["phase"],"initial_review")
    def test_completed_classifications_done_idempotently_and_restart_durable(self):
        life=self.lifecycle();life.tick("personal");self.classify()
        self.assertEqual(life.tick("personal")["changed"],4)
        self.assertEqual(set(self.states().values()),{"done"})
        self.assertEqual(life.tick("personal")["changed"],0)
        self.assertEqual(MailLifecycleStore(self.store).status("personal")["phase"],"initial_review")
        self.finish_inventory();self.assertEqual(life.tick("personal")["phase"],"monitoring")
        # A genuine later message with a fresh identity is never enrolled.
        with self.store.connect() as db,db:
            columns=[r[1] for r in db.execute("PRAGMA table_info(messages)")]
            values=["'late-arrival'" if c=="message_id" else '"'+c+'"' for c in columns]
            db.execute("INSERT INTO messages ("+",".join('"'+c+'"' for c in columns)+") SELECT "+",".join(values)+" FROM messages WHERE account_id='personal' AND message_id='personal-0'")
        self.assertEqual(life.tick("personal")["changed"],0)
        with self.store.connect() as db:
            self.assertIsNone(db.execute("SELECT 1 FROM mailbox_baseline_members WHERE message_id='late-arrival'").fetchone())
            self.assertIsNone(db.execute("SELECT state FROM local_message_state WHERE message_id='late-arrival'").fetchone())
    def test_user_reopened_state_survives_baseline_and_other_account_is_untouched(self):
        life=self.lifecycle();life.tick("personal")
        states=SQLiteMessageCategoryRepository(self.base.path)
        states.set_local_state("personal","personal-0","done");states.set_local_state("personal","personal-0","new")
        self.classify();life.tick("personal")
        self.assertEqual(self.states()["personal-0"],"new")
        with self.store.connect() as db,db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM local_message_state WHERE account_id='university'").fetchone()[0],0)
    def test_discovery_and_pending_reviews_prevent_completion(self):
        life=self.lifecycle();self.finish_inventory();life.tick("personal")
        self.assertEqual(life.status("personal")["phase"],"initial_review")
        with self.store.connect() as db,db:
            db.execute("INSERT OR IGNORE INTO history_observations VALUES('personal','not-fetched-yet',0)")
        self.classify();life.tick("personal")
        self.assertEqual(life.status("personal")["counts"]["pending"],1)
    def test_reclassify_preserves_categories_and_local_states_and_requires_current_run(self):
        life=self.lifecycle();self.classify();self.finish_inventory();life.tick("personal")
        status=life.status("personal");before=self.states()
        with self.store.connect() as db,db:
            categories=db.execute("SELECT message_id,category_id FROM message_category_assignments WHERE account_id='personal' ORDER BY message_id").fetchall()
        value=life.reclassify("personal",status["run_id"])
        self.assertEqual(value["phase"],"initial_review");self.assertEqual(self.states(),before)
        with self.store.connect() as db,db:
            self.assertEqual(categories,db.execute("SELECT message_id,category_id FROM message_category_assignments WHERE account_id='personal' ORDER BY message_id").fetchall())
        with self.assertRaises(ValueError):life.reclassify("personal",status["run_id"])
        with self.assertRaises(ValueError):life.tick("unknown")

    def test_failed_state_write_rolls_back_and_retry_is_safe(self):
        import sqlite3
        life=self.lifecycle();life.tick("personal");self.classify()
        with self.store.connect() as db,db:
            db.execute("CREATE TRIGGER reject_done BEFORE INSERT ON local_message_state BEGIN SELECT RAISE(ABORT,'injected failure'); END")
        with self.assertRaises(sqlite3.IntegrityError):life.tick("personal")
        self.assertEqual(self.states(),{})
        self.assertEqual(life.status("personal")["counts"]["pending"],4)
        with self.store.connect() as db,db:db.execute("DROP TRIGGER reject_done")
        self.assertEqual(life.tick("personal")["changed"],4)

    def test_api_account_boundary_and_reclassification_guard(self):
        from fastapi import FastAPI
        from fastapi.testclient import TestClient
        from email_agent.api.intelligence import register_intelligence_routes
        app=FastAPI();register_intelligence_routes(app,self.base.messages)
        with TestClient(app,client=("127.0.0.1",50000)) as client:
            self.assertEqual(client.get("/api/mail-lifecycle/personal").status_code,200)
            self.assertEqual(client.get("/api/mail-lifecycle/other").status_code,400)
            url="/api/mail-lifecycle/personal/reclassify"
            self.assertEqual(client.post(url,json={"run_id":"a"*32}).status_code,403)
            headers={"X-Email-Agent-Action":"message-management"}
            self.assertEqual(client.post(url,json={"run_id":"a"*32},headers=headers).status_code,409)
            self.assertEqual(client.post(url,json={"run_id":"invalid"},headers=headers).status_code,422)
            self.assertEqual(client.post(url,json={"run_id":"a"*32},headers={**headers,"Origin":"https://attacker.invalid"}).status_code,403)

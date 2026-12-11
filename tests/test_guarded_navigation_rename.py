"""A model can improve an approved title without rewriting membership policy."""
import json
import unittest
from copy import deepcopy
from email_agent.application.semantic_fit import contract,scope_contract,scope_hash
from email_agent.application.semantic_organizer import row_fingerprint
import test_organic_taxonomy as fixture

class GuardedNavigationRenameTests(unittest.TestCase):
    def setUp(self):
        self.case=fixture.OrganicTaxonomyTests();self.case.setUp();self.addCleanup(self.case.doCleanups)
        self.store=self.case.store;self.parent=self.case.classify_parent()
        self.node=next(c for c in self.store.model_catalog("personal",include_observed=False) if c["id"]==self.parent)
        self.store.enable_semantic_fit("personal")
        for node in (self.node,dict(self.node,name="Travel & Journeys")):
            self.store.save_scope_audit("personal",node,dict(contract=scope_contract(),qualified=True,coherent=True,navigation_level="root",reason="Fixture independent scope review"))
        with self.store.connect() as db,db:
            for row in self.store.snapshot("personal"):
                frame=deepcopy(row["semantic"])
                frame["semantic_fit"]=dict(contract=contract(),scope_hash=scope_hash(self.node),input_fingerprint=row_fingerprint(row),verdict="fit")
                db.execute("UPDATE semantic_frames SET payload=? WHERE account_id='personal' AND message_id=?",(json.dumps(frame),row["message_id"]))

    def rename(self,expected=None):
        rows=self.store.snapshot("personal")
        return self.store.retitle_discovered_category("personal",expected or self.node,"Travel & Journeys","Clearer general title for the unchanged approved purpose",rows,{"provider":"fixture","model":"fixture"})

    def test_verified_display_rename_preserves_classifications_and_valid_membership_proofs(self):
        before=self.store.snapshot("personal");decisions=[r["decision"] for r in before]
        self.assertTrue(all(self.store.frame_fit_verified(r,r["semantic"]) for r in before))
        self.rename()
        after=self.store.snapshot("personal")
        self.assertEqual(decisions,[r["decision"] for r in after])
        self.assertTrue(all(self.store.frame_fit_verified(r,r["semantic"]) for r in after))
        actual=next(c for c in self.store.model_catalog("personal",include_observed=False) if c["id"]==self.parent)
        self.assertEqual(actual["purpose"],self.node["purpose"])
        self.assertEqual(actual["name"],"Travel & Journeys")
        with self.store.connect() as db,db:
            self.assertGreater(db.execute("SELECT count(*) FROM semantic_frame_history WHERE account_id='personal' AND before_json!=after_json").fetchone()[0],0)

    def test_missing_new_scope_review_blocks_guarded_rename(self):
        with self.store.connect() as db,db:db.execute("DELETE FROM semantic_scope_audits WHERE scope_hash=?",(scope_hash(dict(self.node,name="Travel & Journeys")),))
        with self.assertRaises(ValueError):self.rename()
        self.assertEqual(next(c for c in self.store.catalog("personal") if c["id"]==self.parent)["name"],self.node["name"])

    def test_renaming_cannot_expand_the_approved_purpose(self):
        with self.assertRaises(ValueError):self.rename(dict(self.node,purpose="A newly invented broader purpose"))

    def test_root_merge_never_inherits_automatic_maintenance_authority(self):
        from email_agent.application.local_organization_agent import LocalOrganizationAgent
        self.store.enable_navigation_discovery("personal")
        self.assertFalse(LocalOrganizationAgent(self.case.engine,self.store)._supported("personal",dict(action="merge",source="maintenance",operations=[])))

    def test_root_display_rename_preserves_three_level_descendant_proofs(self):
        from unittest.mock import Mock,patch
        from email_agent.application.section_planning import CollectionSectionPlanner
        from email_agent.application.semantic_fit import SemanticFitService
        from email_agent.application.hybrid_ai import InferenceResult
        self.store.enable_navigation_discovery("personal")
        model=self.case.model();inference=Mock();inference.options.return_value=[model]
        def response(account,key,ids,system,data,schema,*args,**kwargs):
            value=self.case.plan_response(data)
            value["groups"][0]["name"]="Fixture level "+str(len(data["parent_path"])+1)
            value["groups"][0]["scope"]="Fixture recurring purpose under "+data["parent"]["name"]
            return InferenceResult(json.dumps(value),model.provider,model.model,{},.01),model
        inference.run.side_effect=response
        def verify(service,account,pairs,*args):
            proofs={}
            for row,node in pairs:
                self.store.save_scope_audit(account,node,dict(contract=scope_contract(),qualified=True,coherent=True,navigation_level=node["kind"],reason="Fixture scope"))
                proofs[row["message_id"],scope_hash(node)]=dict(contract=contract(),verdict="fit",scope_hash=scope_hash(node),input_fingerprint=row_fingerprint(row),reason="Fixture evidence")
            return proofs
        with patch.object(SemanticFitService,"verify",verify):
            for _ in range(2):
                self.assertEqual(CollectionSectionPlanner(self.case.work,self.case.engine,inference).step("personal","mistral")["applied"],1)
        self.rename()
        rows=self.store.snapshot("personal")
        self.assertTrue(all(self.store.frame_fit_verified(r,r["semantic"]) for r in rows))

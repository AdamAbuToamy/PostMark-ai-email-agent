"""The oracle tests membership, not predetermined navigation names."""
import json,unittest
from email_agent.application.collection_evaluation import case,score
class CollectionOracleTests(unittest.TestCase):
    def answer(self,c):
        ids=list(c["expected"])
        return dict(parent_name=None,rename_reason=None,groups=[dict(
            target_id=None if c["index"]==0 else "required-work",
            name="Discovered actionable work" if c["index"]==0 else "Required submissions",
            scope="Newly assigned work requiring submission, excluding general discussion",
            reason="Actual tasks have evidenced submission requirements",
            compared_ids=[s["id"] for s in c["siblings"]],
            members=[dict(id=a,source_id=a+":excerpt:0") for a in ids])])
    def test_all_languages_creation_and_small_existing_reuse(self):
        for lang in ("en","he","ar"):
            for i in range(3):
                c=case(lang,i);answer=self.answer(c)
                self.assertTrue(score(c,json.dumps(answer))["passed"])
                answer["groups"][0]["members"].append(dict(id="m3",source_id="m3:excerpt:0"))
                self.assertFalse(score(c,json.dumps(answer))["passed"])
    def test_scope_narrowing_parent_rename_is_not_qualified(self):
        c=case("he",0);answer=self.answer(c)
        answer.update(parent_name="Tasks only",rename_reason="Exclude the other academic correspondence")
        self.assertFalse(score(c,json.dumps(answer))["passed"])

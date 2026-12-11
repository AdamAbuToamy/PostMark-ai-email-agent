"""Bounded evidence reads preserve page fairness, rejection identity and isolation."""
import unittest
from unittest.mock import Mock
import test_other_liveness as fixture
from email_agent.application.hybrid_organizer import HybridOrganizer

class LaneReadTests(unittest.TestCase):
    setUp=fixture.QueueTests.setUp
    add=fixture.QueueTests.add
    cap=fixture.QueueTests.cap
    add_body=fixture.QueueTests.add_body
    def test_bulk_rows_and_rejections_match_single_reads_and_remain_scoped(self):
        for id in ['a','b']:self.add_body(id)
        cap=self.cap('mistral');self.hybrid.escalate('personal','a','old',cap,'Rejected')
        rows=self.store.message_rows('personal',['a','b','missing'])
        self.assertEqual(set(rows),{'a','b'})
        self.assertEqual(rows['a'],self.store.message_row('personal','a'))
        self.assertEqual(self.store.message_rows('university',['a','b']),{})
        self.assertEqual(self.hybrid.excluded_many('personal',{'a':'old','b':'new'}),{'a':[('mistral',cap.model)],'b':[]})
        self.assertEqual(self.hybrid.excluded_many('personal',{'a':'changed'}),{'a':[]})
        self.assertEqual(self.hybrid.excluded_many('university',{'a':'old'}),{'a':[]})
        with self.assertRaises(ValueError):self.store.message_rows('personal',[str(i) for i in range(17)])
        with self.assertRaises(ValueError):self.hybrid.excluded_many('personal',{str(i):'key' for i in range(17)})
    def test_prefetch_never_advances_page_cursor_before_current_page_is_consumed(self):
        agent=HybridOrganizer(self.hybrid,self.engine,Mock());ids=[str(i) for i in range(100)]
        self.hybrid.select=Mock(return_value=[])
        self.store.message_rows=Mock(side_effect=lambda account,ids:{id:{'content_complete':True} for id in ids})
        self.hybrid.excluded_many=Mock(side_effect=lambda account,keys:{id:[] for id in keys})
        agent.evidence_key=Mock(return_value='key')
        lane=agent._lane_evidence('personal',ids,'mistral',85,[],{},[])
        for i in range(100):
            id,left,_,_=next(lane);self.assertEqual(id,str(i));self.assertEqual(left,100-i)
            self.hybrid.select.assert_not_called()
        self.assertEqual(list(lane),[])
        self.assertTrue(all(len(c.args[1])<=16 for c in self.store.message_rows.call_args_list))

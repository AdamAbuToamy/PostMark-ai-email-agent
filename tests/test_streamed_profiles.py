import unittest,random,weakref
from collections import defaultdict
from email_agent.application.semantic_mail import discover_facets,stream_observed_profiles
class StreamedProfilesTests(unittest.TestCase):
 def test_matches_existing_profiles_across_categories_unknowns_and_custom_fields(self):
  random.seed(7);rows=[]
  for i in range(400):
   category=str(i%3)
   frame=dict(status=random.choice(["new","done",None,"unknown"]),message_type=random.choice(["assignment","invoice","notice"]),primary_intent="purpose",
    attributes={random.choice(["course","topic","channel"]):random.choice(["one","two","unknown",""]), "category_name":"ignored"})
   rows.append((category,frame))
  by_category=defaultdict(list)
  for category,frame in rows:by_category[category].append(frame)
  self.assertEqual(stream_observed_profiles(iter(rows)),{c:discover_facets(frames) for c,frames in by_category.items()})
 def test_stream_does_not_retain_message_frames(self):
  class Frame(dict):pass
  references=[]
  def rows():
   for i in range(200):
    frame=Frame(status=None,message_type="assignment",primary_intent="coursework",attributes={})
    references.append(weakref.ref(frame));yield "education",frame
    self.assertLessEqual(sum(r() is not None for r in references),2)
  result=stream_observed_profiles(rows())
  self.assertEqual(result["education"],dict(dimension="message_type",labels={"assignment":"assignment"},source="observed_attributes"))
 def test_empty_stream_and_small_groups_preserve_thresholds(self):
  self.assertEqual(stream_observed_profiles(iter(())),{})
  rows=[("a",dict(status="new",message_type="notice",primary_intent="one",attributes={}))]
  self.assertEqual(stream_observed_profiles(rows)["a"]["dimension"],None)

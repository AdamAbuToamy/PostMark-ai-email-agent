"""Legacy document-section compatibility; organic review uses collection planning."""
from collections import defaultdict
from email_agent.domain.document_types import document_type
from email_agent.application.hybrid_ai import ModelCapability,message_languages
from email_agent.application.semantic_organizer import row_fingerprint

class VerifiedSectionDiscovery:
    def __init__(self,work,organizer):self.work,self.organizer=work,organizer
    def step(self,account):
        if not self.organizer.store.canonical_mode() or not self.organizer.store.local_policy(account)['enabled']:return dict(proposed=0)
        # Legacy snapshots remain readable, but this deterministic writer must
        # never participate in a fresh, model-discovered account taxonomy.
        if self.organizer.store.rebuild(account):
            self.organizer.propose_categories(account)
            return dict(proposed=0,automatically_published=0,operations_applied=0,source='collection_planner_required',inference_requests=0)
        reconcile=getattr(self.work,'reconcile_dimensions',None)
        if callable(reconcile):reconcile(account)
        self.organizer.propose_categories(account)
        roots=self.organizer.store.root_ids(account)
        models={(m['provider'],m['model']):ModelCapability(**m['payload']) for m in self.work.models()}
        groups=defaultdict(list)
        for item in self.organizer.store.section_observations(account):
            frame=item['frame'];kind=document_type((frame.get('dimensions') or {}).get('document_type'))
            if frame.get('taxonomy_policy')=='organic-taxonomy-3':continue
            if item['parent_id'] not in roots or not kind or kind.casefold() in ('unknown','other','message','notification','update','correspondence','conversation'):continue
            if not frame.get('quality_verified') or not frame.get('evidence') or not any(e.get('field')=='excerpt' for e in frame['evidence']):continue
            cap=models.get((frame.get('provider',frame.get('source')),frame.get('model')))
            if not frame.get('document_quality_verified') and not cap:continue
            groups[item['parent_id'],kind].append(item)
        proposed=0
        for (parent,kind),items in groups.items():
            if len(items)<3:continue
            rows=self.organizer.store.message_rows(account,[i['message_id'] for i in items[:16]])
            valid=[]
            for row in rows.values():
                frame=row.get('semantic') or {};cap=models.get((frame.get('provider',frame.get('source')),frame.get('model')))
                languages=message_languages(row['body'])
                verified=frame.get('document_quality_verified') or cap and all(cap.task_quality.get(lang,{}).get('document',0)>=.9 for lang in languages)
                if verified and row['input_fingerprint']==row_fingerprint(row) and row['decision']['source']!='manual' and row['content_complete']:valid.append(row)
            if len(valid)<3:continue
            name=kind.replace('_',' ').strip().capitalize()[:60]
            try:
                self.organizer.propose_change(account,dict(action='create',name=name,parent_id=parent,sources=[],message_ids=[r['message_id'] for r in valid],dimension=None,reason='Recurring verified document evidence within one primary category',supporting_count=sum({(i['frame'].get('dimensions') or {}).get('document_type'):i.get('cluster_size',len(items)) for i in items}.values())),source='verified_evidence',rows=valid)
                proposed+=1
            except ValueError:continue
            if proposed>=4:break
        from email_agent.application.local_organization_agent import LocalOrganizationAgent
        applied=LocalOrganizationAgent(self.organizer,self.organizer.store).step(account)
        completed={r.get('proposal_id') for r in applied.get('results',[])}
        published=sum(any(op.get('kind')=='create' for op in p['payload'].get('operations',[])) for p in self.organizer.store.proposals(account) if p['id'] in completed)
        return dict(proposed=proposed,automatically_published=published,operations_applied=applied.get('applied',0),source='persisted_verified_evidence',inference_requests=0)

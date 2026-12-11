"""Lossless request-local identifiers; stored meanings and evidence stay unchanged."""
from copy import deepcopy
import json

FIELDS=frozenset(('id','root_id','relationship_id','purpose_id','parent_id','concept_id',
    'nearest_root_id','target_root_id','root_ids','scope_review_targets',
    'reserved_root_ids','rejected_root_merges','tag_catalog_root_ids','icon_review_targets','reanalyse_purpose_ids','tag_ids','pending_root_merges'))

def identifiers(context):
    result={value['id']:'r'+str(i) for i,value in enumerate(context.get('roots',[]))}
    for i,value in enumerate(context.get('tags',[])):
        owner=result.get(value.get('root_id'))
        result[value['id']]='t'+owner[1:]+'_'+str(i) if owner else 'tx_'+str(i)
    return result

def _translate(value,mapping,field=None):
    if isinstance(value,dict):return {k:_translate(v,mapping,k) for k,v in value.items()}
    if isinstance(value,list):return [_translate(v,mapping,field) for v in value]
    if isinstance(value,str) and field in FIELDS:return mapping.get(value,value)
    return value

def encode(data,schema,context):
    mapping=identifiers(context)
    data=_translate(data,mapping)
    # Packed tag rows explicitly declare their columns; prose columns are never rewritten.
    columns=data.get('tag_columns')
    if columns:
        for group in data['tag_groups']:
            group['tags']=[[_translate(v,mapping,key) for key,v in zip(columns,row)] for row in group['tags']]
    def enums(value):
        if isinstance(value,list):return [enums(v) for v in value]
        if isinstance(value,dict):return {k:[mapping.get(v,v) if isinstance(v,str) else v for v in x] if k=='enum' else enums(x) for k,x in value.items()}
        return value
    data['identity_encoding']='request-local-root-tags-2'
    return data,enums(deepcopy(schema))

def expand_response(raw,context):
    if not isinstance(raw,str) or len(raw)>50000:return raw
    try:value=json.loads(raw)
    except (ValueError,TypeError):return raw
    inverse={v:k for k,v in identifiers(context).items()}
    return json.dumps(_translate(value,inverse),ensure_ascii=False)

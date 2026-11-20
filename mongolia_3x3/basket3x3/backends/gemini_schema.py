"""Small JSON schemas accepted by Gemini structured output; application validates again."""
from ..review import FIELDS


def obj(properties):return {'type':'object','properties':properties,'required':list(properties),'additionalProperties':False}
def array(items):return {'type':'array','items':items}
TEXT={'type':'string'}
NUMBER={'type':'number'}
BOOL={'type':'boolean'}
VALUE={'anyOf':[TEXT,NUMBER,BOOL,{'type':'null'}]}


INITIAL_FIELDS={
    'possession':['primary_action','action_sequence','dribble_move','ending','points','complete'],
    'shot':['player','value','zone','shot_type','dribble_move','pressure','result','game_clock','shot_clock_s'],
}


def field_schema(correction=False,second_pass=False,kind=None):
    names=sorted(set(FIELDS['possession'])|set(FIELDS['shot'])) if correction else INITIAL_FIELDS[kind]
    properties=dict(field_name={'type':'string','enum':names},
        suggested_value=VALUE,evidence_start_s=NUMBER,evidence_end_s=NUMBER,observable_evidence=TEXT,
        alternative_label=VALUE,uncertainty_reason=TEXT,needs_review={'type':'boolean','enum':[True]})
    if correction:
        properties.update(kind={'type':'string','enum':['possession','shot']},record_id=TEXT)
        if second_pass:properties['candidate_evidence']=array(obj(dict(label=VALUE,evidence=TEXT,missing_evidence=TEXT)))
    return obj(properties)


def response_schema(mode,second_pass=False,duration=None,categories=None):
    schema=_response_schema(mode,second_pass)
    if categories:
        if mode=='initial':
            possession=schema['properties']['possessions']['items']
            fields=[possession['properties']['fields'],possession['properties']['shots']['items']['properties']['fields']]
            sequence=array(obj(dict(move={'type':'string','enum':list(categories['dribble_move'])},video_s={'type':['number','null']})))
            possession['properties']['dribble_sequence']=sequence
            possession['required'].append('dribble_sequence')
        else:fields=[schema['properties']['suggestions']]
        for field in fields:
            template=field['items']
            names=template['properties']['field_name']['enum']
            variants=[]
            for name,options in categories.items():
                if name in names:
                    props=dict(template['properties'],field_name={'type':'string','enum':[name]},
                               suggested_value={'type':'string','enum':list(options)})
                    variants.append(obj(props))
            others=[name for name in names if name not in categories]
            variants.append(obj(dict(template['properties'],field_name={'type':'string','enum':others})))
            field['items']={'anyOf':variants}
    def bounds(node):
        for name,value in node.get("properties",{}).items():
            if name in ("start_s","end_s","video_s","evidence_start_s","evidence_end_s") and duration is not None:
                node["properties"][name]=dict(value,minimum=0,maximum=duration)
            bounds(value)
        for child in node.get("anyOf",[]):bounds(child)
        if "items" in node:bounds(node["items"])
    bounds(schema)
    return schema


def _response_schema(mode,second_pass=False):
    if mode=='correction':return obj(dict(suggestions=array(field_schema(True,second_pass))))
    interval={'type':['array','null'],'items':NUMBER,'minItems':2,'maxItems':2}
    shot=obj(dict(video_s={'type':['number','null']},release_interval=interval,outcome_interval=interval,attempt_kind={'type':'string','enum':['field_goal','free_throw','unknown']},waved_off={'type':['boolean','null']},observable_evidence=TEXT,fields=array(field_schema(kind='shot'))))
    possession=obj(dict(start_s=NUMBER,end_s=NUMBER,starts_before_clip=BOOL,ends_after_clip=BOOL,start_obscured=BOOL,end_obscured=BOOL,
        team_evidence=TEXT,live_status={'type':'string','enum':['live','replay','unknown','interrupted']},
        observable_evidence=TEXT,fields=array(field_schema(kind='possession')),shots=array(shot)))
    shot['properties']['fields']['description']='Required entries, exactly once each: shot_type, dribble_move, result. Use unknown with evidence when uncertain.'
    possession['properties']['fields']['description']='Required entries, exactly once each: primary_action, action_sequence, dribble_move, ending, points, complete. Use null for unknown numbers or completeness. Use unknown with evidence when uncertain.'
    return obj(dict(possessions=array(possession),clip_observations=TEXT))

"""Streamlit second-pass UI. Model proposals are never treated as confirmed labels."""
import json
from pathlib import Path
import pandas as pd
import streamlit as st
import streamlit.components.v1 as components
from .review import FIELDS, NUMBERS, ENUMS, queue, import_csvs
from .schema import primary_action
from .accuracy_ui import backend_panel, reference_panel
from .pilot_ui import pilot_panel, initial_panel
from .video import review_bounds, review_clip, review_player_html, inspect_video, frame_index


def second_pass(store, game):
    gid=game['id'];prefix=f'review_{gid}_'
    st.subheader('Second-pass annotation review')
    context=backend_panel(store,game,prefix)
    pilot_panel(store,game,prefix)
    initial_panel(store,game,prefix)
    reference_panel(store,game,prefix)
    entries=queue(store,gid)
    a,b,c=st.columns(3)
    a.metric('Unresolved records',len(entries))
    b.metric('Fields / flags remaining',sum(len(e['flags']) for e in entries))
    c.metric('Suspected missing shots',sum(any(f['field']=='missing_shot' for f in e['flags']) for e in entries))
    st.caption('Unknown labels remain unresolved, including those explicitly kept unknown. Field confirmation does not verify a record. Suspected missing shots require video evidence and explicit entry in the shot editor.')
    with st.expander('Use existing possession and shot CSVs'):
        pp=st.text_input('Possession CSV path','',key=prefix+'pcsv')
        sp=st.text_input('Shot CSV path','',key=prefix+'scsv')
        st.caption('A database and CSV backup is created first. Identical IDs are retained; conflicting labels or invalid files block the entire import.')
        if st.button('Validate and import CSVs',key=prefix+'import'):
            try:
                result=import_csvs(store,gid,pp,sp)
                st.session_state[prefix+'intake']=result
                if not any(i['level']=='error' for i in result['issues']):st.rerun()
            except (ValueError,OSError) as e:st.error(str(e))
        if prefix+'intake' in st.session_state:st.json(st.session_state[prefix+'intake'])
    if not entries:
        if not store.records(gid,'possession'):st.info('No annotation records yet. Run the Gemini pilot for initial proposals or add evidence-backed boundaries manually; pending proposals are reviewed separately above.')
        else:st.success('No unresolved records in this match. Record status has not been changed automatically.')
        return
    options=[f"{e['kind']}:{e['id']}" for e in entries];key=prefix+'selected'
    if st.session_state.get(key) not in options:st.session_state[key]=options[0]
    left,right=st.columns(2)
    if left.button('Previous unresolved',key=prefix+'previous'):
        st.session_state[key]=options[(options.index(st.session_state[key])-1)%len(options)]
    if right.button('Next unresolved',key=prefix+'next'):
        st.session_state[key]=options[(options.index(st.session_state[key])+1)%len(options)]
    selected=st.selectbox('Review queue',options,key=key)
    item=entries[options.index(selected)]
    row=next(r for r in store.records(gid,item['kind']) if r['id']==item['id'])
    parent=next((p for p in store.records(gid,'possession') if p['id']==item['possession_id']),None)
    st.dataframe(pd.DataFrame(item['flags']),hide_index=True,width='stretch')
    st.write('Current annotation',row)
    # Connect queue navigation to the existing explicit annotation editors.
    if st.session_state.get(prefix+'last_selected') != selected:
        st.session_state['p_select']=parent['id'] if parent else '+ New'
        st.session_state['s_select']=row['id'] if item['kind']=='shot' else '+ New'
        st.session_state[prefix+'last_selected']=selected
    path=Path(game.get('video_path') or '__missing__')
    bounds=review_bounds(parent,game['duration_s'],context) if parent else (0.,min(6.,game['duration_s']))
    if path.is_file() and parent:
        start,end=bounds
        st.caption(f'Original file context: {start:.3f}–{end:.3f} s. {context:g} seconds before and after, clamped to file boundaries. Evidence timestamps always use the original file.')
        if st.checkbox('Play continuous review clip',key=prefix+'play'):
            try:
                with st.spinner('Preparing continuous clip from the original video…'):
                    clip=review_clip(path,start,end)
                meta=game.get('video_metadata') or inspect_video(path)
                components.html(review_player_html(clip,start,end,meta['fps']),height=570)
                st.caption('Browser frame seeks can vary by codec. Use the original-frame controls below for exact decoded frame indices.')
            except (ValueError,OSError) as e:st.error(str(e))
        with st.expander('Original-video frame stepping'):
            meta=game.get('video_metadata') or inspect_video(path);fps=meta['fps']
            lo=max(0,int(start*fps));hi=min(meta['frames']-1,int(end*fps))
            fk=prefix+selected+'_frame'
            frame=st.number_input('Original frame index',min_value=lo,max_value=hi,value=lo,step=1,key=fk)
            left,right=st.columns(2)
            def move(delta):st.session_state[fk]=max(lo,min(hi,st.session_state[fk]+delta))
            left.button('Previous original frame',on_click=move,args=(-1,),key=prefix+'prevframe')
            right.button('Next original frame',on_click=move,args=(1,),key=prefix+'nextframe')
            if st.checkbox('Show decoded frame',key=prefix+'showframe'):
                try:st.image(frame_index(path,frame),caption=f'Original frame {frame}; {frame/fps:.3f} s')
                except ValueError as e:st.error(str(e))
    else:st.info('Original game video is unavailable. Evidence review requires the registered local file.')
    st.subheader('Field-level review and separate suggestions')
    fields=FIELDS[item['kind']]
    field=st.selectbox('Field to review',fields,key=prefix+selected+'_field')
    st.write('Original/current label:',primary_action(row) if field=='primary_action' else row.get(field))
    states=[r for r in store.field_reviews(gid) if r['kind']==item['kind'] and r['id']==item['id']]
    if states:st.dataframe(pd.DataFrame(states),hide_index=True,width='stretch')
    proposals=[p for p in store.suggestions(gid) if p['kind']==item['kind'] and p['id']==item['id'] and p['field']==field]
    for proposal in proposals:
        with st.expander(f"Suggestion {proposal['seq']} · {proposal['status']} · {proposal.get('backend_version','manual')}",expanded=proposal['status']=='pending'):
            st.write(dict(original=proposal['baseline'],suggested=proposal['value'],alternative=proposal.get('alternative_label'),
                          uncertainty=proposal.get('uncertainty_reason'),needs_review=proposal.get('needs_review',True)))
            st.caption(f"Evidence {proposal['evidence']['start_s']:.3f}–{proposal['evidence']['end_s']:.3f}s: {proposal['evidence']['note']}")
            if proposal.get('disagreement'):st.warning('Model passes disagree. Human review is required.')
            if proposal.get('candidate_evidence'):st.write(proposal['candidate_evidence'])
            st.caption(f"Method: {proposal['evidence']['method']} · Pass {proposal.get('pass_number','manual')} · {proposal.get('analysis_timestamp','')}")
    with st.form(prefix+selected+field+'_reviewform'):
        reviewer=st.text_input('Reviewer name')
        left,right=st.columns(2)
        evidence_start=left.number_input('Evidence start: original seconds',0.,float(game['duration_s']),float(parent['start_s']) if parent else 0.)
        evidence_end=right.number_input('Evidence end: original seconds',0.,float(game['duration_s']),float(parent['end_s']) if parent else min(1.,game['duration_s']))
        note=st.text_area('What is visible in the continuous video? Include uncertainty.')
        watched=st.checkbox('I reviewed this continuous video interval')
        action=st.selectbox('Review decision',['Save separate suggestion','Edit field','Confirm current label','Keep unknown / incomplete','Accept selected suggestion','Reject selected suggestion'])
        pending=[p['seq'] for p in proposals if p['status']=='pending']
        proposal_id=st.selectbox('Pending suggestion',pending or [None])
        value=st.text_input('Suggested label (blank stays unknown; true/false for completeness)')
        source='reviewer'
        submitted=st.form_submit_button('Save field review')
    if submitted:
        try:
            if not watched:raise ValueError('Review the continuous video before recording a decision')
            if not path.is_file():raise ValueError('Original video is unavailable')
            args=(gid,item['kind'],item['id'],field)
            if action in ('Save separate suggestion','Edit field'):
                if field in NUMBERS:parsed=None if not value.strip() else float(value)
                elif field=='complete':
                    if value.lower() not in ('true','false',''):raise ValueError('Use true, false or blank')
                    parsed=None if not value else value.lower()=='true'
                else:parsed=value.strip() or ('unknown' if field in ENUMS else '')
                if action=='Edit field':store.review_field(*args,'edited',evidence_start,evidence_end,reviewer,note,row['revision'],edited_value=parsed)
                else:store.add_suggestion(*args,parsed,evidence_start,evidence_end,reviewer,note,source)
            else:
                status={'Confirm current label':'confirmed','Keep unknown / incomplete':'kept_unknown','Accept selected suggestion':'accepted','Reject selected suggestion':'rejected'}[action]
                store.review_field(*args,status,evidence_start,evidence_end,reviewer,note,row['revision'],proposal_id if status in ('accepted','rejected') else None)
            st.rerun()
        except (ValueError,TypeError) as e:st.error(str(e))

from collections import defaultdict
from pathlib import Path
import hashlib

import pandas as pd
import streamlit as st
from .categories import snapshot
from .plays import eligible,export_rows,commit_edits,quick_values,undo_edits
from .result_review import observations
from .video import review_clip


def describe(s):
    shooter='#'+s['jersey_number'] if s.get('jersey_number') else s['player']
    return f"{shooter} · {s['shot_type'].replace('_',' ')}"


def plays_panel(store,game):
    gid=game['id'];plays,shots=export_rows(store,gid)
    st.subheader('Plays')
    from .film_review_ui import film_review_panel
    film, film_attempts = film_review_panel(store,game,plays,shots)
    if not plays:
        st.info('Open Analyze to inspect the footage, or use More review tools to add a possession.');return
    linked=defaultdict(list)
    for s in sorted(shots,key=lambda s:s['video_s']):linked[s['possession_id']].append(s)
    from .review import validate_bundle
    problems=defaultdict(list)
    shot_parent={s['id']:s['possession_id'] for s in shots}
    for finding in validate_bundle(game,plays,shots):
        pid=shot_parent.get(finding['id']) if finding['kind']=='shot' else finding['id']
        problems[pid].append(finding)
    pending=observations(store,gid)
    byid={p['id']:p for p in plays}
    left,right=st.columns([3,2])
    with left:
        order=st.selectbox('Sort plays',['Video time','Play points · highest first','Play points · lowest first'],key='order_'+gid)
        filter_by=st.selectbox('Show plays',['Mongolia possessions' if 'Mongolia' in game['team'] else 'Team possessions','Needs attention','Free throws','Scoring conflicts','Missing shot outcomes','Replays','Excluded plays'],key='filter_'+gid)
        rows=[]
        for p in plays:
            if (p['status']=='excluded')!=(filter_by=='Excluded plays'):continue
            if p['status']!='excluded' and (p.get('live_status')=='replay')!=(filter_by=='Replays'):continue
            rid=p['id'];ss=[s for s in linked[rid] if eligible(s) or filter_by=='Replays']
            missing=any(s['result']=='unknown' for s in ss) or (not ss and p['ending'] in ('made_basket','defensive_rebound'))
            if filter_by=='Free throws' and not any(s['attempt_kind']=='free_throw' for s in ss):continue
            if filter_by=='Scoring conflicts' and not p['scoring_conflict']:continue
            if filter_by=='Missing shot outcomes' and not missing:continue
            suggestion=pending.get(('possession',rid),{}).get('primary_action',{})
            issue=('Two scoring records disagree' if p['scoring_conflict'] else 'Shot outcome unclear' if missing and ss else
                   'No linked shot' if not ss and p['ending']!='turnover' else 'Play total open' if p['play_points'] is None else '')
            if missing and not p['scoring_conflict']:
                reasons=[pending.get(('shot',s['id']),{}).get('result',{}).get('uncertainty_reason','') for s in ss if s['result']=='unknown']
                issue=next((reason for reason in reasons if reason),issue)
            findings=problems[rid]
            critical=next((f for f in findings if f['level']=='error' or f['field'] in ('team','duplicate_event')),None)
            if critical:issue=critical['message']
            candidate=suggestion.get('candidate_label',suggestion.get('value'))
            hint=(f"Gemini: {candidate} · {suggestion.get('uncertainty_reason') or suggestion.get('observable_evidence','')}" if candidate and candidate!=p['primary_action'] else '')
            excluded = [s for s in linked[rid] if s.get('exclusion_reason') and s.get('status')=='excluded']
            if excluded and not ss:
                issue = excluded[0]['exclusion_reason']
            if filter_by=='Replays':
                issue = 'Replay · excluded from live statistics'
            if filter_by=='Needs attention' and not (issue or hint or findings):continue
            if not issue and findings:issue=findings[0]['message']
            rows.append({'id':rid,'Play ID':p['play_id'],'Video time':f"{p['start_s']:.2f}–{p['end_s']:.2f}",
                'Attack':p['primary_action'],'Shooter and shot':describe(ss[0]) if len(ss)==1 else f'{len(ss)} attempts',
                'Result':ss[0]['result'] if len(ss)==1 else None,'Shot points':ss[0]['awarded_points'] if len(ss)==1 else None,
                'Play points':p['play_points'],'Suggestion or issue':issue or hint,'priority':4 if critical else 3 if p['scoring_conflict'] else 2 if missing else int(bool(issue or hint))})
        rows.sort(key=lambda r:(r['Play points'] is None if order!='Video time' else False,
            ((r['Play points'] or 0)*(-1 if 'highest' in order else 1)) if order!='Video time' else 0,byid[r['id']]['start_s'],r['id']))
        if not rows:st.info('No plays match this filter.');return
        ids=[r['id'] for r in rows];selection='play_'+gid
        if st.session_state.get(selection) not in ids:st.session_state[selection]=ids[0]
        table='playlist_'+gid+hashlib.sha256(repr(ids).encode()).hexdigest()[:12]
        def choose():
            indices=st.session_state[table]['selection']['rows']
            if indices:st.session_state[selection]=ids[indices[0]]
        st.dataframe(pd.DataFrame(rows).drop(columns=['id','priority']),width='stretch',height=480,hide_index=True,
                     key=table,on_select=choose,selection_mode='single-row')
        selected=st.selectbox('Selected play',ids,format_func=lambda rid:byid[rid]['play_id'],key=selection)
        def next_issue():
            index=ids.index(st.session_state[selection])
            ordered=rows[index+1:]+rows[:index+1]
            if any(r['priority'] for r in ordered):st.session_state[selection]=max(ordered,key=lambda r:r['priority'])['id']
        st.button('Next issue',on_click=next_issue,key='issue_'+gid)
    p=byid[selected];ss=[s for s in linked[selected] if eligible(s) or filter_by=='Replays']
    with right:
        st.markdown('### '+p['play_id'])
        st.caption(f"Original video {p['start_s']:.2f}–{p['end_s']:.2f} s")
        if selected in film:
            st.info('Film review · '+film[selected]['comment'])
        elif p.get('film_comment'):
            st.info('Film review · '+p['film_comment'])
        elif linked[selected] and not ss:
            for item in linked[selected]:
                if item.get('exclusion_reason'):st.caption(item['exclusion_reason'])
        if p.get('live_status')=='replay':
            st.info('Broadcast replay · excluded from live play statistics.')
        if problems[selected]:
            with st.expander('Basketball checks for this play'):
                st.dataframe(problems[selected],hide_index=True)
        import json
        folder=Path('outputs/tracking')/hashlib.sha256(gid.encode()).hexdigest()[:20]
        for path in sorted(folder.glob('*.json')):
            report=json.loads(path.read_text())
            if selected in report.get('possession_ids',[]) and report.get('status')=='complete':
                preview=folder/report['run']/'tracking.mp4'
                if preview.is_file() and st.toggle(f"Watch tracked interval · {report['start_s']:g}–{report['end_s']:g} s",key='tracked_'+gid+path.stem):
                    st.video(str(preview))
        tracks=p.get('attack_tracks') or p.get('attack_track_drafts')
        if tracks:
            with st.expander('Linked player tracks'):
                st.json(tracks)
        prefix=gid+selected
        extra=st.toggle('More footage',key='wide_'+prefix)
        margin=10 if extra else 3
        if Path(game.get('video_path') or '').is_file():
            try:
                clip=review_clip(game['video_path'],max(0,p['start_s']-margin),min(game['duration_s'],p['end_s']+margin))
                replay=st.button('Replay',key='replay_'+prefix)
                if replay:st.session_state['video_nonce']=1+st.session_state.get('video_nonce',0)
                with st.container(key='video_'+prefix+str(st.session_state.get('video_nonce',0))):
                    st.video(str(clip),autoplay=replay)
            except (ValueError,OSError) as exc:st.error(str(exc))
        if p['play_points'] is None and p['known_points'] is not None:st.write(f"{p['known_points']:g} known points · play total open")
        attempt=None
        if ss:
            options={s['id']:s for s in ss}
            aid=st.selectbox('Attempt',list(options),format_func=lambda k:f"{options[k]['video_s']:.2f} s · {describe(options[k])}",key='attempt_'+prefix)
            attempt=options[aid]
            from .reconciliation import attempt_evidence
            evidence=attempt_evidence(attempt,store.suggestions(gid))
            if evidence:
                with st.expander('Compare observations for this attempt'):
                    for field in evidence:
                        st.write(field['field']+' · '+('conflicting observations' if field['disagreement'] else 'saved evidence'))
                        st.dataframe(field['observations'],hide_index=True)
            observation = film_attempts.get(aid)
            if observation and observation['comment'] != film.get(selected, {}).get('comment'):
                st.info(observation['finding']+' · '+observation['comment'])
            if len(ss)>1:
                with st.expander('Attempts in release order',expanded=True):
                    st.table([dict(Shooter=describe(s),Release=s['video_s'],Location=s['zone'],Result=s['result'],Points=s['awarded_points']) for s in ss])
        if p['status']=='excluded':
            st.info(p.get('exclusion_reason') or 'Excluded from team statistics.')
            if st.button('Restore to plays',key='restore_'+prefix):
                try:
                    commit_edits(store,gid,[('possession',p,{'status':'draft','exclusion_reason':''})]);st.rerun()
                except ValueError as exc:st.error(str(exc))
            return
        if st.button('Exclude opponent possession',key='opponent_'+prefix):
            try:
                commit_edits(store,gid,[('possession',p,{'status':'excluded','exclusion_reason':'Opponent possession'})]);st.rerun()
            except ValueError as exc:st.error(str(exc))
        key=prefix+str(p['revision'])+(attempt['id']+str(attempt['revision']) if attempt else '')
        with st.form('quick_'+key):
            actions=list(dict.fromkeys([*snapshot(store)['definitions']['primary_action'],p['primary_action']]))
            attack=st.selectbox('Attack tactic',actions,format_func=lambda x:x.replace('_',' ').capitalize(),index=actions.index(p['primary_action']),key='attack_'+key)
            release=None
            if not attempt:
                release=st.number_input('Add observed attempt at original second',min_value=float(p['start_s']),max_value=float(p['end_s']),value=None,key='newrelease_'+key)
            if attempt or not ss:
                base=attempt or dict(shot_type='unknown',zone='unknown',result='unknown')
                decision=st.selectbox('Shot correction',['Keep current','Made 1','Made 2','Miss','Free throw made','Free throw missed'],key='decision_'+key)
                types=list(dict.fromkeys([*snapshot(store)['definitions']['shot_type'],base['shot_type']]))
                finish=st.selectbox('Shot mechanics',types,format_func=lambda x:x.replace('_',' ').capitalize(),index=types.index(base['shot_type']),key='finish_'+key)
                from .schema import ZONES
                zone=st.selectbox('Location at release',ZONES,format_func=lambda x:x.replace('_',' ').capitalize(),index=ZONES.index(base['zone']),key='zone_'+key)
                jersey=st.text_input('Shooter jersey (blank if unknown)',value=base.get('jersey_number',''),key='jersey_'+key)
            points=st.number_input('Independently observed play points',min_value=0,value=int(p['points']) if p.get('points') is not None else None,key='total_'+key)
            if st.form_submit_button('Save play'):
                changes={k:v for k,v in dict(primary_action=attack,points=points).items() if p.get(k)!=v}
                updates=[('possession',p,changes)]
                if not attempt and release is not None:
                    from .initial import skeleton,_id
                    attempt=dict(skeleton('shot',_id(gid,'shot',release),release,parent=selected),revision=0,annotator='Human · play review')
                if not attempt and decision!='Keep current':
                    st.error('Enter the observed release time to attach this attempt.');return
                if attempt:
                    values=quick_values(attempt,decision)
                    if finish!=attempt['shot_type'] and not decision.startswith('Free throw'):values['shot_type']=finish
                    if zone!=attempt.get('zone') and not decision.startswith('Free throw'):values['zone']=zone
                    if jersey!=attempt.get('jersey_number',''):values.update(jersey_number=jersey.strip(),player='#'+jersey.strip() if jersey.strip() else 'unknown')
                    if attempt['revision']==0:values['status']='draft'
                    updates.append(('shot',attempt,values))
                try:
                    undo=commit_edits(store,gid,updates)
                    if undo:st.session_state['undo_'+prefix]=undo
                    st.session_state['notice']=p['play_id']+' saved';st.rerun()
                except ValueError as exc:st.error(str(exc))
        if st.session_state.get('undo_'+prefix) and st.button('Undo last save',key='undo_btn_'+prefix):
            try:
                undo_edits(store,gid,st.session_state['undo_'+prefix]);del st.session_state['undo_'+prefix];st.rerun()
            except ValueError as exc:st.error(str(exc))
        with st.expander('Gemini evidence and original records'):
            evidence_ids={selected,*[s['id'] for s in linked[selected]]}
            observations_for_play=[s for s in store.suggestions(gid) if s['id'] in evidence_ids]
            st.json({'play':p,'attempts':linked[selected],'observations':observations_for_play},expanded=False)
            if st.checkbox('Show original Gemini responses',key='raw_'+prefix):
                runs=store.audit_rows('analysis_runs',gid)
                source_ids={r.get('ai_run_id') for r in [p,*linked[selected]]}|{s.get('run_id') for s in observations_for_play}
                source_ids.update(r.get('original_run_id') for r in runs if r.get('run_id') in source_ids)
                outputs=[dict(run=r.get('run_id'),source_interval=r.get('media',{}),response=r.get('provider',{}).get('raw_response') or r['returned_response'])
                         for r in runs if r.get('run_id') in source_ids and ('returned_response' in r or r.get('provider',{}).get('raw_response'))]
                if outputs:st.json(outputs,expanded=False)
                else:st.caption('No original response retained for this play.')
        if attempt and (attempt['result']=='unknown' or (attempt.get('attempt_kind')!='free_throw' and attempt['zone']=='unknown')):
            from .shot_context import context_panel
            context_panel(store,game,p,attempt)

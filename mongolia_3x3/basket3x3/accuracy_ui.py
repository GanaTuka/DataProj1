"""Backend settings and human reference-set tools used by the existing review screen."""
import os
import pandas as pd
import streamlit as st
from .inference import Sampling, analyze_possession
from .config import GEMINI_BACKEND
from .backends.gemini import readiness
from .evaluation import LABELS, CASES, add_reference, evaluate


def backend_panel(store,game,prefix):
    from .definitions import POLICY
    with st.expander('Operational label definitions'):
        st.text(POLICY)
    with st.expander('AI backend and temporal sampling'):
        configured=bool(os.environ.get('BASKET3X3_BACKEND'))
        if os.environ.get('BASKET3X3_BACKEND')==GEMINI_BACKEND:configured=readiness()['ready']
        st.caption('Backend: '+(os.environ.get('BASKET3X3_BACKEND') or 'not configured — no AI video inference available'))
        st.caption('Every proposal requires human review. Whole-possession video is preferred. Frame backends locate candidates coarsely, then analyze denser chronological samples. No automatic acceptance.')
        context=st.number_input('Context before and after (seconds)',0.,30.,3.,key=prefix+'context')
        coarse=st.number_input('Coarse frames per second',.1,30.,1.,key=prefix+'coarse')
        dense=st.number_input('Dense frames per second',1.,120.,12.,key=prefix+'dense')
        radius=st.number_input('Dense event radius (seconds)',.1,10.,.75,key=prefix+'radius')
        cap=st.number_input('Maximum frames per request',2,4096,192,key=prefix+'cap')
        ps=store.records(game['id'],'possession')
        pid=st.selectbox('Possession for AI analysis',[p['id'] for p in ps] or [None],key=prefix+'analyze_pid')
        if not ps:st.info('This match has no possession boundaries yet. Mark them from the original video using the possession editor, or import this match’s existing CSVs. Use the Gemini pilot below to request pending initial event proposals. Human video review is required before creating annotation records.')
        st.caption('This existing correction action may make two generation requests. For the one-request pilot, use Run pilot below.')
        if st.button('Run evidence analysis and targeted second pass',disabled=not configured or not ps,key=prefix+'run'):
            try:
                with st.spinner('Executing configured inference backend…'):
                    result=analyze_possession(store,game['id'],pid,Sampling(context,coarse,dense,radius,cap))
                st.session_state[prefix+'run_result']=result;st.rerun()
            except Exception as exc:st.error(f'Analysis failed; no confirmed labels changed: {exc}')
        runs=store.audit_rows('analysis_runs',game['id'])
        if runs:st.json(runs[-1],expanded=False)
    return context


def reference_panel(store,game,prefix):
    with st.expander('Human reference set and accuracy evaluation'):
        st.caption('Select examples covering each case. Labels are stored separately from annotations. Predictions are frozen at selection; references are never sent to the inference backend. Leave prediction blank to collect references only; these will not be counted as evaluated examples.')
        kind=st.selectbox('Reference record type',['possession','shot'],key=prefix+'ref_kind')
        rows=store.records(game['id'],kind)
        if rows:
            rid=st.selectbox('Reference record',[r['id'] for r in rows],key=prefix+'ref_id')
            fields=['primary_action','dribble_move','ending'] if kind=='possession' else ['shot_type','dribble_move','result']
            field=st.selectbox('Reference field',fields,key=prefix+'ref_field')
            proposals=[p for p in store.suggestions(game['id']) if p['kind']==kind and p['id']==rid and p['field']==field and p['source']=='AI' and p.get('run_id')]
            prediction=st.selectbox('Freeze prediction from executed run',[None]+[p['seq'] for p in proposals],key=prefix+'ref_prediction')
            old=[r for r in store.audit_rows('reference_examples',game['id']) if (r['kind'],r['record_id'],r['field'])==(kind,rid,field)]
            if old:st.caption('An existing reference has a frozen prediction. Changing its prediction or split is blocked.')
            row=next(r for r in rows if r['id']==rid)
            parent=row if kind=='possession' else next(p for p in store.records(game['id'],'possession') if p['id']==row['possession_id'])
            with st.form(prefix+kind+rid+field+'reference'):
                label=st.selectbox('Human reference label',LABELS[field])
                case=st.selectbox('Example case',CASES)
                split=st.selectbox('Dataset split',['held_out','tuning'])
                whole=st.checkbox('Keep this entire game in one split',True)
                reviewer=st.text_input('Reference reviewer')
                start=st.number_input('Reference evidence start',0.,float(game['duration_s']),float(parent['start_s']))
                end=st.number_input('Reference evidence end',0.,float(game['duration_s']),float(parent['end_s']))
                note=st.text_area('Observable reference evidence')
                watched=st.checkbox('I reviewed the original motion and independently labeled this example')
                submit=st.form_submit_button('Save human reference')
            if submit:
                try:
                    if not watched:raise ValueError('Human video review is required')
                    add_reference(store,game['id'],kind,rid,field,label,case,split,reviewer,start,end,note,prediction,whole)
                    st.rerun()
                except ValueError as exc:st.error(str(exc))
        split=st.selectbox('Evaluate split',['held_out','tuning'],key=prefix+'eval_split')
        report=evaluate(store,split)
        st.write(f"{report['reference_count']} reference fields; {report['predicted_count']} frozen predictions")
        for field,metrics in report['fields'].items():
            st.write(field, {k:v for k,v in metrics.items() if k not in ('per_class','confusion_matrix')})
            st.dataframe(pd.DataFrame(metrics['per_class']),hide_index=True)
            st.caption('Confusion matrix: rows = human label, columns = prediction')
            st.dataframe(pd.DataFrame.from_dict(metrics['confusion_matrix'],orient='index'))
        st.json(report,expanded=False)

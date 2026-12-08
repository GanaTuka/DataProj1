"""Autonomous match workspace. Only the V2.1 database is opened."""
import json
import os
import subprocess
import sys
from pathlib import Path
import streamlit as st
from basket3x3.generation import DB,bundle,connect,records,register
from basket3x3.autonomous import start
from basket3x3.video import review_clip,inspect_video
from basket3x3.vision_provider import model_info

st.set_page_config(page_title='Mongolia 3×3 · Match analysis',layout='wide')


def launch_worker(path, key):
    logdir=Path('outputs/autonomous')
    logdir.mkdir(parents=True,exist_ok=True)
    with (logdir/(key+'.log')).open('a') as log:
        subprocess.Popen([sys.executable,'-m','basket3x3.cli','--db',str(path),'resume',key],
                         stdout=log,stderr=log,start_new_session=True)
    st.success('Шинжилгээ эхэлсэн · '+key)


def main(db,path):
    st.sidebar.title('Mongolia 3×3')
    page=st.sidebar.radio('Workspace',['Matches','Analyze','Results','Analytics','Dataset'],key='workspace')
    matches={r[0]:json.loads(r[1]) for r in db.execute('select id,metadata from matches')}
    if page=='Matches':
        with st.expander('Register original match',expanded=not matches):
            with st.form('register'):
                gid=st.text_input('Match ID');title=st.text_input('Title');video=st.text_input('Original video path')
                team=st.text_input('Selected team','Mongolia Women');opponent=st.text_input('Opponent')
                colors=[None,'blue','white','red','green','yellow'];home=st.selectbox('Team jersey',colors)
                away=st.selectbox('Opponent jersey',colors);roster=st.text_area('Roster (one name per line)')
                if st.form_submit_button('Register'):
                    meta=inspect_video(video)
                    register(db,dict(id=gid,title=title,video_path=meta['path'],team=team,opponent=opponent,
                                 kit_colors=dict(team=home,opponent=away),roster=roster.splitlines()))
                    st.rerun()
    if not matches:st.info('Register a match to start analysis.');return
    gid=st.sidebar.selectbox('Match',list(matches),format_func=lambda k:matches[k]['title'])
    game=matches[gid];st.title(game['title'])
    rows=db.execute('select * from runs where match_id=? order by rowid desc',(gid,)).fetchall()
    if page=='Matches':
        if st.button('Бүтэн шинжилгээ эхлүүлэх · Run Full Analysis & Build Report',type='primary',key='match-run-full'):
            model=os.environ.get('BASKET3X3_MODEL','qwen3-vl:2b-instruct')
            model_info(model)
            key=start(db,gid,None,model,3,False)
            launch_worker(path,key)
        st.caption('Явцыг Analyze дээр, үр дүнг Analytics дээр харна.')
        st.write(game['team']+' vs '+game['opponent']);st.write(game)
        from basket3x3.scoreboard import POLAND_LAYOUT,validate_layout
        with st.expander('Configure broadcast scoreboard'):
            layout=game.get('scoreboard_layout',POLAND_LAYOUT if gid=='MGL_VS_POL_WOMEN_2025_SEMIFINAL' else {})
            raw=st.text_area('Normalized regions · left, top, right, bottom',json.dumps(layout),key='layout_'+gid)
            if st.button('Save regions for future generations'):
                values=validate_layout(json.loads(raw))
                with db:db.execute("update matches set metadata=json_set(metadata,'$.scoreboard_layout',json(?)) where id=?",(json.dumps(values),gid))
                st.rerun()
        st.dataframe([{'Generation':r['id'],'Status':r['status'],'Created':r['created']} for r in rows],hide_index=True)
        return
    if page=='Analytics':
        # Prefer the newest finalized full-match report over a later short experiment.
        finalized={r[0] for r in db.execute("select run from evidence join runs on runs.id=evidence.run where match_id=? and stage='frozen'",(gid,))}
        def full_report(r):
            cfg=json.loads(r['config'])
            return r['id'] in finalized and cfg['interval']==[0,float(cfg['stream']['duration'])]
        rows.sort(key=full_report,reverse=True)
    run=st.selectbox('Analysis generation',[r['id'] for r in rows]) if rows else None
    row=next((r for r in rows if r['id']==run),None)
    if page=='Analyze':
        model=st.text_input('Local vision model',os.environ.get('BASKET3X3_MODEL','qwen3-vl:2b-instruct'))
        try:st.caption('Vision model available · '+model_info(model)['digest'][:12])
        except ValueError as exc:st.warning(str(exc))
        from basket3x3.hardware import preflight
        with st.expander('Local processing capabilities'):
            st.json(preflight())
        with st.expander('Analysis settings'):
            budget=st.number_input('Maximum targeted passes per disputed event',0,3,3)
            new=st.checkbox('Start a new generation')
            subset=st.checkbox('Analyze selected original interval')
            interval=(st.number_input('Start (s)',min_value=0.),st.number_input('End (s)',min_value=0.,value=16.)) if subset else None
        launch=st.button('Run Full Analysis & Build Report' if not subset else 'Run interval analysis',type='primary')
        resume=row and st.button('Resume or retry generation',disabled=row['status'] in ('complete','cancelled'))
        if launch or resume:
            key=start(db,gid,interval,model,budget,new) if launch else run
            launch_worker(path,key)
        st.caption('Үр дүн хадгалагдах тусам Analytics дээр шинэчлэгдэнэ.')
        if row:
            for action,state in [('Pause','paused'),('Cancel','cancelled')]:
                if st.button(action,disabled=row['status'] in ('cancelled','complete')):
                    with db:db.execute('update runs set status=? where id=?',(state,run))
                    st.rerun()
            st.button('Refresh progress')
            from basket3x3.summary import summary
            totals=summary(db,run)
            st.caption(f"Local model responses · {totals['model_calls']} returned · {totals['invalid_passes']} with validation issues · {totals['failed_model_calls']} failed operations")
            st.caption(f"Reported tokens · {totals['input_tokens']} input · {totals['output_tokens']} output")
            extent=totals['interval'][1]-totals['interval'][0]
            for stage in ('scenes','objects','scoreboard','primary','reviewer'):
                metrics=totals['stages'].get(stage,{})
                covered=metrics.get('covered_s',0)
                st.progress(min(1.,covered/extent),text=f'{stage.title()} · {covered:.1f}/{extent:.1f} source seconds')
                if 0<covered<extent and metrics['elapsed_s']>0 and metrics['checkpoints']>=5:
                    st.caption(f"Estimated remaining stage time at measured throughput · {(extent-covered)*metrics['elapsed_s']/covered/60:.1f} min")

            stages=totals['stages']
            reviewer=stages.get('reviewer',{})
            if reviewer.get('covered_s',0)>=extent-0.000001 and reviewer.get('checkpoints'):
                planned=reviewer['checkpoints']
                finished=stages.get('decisions',{}).get('checkpoints',0)
                checks=stages.get('targeted',{}).get('checkpoints',0)
                st.progress(min(1.,finished/planned),text=f'Final event review · {finished} of {planned} intervals')
                st.caption(f'{checks} targeted checks saved. An interval can require several checks before its review is complete.')

            st.write(row['status']);st.caption(row['issue'] or '')
            st.dataframe([dict(r) for r in db.execute('select stage,count(*) as checkpoints,round(sum(elapsed),1) as seconds from evidence where run=? group by stage',(run,))],hide_index=True)
        return
    if not row:st.info('No autonomous analysis generation for this match.');return
    verified=records(db,run,'verified')
    events=verified[0]['events'] if verified else [e for block in records(db,run,'decisions') for e in block['decisions']]
    accepted=[e for e in events if e['status'] in ('auto_accepted','auto_corrected')]
    if page=='Results':
        bad=[b for b in records(db,run,'decisions') if b['issues']]
        if bad:
            st.warning(f'{len(bad)} intervals contain invalid model evidence; event coverage is unknown.')
            with st.expander('Unresolved source intervals'):st.dataframe(bad,hide_index=True)
        status=st.radio('Events',['Accepted','Unresolved','Excluded','Rejected'])
        visible=accepted if status=='Accepted' else [e for e in events if e['status']==status.lower()]
        if visible:
            with st.expander('Filter events'):
                for field, label in [('team','Team'),('kind','Event type'),('outcome','Outcome')]:
                    options = sorted({(entry['candidate'] or entry['review'])[field] for entry in visible})
                    selected = st.multiselect(label, options, key=f'{run}-{status}-{field}')
                    if selected:
                        visible = [entry for entry in visible if (entry['candidate'] or entry['review'])[field] in selected]
        if not visible:st.info('No '+status.lower()+' events in the available evidence.')
        else:
            e=st.selectbox('Event',visible,format_func=lambda v:str((v['candidate'] or v['review'])['time_s'])+' s · '+(v['candidate'] or v['review'])['kind'])
            t=(e['candidate'] or e['review'])['time_s'];cfg=json.loads(row['config'])
            st.video(str(review_clip(game['video_path'],max(0,t-3),min(float(cfg['stream']['duration']),t+5),cache_dir='outputs/autonomous/clips')))
            st.json(e)
            if e['status']=='unresolved' and st.button('Reanalyze this interval'):
                clipped=(max(0,t-3),min(float(cfg['stream']['duration']),t+5))
                key=start(db,gid,clipped,cfg['model'],cfg['budget'])
                subprocess.Popen([sys.executable,'-m','basket3x3.cli','--db',str(path),'resume',key],start_new_session=True)
                st.success('Targeted generation · '+key)
        for f in records(db,run,'frozen'):st.write('Reconstructed candidate possessions',f['possessions'])
    elif page=='Analytics':
        import pandas as pd
        from basket3x3.scoreboard import scoring_candidates
        cfg=json.loads(row['config'])
        left,right=cfg['interval']
        samples=sorted((sample for block in records(db,run,'scoreboard') for sample in block['samples']),key=lambda s:s['video_s'])
        st.header('Тоглолтын шинжилгээ')
        st.caption(f"Эх бичлэг {left:.1f}–{right:.1f} сек · {cfg['model']} · {row['status']}")
        from basket3x3.attack_video import attacks
        if attacks(cfg):
            from basket3x3.spatial_ui import movement_review,spatial_review
            st.subheader('Монголын довтолгооны tracking бичлэг')
            spatial_review(db,run,cfg,left)
            movement_review(cfg)
        else:
            blocks=records(db,run,'objects')
            tracking=[]
            for block in blocks:
                counts={}
                for obj in block['objects']:
                    if obj['class']=='person' and obj.get('kit_candidate')=='team':
                        index=obj['frame_index']
                        counts[index]=counts.get(index,0)+1
                tracking.extend({'Эх бичлэг (сек)':f['time_s'],'Өмсгөлөөр таньсан хүн':counts.get(f['frame_index'],0)}
                                for f in block['frames'])
            if tracking:
                st.subheader('Багийн tracking хамралт')
                st.scatter_chart(pd.DataFrame(tracking),x='Эх бичлэг (сек)',y='Өмсгөлөөр таньсан хүн')
                st.caption('Түүвэр кадр бүрийн өмсгөлийн илрүүлэлт. Довтолгооны heatmap-д шалгасан эзэмшлийн хил ба камерын калибровк хэрэгтэй.')
            else:
                st.info('Энэ бичлэгийн tracking кадрууд хараахан бэлэн болоогүй.')
        changes=[]
        readings=[]
        columns=st.columns(2)
        for column,(team,field) in zip(columns,[(game['team'],'team_score'),(game['opponent'],'opponent_score')]):
            previous=last=None
            seen=0
            for sample in samples:
                value=sample['fields'].get(field,{}).get('value')
                if value is not None:
                    seen+=1
                    readings.append({'Эх бичлэг (сек)':sample['video_s'],'Оноо':value,'Баг':team})
                    if value==previous:last=value
                previous=value
            column.metric(team,'—' if last is None else last)
            column.caption(f'Сүүлийн тогтвортой оноо · {seen}/{len(samples)} уншилт')
            for change in scoring_candidates(samples,field):
                changes.append(dict(change,team=team))
        if readings:
            st.subheader('Самбараас уншсан онооны явц')
            st.scatter_chart(pd.DataFrame(readings),x='Эх бичлэг (сек)',y='Оноо',color='Баг')
            st.caption('Цэг бүр нь OCR уншилт. Зөрүүтэй уншилтуудыг мөн харуулав. Самбар шинэчлэгдэх хугацаа шидэлтээс хоцорч болно.')
        else:st.info('Энэ шинжилгээнд самбарын уншилт хадгалагдаагүй.')
        if changes:
            changes.sort(key=lambda c:c['update_seen_s'])
            table=pd.DataFrame([{'Секунд':c['update_seen_s'],'Баг':c['team'],'Өмнө':c['before'],'Дараа':c['after'],
                'Тайлбар':'Оноо өссөн' if c['kind']=='scoring candidate' else 'Засвар эсвэл OCR зөрүү'} for c in changes])
            st.download_button('Онооны өөрчлөлт татах (CSV)',table.to_csv(index=False).encode('utf-8-sig'),file_name=f'{gid}-{run}-scoreboard.csv')
            c=st.selectbox('Бичлэгээр шалгах самбарын өөрчлөлт',changes,format_func=lambda v:f"{v['update_seen_s']:.1f} сек · {v['team']} · {v['before']} → {v['after']}",key='score-'+run)
            t=c['update_seen_s']
            if Path(cfg['registration']['video_path']).is_file():
                with st.spinner('Эх бичлэгийн хэсгийг бэлдэж байна…'):
                    clip=review_clip(cfg['registration']['video_path'],max(0,t-8),min(float(cfg['stream']['duration']),t+3),cache_dir='outputs/autonomous/clips')
                st.video(str(clip))
            else:st.info('Эх видео энэ компьютер дээр олдсонгүй.')
        from basket3x3.shot_chart_ui import shot_review
        shot_review(cfg,accepted)
        st.subheader('Үйл явдлын баталгаажуулалт')
        st.write(f"Сонгосон багийн баталгаажсан оролдлого: {sum(e['accepted_fields']['team']==game['team'] for e in accepted)} · Шийдэгдээгүй санал (хоёр баг): {sum(e['status']=='unresolved' for e in events)}")
        st.caption('Алдсан шидэлт болон нийт эзэмшлийн бүрэн бүртгэл хараахан хэмжигдээгүй. Шидэлтийн хувь, довтолгооны үр ашгийг энэ өгөгдлөөс тайлагнах боломжгүй.')
        if verified:
            release_kinds=('release','free_throw_release')
            releases=[d for d in events if (d['candidate'] or d['review'])['kind'] in release_kinds]
            pairs=[d for d in releases if d['candidate'] and d['review']]
            live=[d for d in pairs if d['candidate']['live']==d['review']['live']=='live'
                  and d['candidate']['team']==d['review']['team']!='unknown']
            with st.expander('Яагаад шидэлт баталгаажаагүй байж болох вэ?'):
                st.write(f'Шидэлтийн санал (хоёр баг): {len(releases)}. Анхны ба давтан шалгалт хоёул илрүүлсэн: {len(pairs)}. '
                         f'Нэг багийн тоглолтын бодит агшин гэж хоёр шалгалт хоёул тэмдэглэсэн: {len(live)}.')
                st.caption('Одоогийн дүрэмд оноотой шидэлт батлахын тулд бөмбөг, дараагийн агшны үр дүн, самбарын тохирох өөрчлөлт бас хэрэгтэй. '
                           'Алдсан шидэлтийг автоматаар батлах дүрэм одоогоор байхгүй.')
        if accepted:st.dataframe([e['accepted_fields'] for e in accepted],hide_index=True)
    else:
        st.download_button('Download generation evidence',json.dumps(bundle(db,run)),file_name=run+'.json')
        st.caption('Object proposals have separate track IDs and pseudo-label status.')
        group=st.text_input('Underlying match group for all broadcast copies')
        if st.button('Export YOLO proposals',disabled=not group):
            from basket3x3.dataset import export_yolo
            st.success(export_yolo(db,run,group,Path('outputs/autonomous/datasets')/run))


path=Path(os.environ.get('BASKET3X3_AUTONOMOUS_DB',DB))
db=connect(path)
try:main(db,path)
except (ValueError,OSError,subprocess.SubprocessError) as exc:st.error(str(exc))
finally:db.close()

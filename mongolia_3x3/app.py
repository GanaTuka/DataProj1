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
from basket3x3.workspace_ui import metrics,page_header,progress_stage,state,workspace_style

st.set_page_config(page_title='Mongolia 3×3 · Match analysis',layout='wide')
workspace_style()


def launch_worker(path, key):
    logdir=Path('outputs/autonomous')
    logdir.mkdir(parents=True,exist_ok=True)
    with (logdir/(key+'.log')).open('a') as log:
        subprocess.Popen([sys.executable,'-m','basket3x3.cli','--db',str(path),'resume',key],
                         stdout=log,stderr=log,start_new_session=True)
    st.success('Шинжилгээ эхэлсэн · '+key)


def show_movement(db,run,cfg,left,accepted):
    import pandas as pd
    from basket3x3.coaching_ui import coaching_review,pressure_review,scored_attacks
    from basket3x3.shot_chart_ui import report_attempts
    mode=st.segmented_control('Довтолгооны шинжилгээ',
        ['Байрлал','Хөдөлгөөн','Шахалт','Довтолгооны бичлэг'],default='Байрлал',required=True)
    shots=report_attempts(cfg,accepted)
    if mode=='Байрлал':
        coaching_review(cfg,shots)
        return
    if mode=='Шахалт':
        pressure_review(cfg,shots)
        return
    if mode=='Довтолгооны бичлэг':
        from basket3x3.spatial_ui import spatial_review
        scored_attacks(db,run,cfg,shots)
        spatial_review(db,run,cfg,left)
        return
    from basket3x3.attack_video import attacks
    if attacks(cfg):
        from basket3x3.spatial_ui import movement_review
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

def main(db,path):
    st.sidebar.subheader('Mongolia 3×3')
    st.sidebar.caption('ТОГЛОЛТЫН ВИДЕО ШИНЖИЛГЭЭ')
    page=st.sidebar.radio('Workspace',['Matches','Analyze','Results','Analytics','Dataset'],key='workspace')
    matches={r[0]:json.loads(r[1]) for r in db.execute('select id,metadata from matches')}
    if page=='Matches':
        with st.expander('Add Match',expanded=not matches):
            with st.form('register'):
                gid=st.text_input('Match ID');title=st.text_input('Title');video=st.text_input('Original video path',help='Path to the original MP4 on the computer running this dashboard.')
                team=st.text_input('Selected team','Mongolia Women');opponent=st.text_input('Opponent')
                colors=[None,'blue','white','red','green','yellow'];home=st.selectbox('Team jersey',colors)
                away=st.selectbox('Opponent jersey',colors);roster=st.text_area('Roster (one name per line)')
                if st.form_submit_button('Register'):
                    if not all(value.strip() for value in (gid,title,video,team,opponent)):
                        st.error('Enter a match ID, title, source path and both teams.')
                        return
                    if gid in matches:
                        st.error('A match already uses this ID. Choose a unique ID.')
                        return
                    meta=inspect_video(video)
                    register(db,dict(id=gid,title=title,video_path=meta['path'],team=team,opponent=opponent,
                                 kit_colors=dict(team=home,opponent=away),roster=roster.splitlines()))
                    st.rerun()
    if not matches:st.info('Register a match to start analysis.');return
    st.sidebar.divider()
    def match_name(k):
        game=matches[k]
        return f"{game['team']} · {game['opponent']} · {game['title']}"
    gid=st.sidebar.selectbox('Match',list(matches),format_func=match_name)
    game=matches[gid]
    rows=db.execute('select * from runs where match_id=? order by rowid desc',(gid,)).fetchall()
    if page=='Matches':
        page_header('Matches',game,rows[0] if rows else None)
        library=[]
        for match_id,match in matches.items():
            latest=db.execute('select status,created from runs where match_id=? order by rowid desc limit 1',(match_id,)).fetchone()
            completed=db.execute("select created from runs where match_id=? and status='complete' order by rowid desc limit 1",(match_id,)).fetchone()
            library.append({'Match':match['title'],'Team':match['team'],'Opponent':match['opponent'],
                            'Source video':'Available' if Path(match['video_path']).is_file() else 'Missing',
                            'Latest status':state(latest['status']) if latest else 'No analysis',
                            'Latest completed':completed['created'] if completed else '—'})
        st.dataframe(library,hide_index=True,width='stretch')
        if st.button('Бүтэн шинжилгээ эхлүүлэх · Run Full Analysis & Build Report',type='primary',key='match-run-full'):
            model=os.environ.get('BASKET3X3_MODEL','qwen3-vl:2b-instruct')
            model_info(model)
            key=start(db,gid,None,model,3,False)
            launch_worker(path,key)
        st.caption('Явцыг Analyze дээр, үр дүнг Analytics дээр харна.')
        with st.expander('Match metadata'):
            st.json(game)
        from basket3x3.scoreboard import POLAND_LAYOUT,validate_layout
        with st.expander('Configure broadcast scoreboard'):
            layout=game.get('scoreboard_layout',POLAND_LAYOUT if gid=='MGL_VS_POL_WOMEN_2025_SEMIFINAL' else {})
            raw=st.text_area('Normalized regions · left, top, right, bottom',json.dumps(layout),key='layout_'+gid)
            if st.button('Save regions for future generations'):
                values=validate_layout(json.loads(raw))
                with db:db.execute("update matches set metadata=json_set(metadata,'$.scoreboard_layout',json(?)) where id=?",(json.dumps(values),gid))
                st.rerun()
        with st.expander('Шинжилгээний түүх'):
            st.dataframe([{'Generation':r['id'],'Status':r['status'],'Created':r['created']} for r in rows],hide_index=True)
        return
    if page=='Analytics':
        # Prefer the newest finalized full-match report over a later short experiment.
        finalized={r[0] for r in db.execute("select run from evidence join runs on runs.id=evidence.run where match_id=? and stage='frozen'",(gid,))}
        def full_report(r):
            cfg=json.loads(r['config'])
            return r['id'] in finalized and cfg['interval']==[0,float(cfg['stream']['duration'])]
        rows.sort(key=full_report,reverse=True)
    run=st.sidebar.selectbox('Analysis generation',[r['id'] for r in rows],
                             format_func=lambda key:f'{key[:10]} · {state(next(r["status"] for r in rows if r["id"]==key))}') if rows else None
    row=next((r for r in rows if r['id']==run),None)
    page_header(page,game,row)
    if page=='Analyze':
        mode=st.segmented_control('Шинжилгээний хүрээ',['Бүтэн тоглолт','Орсон шидэлтүүд'],default='Бүтэн тоглолт',required=True)
        with st.expander('Загвар сонгох'):
            model=st.text_input('Local vision model',os.environ.get('BASKET3X3_MODEL','qwen3-vl:2b-instruct'))
        try:
            digest=model_info(model)['digest']
        except ValueError as exc:
            digest=None
            st.warning(str(exc))
        with st.expander('Төхөөрөмжийн төлөв'):
            from basket3x3.hardware import preflight
            if digest:st.caption('Model digest '+digest[:12])
            st.json(preflight())
        if mode=='Орсон шидэлтүүд':
            if not row:
                st.info('Эхлээд тоглолтын шинжилгээ сонгоно уу.')
                return
            from basket3x3.deep_ui import deep_controls
            deep_controls(db, run, model, digest)
            return
        st.subheader('Full analysis')
        with st.expander('Analysis settings'):
            budget=st.number_input('Maximum targeted passes per disputed event',0,3,3)
            new=st.checkbox('Start a new generation')
            subset=st.checkbox('Analyze selected original interval')
            interval=(st.number_input('Start (s)',min_value=0.),st.number_input('End (s)',min_value=0.,value=16.)) if subset else None
        start_col,resume_col=st.columns(2)
        launch=start_col.button('Run Full Analysis' if not subset else 'Run interval analysis',type='primary')
        resume=row and resume_col.button('Resume or retry generation',disabled=row['status'] in ('complete','cancelled'))
        if launch or resume:
            key=start(db,gid,interval,model,budget,new) if launch else run
            launch_worker(path,key)
        st.caption('Үр дүн хадгалагдах тусам Analytics дээр шинэчлэгдэнэ.')
        if row:
            pause,cancel,refresh=st.columns(3)
            for column, action,new_status in [(pause,'Pause','paused'),(cancel,'Cancel','cancelled')]:
                if column.button(action,disabled=row['status'] in ('cancelled','complete')):
                    with db:db.execute('update runs set status=? where id=?',(new_status,run))
                    st.rerun()
            refresh.button('Refresh progress')
            from basket3x3.summary import summary
            totals=summary(db,run)
            with st.expander('Model usage and saved checkpoints'):
                st.caption(f"Local model responses · {totals['model_calls']} returned · {totals['invalid_passes']} with validation issues · {totals['failed_model_calls']} failed operations")
                st.caption(f"Reported tokens · {totals['input_tokens']} input · {totals['output_tokens']} output")
            extent=totals['interval'][1]-totals['interval'][0]
            st.subheader('Processing pipeline')
            st.caption(f'Video preparation · source fingerprint recorded · {extent:.1f} seconds selected')
            for stage,label in [('scenes','Camera analysis'),('objects','Object detection'),
                                ('scoreboard','Scoreboard reading'),('primary','Model observations'),
                                ('reviewer','Automated review')]:
                stage_data=totals['stages'].get(stage,{})
                progress_stage(label,stage_data.get('covered_s',0),extent,row['status'],'source seconds')
            stages=totals['stages']
            reviewer=stages.get('reviewer',{})
            if reviewer.get('covered_s',0)>=extent-0.000001 and reviewer.get('checkpoints'):
                planned=reviewer['checkpoints']
                finished=stages.get('decisions',{}).get('checkpoints',0)
                checks=stages.get('targeted',{}).get('checkpoints',0)
                st.progress(min(1.,finished/planned),text=f'Final event review · {finished} of {planned} intervals')
                st.caption(f'{checks} targeted checks saved. An interval can require several checks before its review is complete.')

            has_results=db.execute("select 1 from evidence where run=? and stage='frozen'",(run,)).fetchone()
            st.caption('Final results · '+('Saved' if has_results else 'Pending'))
            if row['issue']:st.warning(row['issue'])
            with st.expander('Checkpoint details'):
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
        counts={name:sum(e['status']==name.lower() for e in events) for name in ('Unresolved','Excluded','Rejected')}
        counts['Accepted']=len(accepted)
        metrics(list(counts.items()))
        status=st.radio('Event status',list(counts),horizontal=True,key='event-status-'+run)
        visible=accepted if status=='Accepted' else [e for e in events if e['status']==status.lower()]

        def observation(entry):
            return entry['candidate'] or entry['review']

        def event_label(entry):
            item=observation(entry)
            return f"{item['time_s']:.2f} s · {item['kind'].replace('_',' ').capitalize()}"

        filters=st.columns(3)
        for column,(field,label) in zip(filters,[('team','Team'),('kind','Event type'),('outcome','Observed outcome')]):
            options=sorted({observation(entry)[field] for entry in visible})
            selected=column.multiselect(label,options,key=f'{run}-{status}-{field}',
                                        format_func=lambda value:value.replace('_',' ').capitalize())
            if selected:visible=[entry for entry in visible if observation(entry)[field] in selected]
        visible=sorted(visible,key=lambda entry:observation(entry)['time_s'])
        if not visible:
            st.info(f'No {status.lower()} events match these filters. Select a different status or clear the filters.')
        else:
            e=st.selectbox('Event to review',visible,format_func=event_label,key=f'event-{run}-{status}')
            item=observation(e)
            t=item['time_s']
            cfg=json.loads(row['config'])
            clipped=(max(0,t-3),min(float(cfg['stream']['duration']),t+5))
            player,detail=st.columns([3,2],gap='large')
            with player:
                st.subheader('Original video')
                st.caption(f'Source {clipped[0]:.2f}–{clipped[1]:.2f} s')
                source=cfg['registration']['video_path']
                if Path(source).is_file():
                    try:
                        st.video(str(review_clip(source,*clipped,cache_dir='outputs/autonomous/clips')))
                    except (ValueError,OSError) as exc:
                        st.warning(str(exc))
                else:
                    st.info('The original video is unavailable on this computer.')
            with detail:
                st.subheader('Event details')
                st.write(f'**{event_label(e)}**')
                st.write(f"**Verification**  {state(e['status'])}")
                fields=e.get('accepted_fields',{})
                team=fields.get('team') or cfg['registration'].get(item['team'],item['team'])
                st.write(f"**Team**  {team}")
                st.write(f"**Outcome**  {fields.get('result',item['outcome']).capitalize()}")
                if e.get('reason'):st.caption(e['reason'])
                for role,label in [('candidate','Primary observation'),('review','Reviewer observation')]:
                    if e.get(role) and e[role].get('note'):
                        st.markdown(f"**{label}**")
                        st.write(e[role]['note'])
                if e['status']=='unresolved' and st.button('Reanalyze this interval'):
                    key=start(db,gid,clipped,cfg['model'],cfg['budget'])
                    launch_worker(path,key)
                with st.expander('Raw event evidence'):
                    st.json(e)
            st.subheader('Event timeline')
            timeline=[{'Source (s)':observation(v)['time_s'],'Event':observation(v)['kind'].replace('_',' '),
                       'Outcome':observation(v)['outcome'],'Status':state(v['status'])} for v in visible]
            st.dataframe(timeline,hide_index=True,width='stretch',height=240)
        with st.expander('Reconstructed candidate possessions'):
            possessions=[p for f in records(db,run,'frozen') for p in f['possessions']]
            if possessions:st.dataframe(possessions,hide_index=True)
            else:st.caption('No reconstructed candidate possessions are saved.')
    elif page=='Analytics':
        import pandas as pd
        from basket3x3.scoreboard import scoring_candidates
        cfg=json.loads(row['config'])
        left,right=cfg['interval']
        section=st.radio('Analytics section',['Match overview','Shooting','Movement & coaching'],
                         horizontal=True,key='analytics-section', label_visibility='collapsed')
        if section=='Shooting':
            from basket3x3.shot_chart_ui import missed_shot_review,shot_review
            shot_review(cfg,accepted,run)
            missed_shot_review(cfg)
            return
        if section=='Movement & coaching':
            show_movement(db,run,cfg,left,accepted)
            return
        samples=sorted((sample for block in records(db,run,'scoreboard') for sample in block['samples']),key=lambda s:s['video_s'])
        st.caption(f"Source interval {left:.1f}–{right:.1f} s")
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
            column.metric(team,'—' if last is None else last,border=True)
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
        exports,boxes=st.columns(2,gap='large')
        with exports.container(border=True):
            st.subheader('Analysis evidence')
            st.write('The JSON contains generation metadata, accepted and unresolved observations, raw evidence and decisions.')
            st.download_button('Download generation evidence',json.dumps(bundle(db,run)),file_name=run+'.json')
        with boxes.container(border=True):
            st.subheader('Object detection proposals')
            st.caption('YOLO export contains proposed boxes and track IDs. These are pseudo-labels. Use a shared match group for alternate broadcasts to keep them in the same split.')
            group=st.text_input('Underlying match group for all broadcast copies')
            if st.button('Export YOLO proposals',disabled=not group):
                from basket3x3.dataset import export_yolo
                st.success(export_yolo(db,run,group,Path('outputs/autonomous/datasets')/run))


path=Path(os.environ.get('BASKET3X3_AUTONOMOUS_DB',DB))
db=connect(path)
try:main(db,path)
except (ValueError,OSError,subprocess.SubprocessError) as exc:st.error(str(exc))
finally:db.close()

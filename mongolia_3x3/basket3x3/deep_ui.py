"""Deep Analysis controls and read-only display of shot-specific evidence."""
import json
import subprocess
import sys

import streamlit as st
from filelock import FileLock, Timeout

from .deep_analysis import OUTPUT_LIMIT, ROOT, conflicts, coverage, needs_check, plan, save
from .generation import identity, records
from .video import review_clip

LABELS = {'mechanics': 'Шидэлтийн төрөл ба бүс', 'pressure': 'Хамгаалалтын шахалт',
          'tactic': 'Довтолгооны тактик'}


def saved(folder, shots):
    rows = []
    for shot in shots:
        path = folder / (identity(shot['id']) + '.json')
        rows.append(json.loads(path.read_text()) if path.exists() else dict(shot=shot, calls={}))
    return rows


def remaining(rows, tasks):
    base = sum(task not in row['calls'] for row in rows for task in tasks)
    extra = sum(not row.get('done') and 'extra' not in row['calls'] and any(
        key not in row['calls'] or needs_check(row.get('shot', {}), row['calls'][key]) for key in tasks) for row in rows)
    return base, extra


def deep_controls(db, run, model, digest):
    cfg, shots = plan(db, run)
    if not shots:
        st.info('Энэ сонголтод эх хугацаатай орсон шидэлт олдсонгүй.')
        return
    st.subheader('Deep Analysis · Орсон шидэлтүүд')
    st.caption('Бүртгэсэн шидэлтийн ойролцоох эх кадруудыг шалгана. Саналыг тусад нь хадгална.')
    with st.expander('Хэсгүүд ба тохиргоо'):
        st.dataframe([{'ID': s['id'], 'Эхлэл': s['interval'][0], 'Төгсгөл': s['interval'][1],
                       'Баримжаа (сек)': s['anchor'], 'Эх сурвалж': s['source']} for s in shots],
                     hide_index=True, width='stretch')
        tasks = [key for key, label in LABELS.items() if st.checkbox(label, True)]
        tracking = st.checkbox('YOLO + ByteTrack · 25 FPS, хөдөлгөөний зураг', True)
        if 'tactic' in tasks:
            st.caption('Тактикт 5 секунд хүртэл, давтан шалгахад 8 секунд хүртэл өмнөх дүрсийг харна.')
        st.caption('Камер солигдоход түр ID шинэчлэгдэнэ. Талбайд буулгах зураг зөвхөн камер таарсан үед гарна.')
    cuts = sorted(c['time_s'] for block in records(db, run, 'scenes') for c in block['cuts'])
    job = dict(version=3, run=run, game=cfg['registration'], source_sha256=cfg['source_sha256'],
               model=model, digest=digest if tasks else None, tasks=tasks, tracking=tracking,
               detector_sha256=cfg.get('detector_sha256'), shots=shots, cuts=cuts)
    folder = ROOT / identity(run) / identity(job)
    rows = saved(folder, shots)
    done = sum(bool(r.get('done')) for r in rows)
    base, extra = remaining(rows, tasks)
    span = coverage(shots, tactics='tactic' in tasks)
    st.write(f"**{len(shots)} шидэлт · {span:.2f} сек хүртэл** давхардлыг хассан хугацаа · "
             f"{base} үндсэн, хамгийн ихдээ {extra} нэмэлт хүсэлт")
    if base + extra:
        st.caption(f'Нэг хүсэлтэд 6 хүртэл кадр · Хариу бүрд {OUTPUT_LIMIT} хүртэл токен · '
                   f'Үлдсэн гаралтын дээд хэмжээ {(base + extra) * OUTPUT_LIMIT:,} токен. Оролтын токен тусдаа.')
    st.progress(done / len(rows), text=f'{done}/{len(rows)} шидэлт боловсруулсан')
    if tasks and not digest:
        st.warning('Ollama загвар бэлэн болоход хадгалсан ажлаа үргэлжлүүлж болно.')
    if tracking and not job['detector_sha256']:
        st.warning('Энэ ажиллуулалтад YOLO жингийн мэдээлэл алга. Tracking сонголтыг унтраана уу.')
    blocked = (tasks and not digest) or (tracking and not job['detector_sha256']) or not (tasks or tracking)
    error = folder / 'error.txt'
    if error.exists():
        st.error(error.read_text())
    running = False
    if folder.exists():
        try:
            with FileLock(folder / 'worker.lock', timeout=0):
                pass
        except Timeout:
            running = True
    if running:
        st.info('Шинжилгээ ажиллаж байна.')
        if st.button('Шидэлтийн дараа түр зогсоох'):
            (folder / 'pause').touch()
    elif done < len(rows):
        resume = (folder / 'plan.json').exists()
        if st.button('Resume Deep Analysis' if resume else 'Run Deep Analysis',
                     disabled=bool(blocked), type='primary'):
            folder.mkdir(parents=True, exist_ok=True)
            if not resume:
                save(folder / 'plan.json', job)
            (folder / 'pause').unlink(missing_ok=True)
            with (folder / 'worker.log').open('a') as log:
                subprocess.Popen([sys.executable, '-m', 'basket3x3.deep_analysis', str(folder)],
                                 stdout=log, stderr=log, start_new_session=True)
            st.success('Эхэллээ. Явцыг шинэчилж харна уу.')
    else:
        st.success('Шалгалт дууссан. Analytics → Shooting хэсгээс саналуудыг үзнэ үү.')
    st.button('Deep Analysis · Явц шинэчлэх')
    if done < len(rows) and any(row['calls'] or row.get('segments') for row in rows):
        st.info('Үр дүнг Analytics → Shooting хэсгээс үзнэ үү.')


def deep_results(run, selected, selection, jumps):
    plans = sorted((ROOT / identity(run)).glob('*/plan.json'), key=lambda p: p.stat().st_mtime, reverse=True)
    if not plans:
        st.caption('Энэ хувилбарт нэмэлт ажиглалт алга. Analyze → Орсон шидэлтүүд хэсгээс эхлүүлнэ.')
        return
    path = st.selectbox('Deep Analysis', plans, format_func=lambda p: p.parent.name[:10]) if len(plans) > 1 else plans[0]
    job = json.loads(path.read_text())
    show_results(saved(path.parent, job["shots"]), job, path.parent, selected, selection, jumps)


def show_results(rows, job, folder, selected, selection, jumps):

    roi = False
    if job['tracking']:
        from .pose_pressure import SMALL
        modes = ['11s · Тоглогч тус бүр','11n · Бүтэн кадр']
        roi = st.segmented_control('Pose загвар',modes,required=True,
            default=modes[0] if SMALL.exists() else modes[1],key='pose-method-'+job['run'])==modes[0]
    with st.expander('Боловсруулалт ба хамралт · Pose / Бөмбөг'):
        poses = pose_results(folder,job,rows,roi) if job['tracking'] else {}
        releases = release_results(folder,job,poses) if poses else {}
        if not job['tracking']:
            st.info('Энэ хувилбарт tracking сонгоогүй.')
    if poses:
        eligible = [a for _,a in poses.values() if a['label']!='na']
        st.caption(f"Тоглолтын шидэлт {len(eligible)} · Гарын хөдөлгөөн {sum('shooter' in a for a in eligible)} · "
                   f"Шахалт ангилсан {sum(a['label']!='unknown' for a in eligible)} · "
                   f"Бөмбөгийн боломжит зам {sum(c is not None for _,c in releases.values())}. "
                   "Эдгээр нь илрүүлэлтийн тоо. Нарийвчлал хэмжигдээгүй.")
    elif job['tracking']:
        st.info('Боловсруулалт ба хамралт хэсгээс Pose шалгалт эхлүүлэх эсвэл загвар солино уу.')
    candidates = [(k,release_label(c)) for k,(_,c) in releases.items() if c]
    if candidates:
        with jumps.container(horizontal=True,vertical_alignment='center'):
            st.caption('Бөмбөгийн зам илэрсэн')
            for k,label in candidates:
                st.button(label,key='jump-'+job['run']+k,on_click=st.session_state.update,
                          args=({selection:k},),disabled=k==selected)
    row=next((r for r in rows if r['shot']['id']==selected),None)
    if row is None:
        st.caption('Сонгосон оролдлогод нэмэлт ажиглалт байхгүй. Deep Analysis зөвхөн орсон шидэлтийг шалгана.')
    else:
        st.subheader(f"Нэмэлт ажиглалт · {row['shot']['anchor']:.2f} сек")
        detail(row,rows,job,poses,releases)
    table=st.expander('Бүх шидэлтийн харьцуулалт ба татах файл',on_change='rerun')
    if table.open:
        with table:
            comparison(rows,job,poses,releases)


def comparison(rows,job,poses,releases):
    summary = []
    for row in rows:
        shot = row['shot']
        entry = {'ID': shot['id'], 'Секунд': shot['anchor'], 'Оноо': shot['points'],
                 'Төлөв': 'Дууссан' if row.get('done') else 'Хүлээгдэж байна'}
        entry['Бүртгэсэн төрөл / бүс'] = f"{shot['original_type']} / {shot['original_zone']}"
        if any(conflicts(shot, call) for call in row['calls'].values()):
            entry['Зөрүү'] = 'Төрөл эсвэл бүс зөрсөн'
        for key, call in row['calls'].items():
            title = LABELS[call['task']] + (' · давтан' if key == 'extra' else '')
            entry[title] = ' / '.join([call['label']] + ([call['zone']] if 'zone' in call else []))
        if shot['id'] in poses:
            entry['Шахалт · Pose'] = PRESSURE[poses[shot['id']][1]['label']]
        if shot['id'] in releases:
            candidate = releases[shot['id']][1]
            entry['Бөмбөг өргөсөн үе · сек'] = release_label(candidate)
        summary.append(entry)
    calls = [c for row in rows for c in row['calls'].values()]
    st.caption(f"Хариу {len(calls)} · Алдаатай {sum('error' in c for c in calls)} · "
               f"Гаралтын токен {sum(c.get('output_tokens') or 0 for c in calls)}")
    st.dataframe(summary, hide_index=True, width='stretch')
    st.download_button('Deep Analysis · Нотолгоо татах', json.dumps(dict(plan=job, results=rows),
                       ensure_ascii=False), file_name='deep-analysis.json')


def detail(row,rows,job,poses,releases):
    key=row['shot']['id']
    sections=['Бөмбөг ба бугуй','Хамгаалалт','Хөдөлгөөн','Загварын санал']
    mode=st.segmented_control('Нотолгоо',sections,default=sections[0],required=True,
                              key='evidence-'+job['run'],label_visibility='collapsed')
    if mode in sections[:2] and key in poses and 'motion' in poses[key][1]:
        movement = poses[key][1]['motion']
        st.write(f"**Гар өргөсөн үе** · {movement['start']:.2f}–{movement['end']:.2f} сек · "
                 f"Бугуйн харьцангуй өндөр хамгийн их {movement['peak']:.2f} сек")
        st.caption(f"T{movement['track']} · {movement['samples']} кадр · "
                   "Гарын хөдөлгөөн дангаараа бөмбөг салсан мөчийг батлахгүй.")
    if mode==sections[0]:
        if key in releases:
            release_detail(job['game']['video_path'], *releases[key])
        elif key in poses and poses[key][1].get('reason')=='free_throw':
            st.caption('Чөлөөт шидэлтийг энэ шалгалтад оруулаагүй.')
        elif key in poses and 'shooter' not in poses[key][1]:
            st.caption('Шидэгчийн гар эсвэл шидэлтийн хугацааг ялгаж чадсангүй.')
        else:
            st.caption('Бөмбөгийн ажиглалт байхгүй. Боловсруулалт ба хамралт хэсгийг шалгана уу.')
        return
    if mode==sections[1]:
        if key in poses:
            pose_detail(job['game']['video_path'], *poses[key])
        else:
            st.caption('Энэ шидэлтэд Pose шалгалт алга.')
        return
    if mode==sections[2]:
        if not job['tracking']:
            st.caption('Энэ шинжилгээнд tracking байхгүй.')
            return
        combined = st.checkbox('Бүх хэсгийн нэгдсэн heatmap')
        points = {}
        for item in rows if combined else [row]:
            for segment in item.get('segments', []):
                for box in segment['objects']:
                    if 'court_xy' in box:
                        points[box['frame_index'], *box['xyxy']] = box['court_xy']
        if points:
            from .spatial_ui import court_heatmap
            st.caption(f'{len(points)} байрлал · Камер таарсан кадруудын ойролцоо проекц. '
                       'Шидэлт орчмын хэсэгт өрсөлдөгч бөмбөг авсны дараах хөдөлгөөн багтаж болно.')
            court_heatmap(list(points.values()))
        else:
            st.info('Камертай таарсан талбайн координат хараахан алга.')
        return
    st.caption(job['model']+' · Загварын таамаг')
    for key, call in row['calls'].items():
        times = call.get('evidence_s')
        detail = f'{times[0]:.2f}–{times[1]:.2f} сек' if times else call.get('error', 'Нотолгоо дутуу')
        title = LABELS[call['task']] + (' · давтан' if key == 'extra' else '')
        st.write(title, '·', call['label'], '·', detail)
    if st.checkbox('Өргөтгөсөн бичлэг үзэх', key='deep-play-' + job['run']):
        a, b = row['shot']['interval']
        if 'tactic' in job['tasks']:
            a = min(a, row['shot']['lead_start'])
        st.video(str(review_clip(job['game']['video_path'], a, b)))
    with st.expander('Кадрын хугацаа, загварын хариу'):
        st.json(row['calls'])


PRESSURE = {'contested':'Шахалттай', 'light':'Бага шахалттай', 'open':'Шахалтгүй',
            'na':'Хамаарахгүй', 'unknown':'Тодорхойгүй'}


def pose_results(folder, job, rows, roi):
    from . import pose_pressure as pose
    complete = [r for r in rows if r.get('done') and r.get('segments')]
    results = {}
    if not complete:
        return results
    st.markdown('#### Хамгаалалтын шахалт · YOLO Pose')
    st.caption('Туршилтын ангилал. Шидэлт орчмын гарын хөдөлгөөн, дэлгэц дээрх ойртолтыг шалгана. '
               'Тоглолтын статистикт орохгүй. Ollama ашиглахгүй.')
    weights = pose.SMALL if roi else pose.WEIGHTS
    if roi:
        st.caption('Тоглогч бүрийг томруулж, баримжаа мөчөөс 3 секундын өмнөх болон 2 секундын дараах '
                   'хэсгийг тухайн камерын хүрээнд шалгана. Тасарсан кадрыг зохиож нөхөхгүй.')
    pending = [r for r in complete if not pose.path_for(folder,r,roi).exists()]
    if pending:
        if not weights.is_file():
            st.warning(f'Төслийн хавтаст {weights} загвар хэрэгтэй.')
        elif st.button(f'Шахалт шалгах · {len(pending)} бүртгэл'):
            bar = st.progress(0)
            try:
                pose.run(folder, job, pending, lambda i,n: bar.progress(i/n,text=f'{i}/{n}'),roi=roi)
            except Timeout:
                st.info('Шахалтын шалгалт аль хэдийн ажиллаж байна.')
            except (ValueError, OSError, RuntimeError, ImportError) as exc:
                st.error(str(exc))
    for row in complete:
        path = pose.path_for(folder,row,roi)
        if path.exists():
            data = json.loads(path.read_text())
            results[row['shot']['id']] = (data,pose.assess(data))
    if results:
        st.download_button('Pose · Кадр ба хөдөлгөөн татах',json.dumps(results),
                           file_name=f'{job["run"]}-{weights.stem}.json')
        eligible = [a for _,a in results.values() if a['label']!='na']
        known = sum(a['label']!='unknown' for a in eligible)
        st.write(f'Ангилсан {known}/{len(eligible)} · Тодорхойгүй {len(eligible)-known} · '
                 f'Чөлөөт шидэлт {len(results)-len(eligible)}')
    return results


def pose_detail(source, data, decision):
    from .pose_pressure import overlay
    reason = decision['reason']
    st.write('**YOLO Pose** · '+PRESSURE[decision['label']])
    notes = {'free_throw':'Чөлөөт шидэлтийг хамгаалалтын шахалтаар ангилахгүй.',
             'timing':'Шидэлтийн мөч эсвэл камерын хэсэг тодорхойгүй.',
             'shooter':'Гараа өргөсөн нэг довтлогчийг дараалсан кадраар ялгаж чадсангүй.',
             'defender':'Хамгаалагчийн байрлал, гарын хөдөлгөөнөөс тогтвортой дүгнэх боломжгүй.'}
    if reason in notes:
        st.caption(notes[reason])
    if not data['frames']:
        return
    evidence = decision.get('evidence',[])
    if evidence:
        st.dataframe([{'Секунд':e['time_s'],'Хамгаалагч':f"T{e['defender']}",
                       'Харьцангуй зай':e['gap'],'Зай багассан':e['closing'],
                       'Гар өргөсөн':e['raised'] if e['raised'] or e['wrists_visible'] else None,
                       'Дараа гар өргөсөн':e['later'] or None} for e in evidence], hide_index=True)
        st.caption('Зайг дүрсэн дээрх довтлогчийн өндрөөр харьцуулсан. Метрээр хэмжээгүй. Хоосон нүдэнд нотолгоо дутуу.')
    if st.checkbox('Гарын байрлалыг кадраар харах',key='pose-'+data['shot']):
        frames = data['frames']
        i = st.select_slider('Кадр', options=list(range(len(frames))),value=decision.get('index',len(frames)//2),
                             format_func=lambda n:f"{frames[n]['time_s']:.3f} сек",key='pose-frame-'+data['weights']+data['shot'])
        defender = next((e['defender'] for e in evidence if e['index']==i),None)
        try:
            image = overlay(source,frames[i],decision.get('shooter'),defender)
            target = next((p for p in frames[i]['people'] if p['track']==decision.get('shooter')),None)
            if target and 'roi' in target and st.toggle('Шидэгчийг томруулж харах'):
                x,y,u,v = target['roi']
                image = image[y:v,x:u]
            st.image(image,channels='BGR',
                     caption='Цэнхэр — сонгосон баг · Улбар шар — өрсөлдөгч · T — тухайн камерын түр дугаар')
        except ValueError as exc:
            st.warning(str(exc))


def release_label(candidate):
    if not candidate:
        return 'Тодорхойгүй'
    start, _, end = candidate['points']
    return f"{start['time_s']:.2f}–{end['time_s']:.2f}"


def release_results(folder, job, poses):
    from . import release
    st.markdown('#### Шидэлтийн мөч · Бөмбөг ба бугуй')
    st.caption('Эх бичлэгийн кадруудыг ашиглаж, тогтмол шар толбыг шүүнэ. Шар бөмбөгтэй бичлэгт зориулсан туршилт. Гараа өргөсөн довтлогчтой хэсэгт '
               'бөмбөг бугуйнаас холдон дээшилсэн эсэхийг шалгана. Баталгаажсан хугацааг өөрчлөхгүй.')
    eligible = [(release.cache(folder,data,job['detector_sha256'],decision),data,decision)
                for data,decision in poses.values() if release.focus(data,decision)]
    pending = [item for item in eligible if not item[0].exists()]
    if pending and st.button(f'Шидэлтийн мөч шалгах · {len(pending)} хэсэг'):
        bar = st.progress(0)
        try:
            release.run(folder, job, pending, lambda i,n: bar.progress(i/n,text=f'{i}/{n}'))
        except Timeout:
            st.info('Шидэлтийн шалгалт ажиллаж байна.')
        except (OSError, ValueError, RuntimeError) as exc:
            st.error(str(exc))
    results = {}
    for path, data, decision in eligible:
        if path.exists():
            obs = json.loads(path.read_text())
            results[data['shot']] = (obs,release.estimate(data,decision,obs))
    found = sum(candidate is not None for _,candidate in results.values())
    st.write(f'Гарын хөдөлгөөн ялгарсан {len(eligible)}/{sum(a["label"]!="na" for _,a in poses.values())} · Шалгасан {len(results)} · '
             f'Бөмбөг дээшилсэн боломжит хэсэг {found}')
    if results:
        st.download_button('Шидэлтийн кадр, координат татах',json.dumps(results),file_name='release-evidence.json')
    return results


def release_detail(source, observation, candidate):
    if not candidate:
        st.caption('Бугуйн ойролцоогоос дээшилсэн бөмбөгийн замыг гурван кадраар ялгаж чадсангүй.')
        return
    st.write('**Шидэлтийн боломжит хэсэг** · '+release_label(candidate)+' сек')
    st.caption('Ногоон тойрог — бөмбөг байж болох дүрс. Яг салсан мөч батлагдаагүй. '+
               ('Сүүлийн кадрт бугуй болон бөмбөгийн зай нэмэгдсэн.' if candidate['wrist_at_end']
                else 'Сүүлийн кадрт өргөсөн бугуй ялгараагүй. Зөвхөн дээшилсэн зам харагдсан.'))
    from .pose_pressure import source_frame
    import cv2
    x,y,u,v = observation['crop']
    for col, point in zip(st.columns(3),candidate['points']):
        try:
            image = source_frame(source,point['time_s'])
            cv2.circle(image,(point['x'],point['y']),int(point['r'])+6,(0,255,0),2)
            col.image(image[y:v,x:u],channels='BGR',caption=f"{point['time_s']:.2f} сек")
        except (ValueError,cv2.error) as exc:
            st.warning(str(exc))
            break

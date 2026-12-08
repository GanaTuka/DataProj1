"""Display a reviewed shot sample with zone-level markers and original footage."""
from collections import Counter
import json
import math
from pathlib import Path

import altair as alt
import pandas as pd
import streamlit as st

from .video import review_clip

REFERENCE = Path(__file__).resolve().parents[1] / 'docs/film_examples/poland-shots.json'
ZONES = {'near':('Цагираг орчим',7.5,2.5), 'inside':('Нумын дотор',4,5),
         'outside':('Нумын гадна',7.5,9.7), 'free_throw':('Чөлөөт шидэлт',7.5,5.8),
         'unknown':('Бүс тодорхойгүй',7.5,12.5)}
TYPES = {'free_throw':'Чөлөөт шидэлт','unknown':'Тодорхойгүй','pull_up':'Pull-up',
         'catch_and_shoot':'Catch-and-shoot','layup':'Layup'}
RESULTS = {'made':'Орсон','missed':'Алдсан','unknown':'Тодорхойгүй'}


def report_attempts(cfg, accepted):
    reference=json.loads(REFERENCE.read_text())
    left,right=cfg['interval']
    if cfg['source_sha256']==reference['source_sha256']:
        return [row for row in reference['attempts'] if left<=row['start']<=row.get('end',row['start'])<right]
    rows=[]
    for decision in accepted:
        fields=decision['accepted_fields']
        attempt=decision.get('candidate') or decision.get('review')
        if fields['team']!=cfg['registration']['team'] or not attempt or not left<=attempt['time_s']<right:
            continue
        foul=fields['kind']=='free_throw_release'
        row=dict(id=decision['event_id'],start=attempt['time_s'],zone='free_throw' if foul else 'unknown',
                 type='free_throw' if foul else 'unknown',result=fields['result'],points=fields['points'],
                 source='Автомат шалгалтын үр дүн',note=attempt['note'])
        if foul:
            row.update(court_xy=[7.5,5.8],position_frame_s=attempt['time_s'],position_method='free_throw_line')
        rows.append(row)
    return sorted(rows,key=lambda row:row['start'])


def missed_shot_review(cfg):
    path=Path('outputs/pressure-review/misses/poland-miss-review.csv')
    reference=json.loads(REFERENCE.read_text())
    if cfg['source_sha256']!=reference['source_sha256'] or not path.is_file():
        return
    left,right=cfg['interval']
    table=pd.read_csv(path)
    table=table[(table['Эхлэх секунд']>=left)&(table['Дуусах секунд']<=right)]
    if table.empty:
        return
    with st.expander('Алдсан шидэлтийн эх дүрсийн шалгалт',expanded=True):
        counted=int(table['Үр дүнгийн төлөв'].eq('Алдсан').sum())
        st.caption(f'{counted} алдсан · {len(table)-counted} дахин нягтлах. Сонгосон хэсгүүдийн тойм.')
        st.dataframe(table,hide_index=True,width='stretch')
        st.download_button('Алдсан шидэлтийн бүртгэл татах',table.to_csv(index=False).encode('utf-8-sig'),
                           file_name='poland-miss-review.csv')
        evidence=table.set_index('Дугаар')
        number=st.selectbox('Алдсан шидэлтийн бичлэг сонгох',list(evidence.index),
            format_func=lambda n:f"{evidence.loc[n,'Эхлэх секунд']:g} сек · {evidence.loc[n,'Үр дүнгийн төлөв']}")
        source=cfg['registration']['video_path']
        if Path(source).is_file():
            row=evidence.loc[number]
            st.video(str(review_clip(source,max(left,float(row['Эхлэх секунд'])-1),
                                    min(right,float(row['Дуусах секунд'])+1),
                                    cache_dir='outputs/autonomous/clips')))
        else:
            st.info('Эх бичлэг энэ компьютерт олдсонгүй.')


def shot_review(cfg, accepted):
    st.subheader(f"{cfg['registration']['team']} · Шидэлтийн зураг")
    left,right=cfg['interval']
    rows=report_attempts(cfg,accepted)
    if not rows:
        st.info('Зурагт оруулах баталгаажсан шидэлт энэ шинжилгээнээс гараагүй.')
        return
    made=[r for r in rows if r['result']=='made']
    st.caption(f"{len(made)} орсон шидэлт · {sum(r.get('points',0) for r in made)} оноо · {len(rows)} нийт бүртгэсэн оролдлого")
    st.caption('Координат тогтоогоогүй шидэлтүүдийг талбайн доор харуулав. Хамрагдсан оролдлогын бүрэн байдал хэмжигдээгүй.')
    st.caption(f"Талбайд байрлуулсан · {sum('court_xy' in r for r in rows)}/{len(rows)} оролдлого. Чөлөөт шидэлтүүд нэг цэгт давхцана.")
    offsets=Counter()
    totals={}
    points=[]
    for row in rows:
        zone,x,y=ZONES[row['zone']]
        shot_type=TYPES[row['type']]
        totals.setdefault((zone,shot_type),Counter())[row['result']]+=1
        location=row.get('court_xy')
        if location:
            x,y=location
        else:
            index=offsets['unlocated']
            offsets['unlocated']+=1
            x,y=5+(index%12)*.72,11.85+(index//12)*.63
        points.append(dict(id=row['id'],x=x,y=y,zone=zone,type=shot_type,
                           result=RESULTS[row['result']],time=row['start']))
    arc=[(7.5+6.75*math.cos(math.radians(i)),1.575+6.75*math.sin(math.radians(i)))
         for i in range(10,171,2)]
    guides=[
        [(0,0),(15,0),(15,11),(0,11),(0,0)],
        [(5.05,0),(5.05,5.8),(9.95,5.8),(9.95,0)],
        [(arc[0][0],0),*arc,(arc[-1][0],0)],
        [(6.75,1.2),(8.25,1.2)],
        [(7.5+.225*math.cos(i*math.tau/36),1.575+.225*math.sin(i*math.tau/36)) for i in range(37)],
    ]
    restricted=[(7.5+1.3*math.cos(i*math.pi/36),1.575+1.3*math.sin(i*math.pi/36))
                for i in range(37)]
    guides.append(restricted)
    court=pd.DataFrame([dict(x=x,y=y,line=i,step=j) for i,path in enumerate(guides) for j,(x,y) in enumerate(path)])
    x=alt.X('x:Q',scale=alt.Scale(domain=[0,15]),axis=None)
    vertical_extent=max(13, max(p['y'] for p in points)+.5)
    y=alt.Y('y:Q',scale=alt.Scale(domain=[vertical_extent,0]),axis=None)
    floor=alt.Chart(pd.DataFrame([{'x':0,'y':0,'right':15,'bottom':11}])).mark_rect(
        color='#303b43').encode(x=x,y=y,x2='right:Q',y2='bottom:Q')
    arc_floor=alt.Chart(pd.DataFrame([{'x':px,'y':py} for px,py in reversed(arc)])).mark_area(
        color='#4e6269',opacity=.85).encode(x=x,y=y,y2=alt.datum(0),order='x:Q')
    lane=alt.Chart(pd.DataFrame([{'x':5.05,'y':0,'right':9.95,'bottom':5.8}])).mark_rect(
        color='#34444e').encode(x=x,y=y,x2='right:Q',y2='bottom:Q')
    seams=alt.Chart(pd.DataFrame([{'x':i,'y':0,'end':11} for i in range(1,15)])).mark_rule(
        color='#dbe9eb',opacity=.09).encode(x=x,y=y,y2='end:Q')
    label=alt.Chart(pd.DataFrame([{'x':.4,'y':12.15,'text':'КООРДИНАТ ДУТУУ'}])).mark_text(
        align='left',color='#91a9b5',fontSize=10).encode(x=x,y=y,text='text:N')
    lines=alt.Chart(court).mark_line(color='#edf5f6',strokeWidth=1.45).encode(x=x,y=y,detail='line:N',order='step:Q')
    pick=alt.selection_point(name='shot',fields=['id'],toggle=False)
    markers=alt.Chart(pd.DataFrame(points)).mark_point(size=175,filled=True,opacity=1,stroke='#152a33',strokeWidth=1.4).encode(
        x=x,y=y,shape=alt.Shape('result:N',title='Үр дүн',scale=alt.Scale(domain=list(RESULTS.values()),range=['circle','cross','diamond'])),
        color=alt.Color('result:N',title='Үр дүн',scale=alt.Scale(
            domain=list(RESULTS.values()),range=['#1ccbb1','#ff7959','#b4aace'])),
        tooltip=[alt.Tooltip('time:Q',title='Эх бичлэгийн секунд'),
                 alt.Tooltip('zone:N',title='Бүс'),alt.Tooltip('type:N',title='Төрөл')]).add_params(pick)
    with st.container(width=700):
        response=st.altair_chart((floor+arc_floor+lane+seams+lines+label+markers).properties(width=600,height=round(vertical_extent*40)),key='reviewed-shot-chart',
                              on_select='rerun',selection_mode='shot',width='stretch')
    chosen=response.selection.get('shot',[])
    default_id=chosen[-1].get('id') if chosen else rows[0]['id']
    selected=st.selectbox('Бичлэгээр үзэх шидэлт',rows,
                          index=next((i for i,r in enumerate(rows) if r['id']==default_id),0),
                          key=f"shot-video-{cfg['source_sha256']}-{default_id}",
                          format_func=lambda r:f"{r['start']:g} сек · {TYPES[r['type']]} · {RESULTS[r['result']]}")
    t=selected['start']
    start=selected.get('evidence_start',t-3)
    end=selected.get('evidence_end',selected.get('end',t)+4)
    if selected.get('time_kind')=='evidence_interval':
        st.caption(f'{start:g}–{end:g} сек · шидэлтийн агшин энэ интервалд байна')
    if selected.get('court_xy'):
        x_m,y_m=selected['court_xy']
        if selected.get('position_method')=='free_throw_line':
            st.caption('Чөлөөт шидэлтийн шугамын төвийг схемийн байрлал болгон ашиглав.')
        st.caption(f'Ойролцоо байрлал · X {x_m:g} м, Y {y_m:g} м · эх кадр {selected["position_frame_s"]:g} сек')
    if selected.get('position_note'):st.caption(selected['position_note'])
    if selected.get('position_issue'):st.info(selected['position_issue'])
    if selected.get('note'):
        with st.expander('Эх дүрсийн тэмдэглэл'):
            st.write(selected['note'])
    source=cfg['registration']['video_path']
    st.caption(f"{t:g} сек · {ZONES[selected['zone']][0]} · {TYPES[selected['type']]} · {selected['source']}")
    if Path(source).is_file():
        st.video(str(review_clip(source,max(left,start),min(right,end),
                                 cache_dir='outputs/autonomous/clips')))
    else:
        st.info('Эх бичлэг энэ компьютерт олдсонгүй.')
    st.subheader('Бүс × шидэлтийн төрөл')
    st.dataframe([{'Бүс':zone,'Шидэлтийн төрөл':kind,'Орсон':c['made'],
                   'Нийт оролдлого':sum(c.values()),'Алдсан':c['missed'],
                   'Тодорхойгүй':c['unknown']} for (zone,kind),c in sorted(totals.items())],
                 hide_index=True)

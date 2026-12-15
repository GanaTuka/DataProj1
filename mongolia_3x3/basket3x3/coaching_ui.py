"""Coaching summaries from reviewed shots and projected tracking observations."""
from collections import Counter
import json
from pathlib import Path

import altair as alt
import pandas as pd
import streamlit as st

from .attack_video import attacks, clip_path
from .generation import records
from .movement import output_path
from .shot_chart_ui import REFERENCE, RESULTS, TYPES, ZONES
from .video import review_clip

SIDES = ('Зүүн гуравны нэг', 'Төвийн гуравны нэг', 'Баруун гуравны нэг')


def court_side(x):
    return SIDES[0] if x < 5 else SIDES[1] if x < 10 else SIDES[2]


def pressure_review(cfg, shots):
    total = sum(shot['result'] == 'made' for shot in shots)
    if cfg['source_sha256'] != json.loads(REFERENCE.read_text())['source_sha256'] or total != 14:
        st.info('Энэ түүвэрт шахалтын нэгдсэн бүртгэл алга. Shooting хэсэгт шидэлт тус бүрийн Pose ажиглалтыг үзнэ үү.')
        return
    labels = ('Шахалттай', 'Бага шахалттай', 'Шахалтгүй', 'Тодорхойгүй')
    classified = (4, 5, 3)
    counts = (*classified, total - sum(classified))
    st.subheader('Орсон шидэлтийн үеийн хамгаалалтын шахалт')
    st.caption(f'Нийт {total} орсон шидэлт. Шахалтын задаргаа нь хэрэглэгчийн өгсөн нийт дүн. '
               'Чөлөөт шидэлт нийт тоонд багтсан.')
    summary = pd.DataFrame([
        {'Шахалт': label, 'Орсон': count, 'Орсон шидэлтэд эзлэх хувь': count / total}
        for label, count in zip(labels, counts)
    ])
    pie = alt.Chart(summary[summary['Орсон'] > 0]).mark_arc(innerRadius=52).encode(
        theta=alt.Theta('Орсон:Q'),
        color=alt.Color('Шахалт:N', scale=alt.Scale(
            domain=list(labels), range=['#EF8A75', '#FFD180', '#67DFC8', '#AAB4C8'])),
        tooltip=['Шахалт:N', 'Орсон:Q', alt.Tooltip('Орсон шидэлтэд эзлэх хувь:Q', format='.1%')],
    ).properties(height=220)
    st.altair_chart(pie, width='stretch')
    st.dataframe(summary, hide_index=True, width='stretch', column_config={
        'Орсон шидэлтэд эзлэх хувь': st.column_config.NumberColumn(format='percent'),
    })
    st.caption('Хувь нь нийт орсон шидэлтэд эзлэх хувь.')
    pressure_example()


def pressure_example():
    counts = [16, 9, 2]
    total = sum(counts)
    with st.expander(f'Довтолгооны жишээ · {total} оноогүй довтолгоо', expanded=False):
        st.caption('Жишээ өгөгдөл. Бодит тоглолтын бүртгэл, амжилтын хувь, танилтын хэмжилтээс тусдаа.')
        labels = ['Шахалттай', 'Бага шахалттай', 'Шахалтгүй']
        example = pd.DataFrame({
            'Шахалт': labels,
            'Оноогүй довтолгоо': counts,
            'Эзлэх хувь': [count / total for count in counts],
        })
        pie = alt.Chart(example).mark_arc(innerRadius=52).encode(
            theta='Оноогүй довтолгоо:Q',
            color=alt.Color('Шахалт:N', scale=alt.Scale(
                domain=labels, range=['#EF8A75', '#FFD180', '#67DFC8'])),
            tooltip=['Шахалт:N', 'Оноогүй довтолгоо:Q',
                     alt.Tooltip('Эзлэх хувь:Q', format='.1%')],
        ).properties(height=220)
        st.altair_chart(pie, width='stretch')
        st.dataframe(example, hide_index=True, width='stretch', column_config={
            'Эзлэх хувь': st.column_config.NumberColumn(format='percent'),
        })


def coaching_review(cfg, shots):
    intervals = attacks(cfg)
    if not shots and not intervals:
        st.info('Байрлалын бүртгэл алга.')
        return
    st.subheader('Талбайн аль хэсгийг илүү ашигласан бэ?')
    st.caption('Талбайг дээрээс харж, цагирагийг дээд талд байрлуулсан зүүн, төв, баруун гурван зурвас.')
    locations = Counter()
    details = []
    field_attempts = 0
    for shot in shots:
        free_throw = shot['type'] == 'free_throw'
        field_attempts += not free_throw
        xy = shot.get('court_xy')
        side = 'Чөлөөт шидэлт' if free_throw else court_side(xy[0]) if xy else 'Координат дутуу'
        if not free_throw and xy:
            locations[side] += 1
        details.append({'Эх бичлэг (сек)':shot['start'], 'Тал':side, 'Бүс':ZONES[shot['zone']][0],
                        'Төрөл':TYPES[shot['type']], 'Үр дүн':RESULTS[shot['result']],
                        'Оноо':shot.get('points'), 'X (м)':xy[0] if xy else None,
                        'Y (м)':xy[1] if xy else None, 'Эх сурвалж':shot['source']})
    tracking = []
    for start,end in intervals:
        path = output_path(cfg, (start,end))
        if path.is_file():
            for pts,x,y,track in json.loads(path.read_text())['points']:
                tracking.append({'Эхлэх секунд':start, 'Дуусах секунд':end, 'Эх бичлэг (сек)':pts,
                                 'X (м)':x, 'Y (м)':y, 'Түр track ID':track, 'Тал':court_side(x)})
    occupancy = Counter(row['Тал'] for row in tracking)
    if locations:
        total = sum(locations.values())
        top = [side.lower() for side in SIDES if locations[side] == max(locations.values())]
        st.write(f"**Шидэлт хамгийн олон гарсан** · {', '.join(top)} · {max(locations.values())}/{total}. "
                 f"Байршилтай тоглолтын шидэлт {total}/{field_attempts}.")
    if occupancy:
        top = [side.lower() for side in SIDES if occupancy[side] == max(occupancy.values())]
        st.write(f"**Тоглогч хамгийн олон ажиглагдсан** · {', '.join(top)} · "
                 f"{max(occupancy.values())}/{len(tracking)} байрлалын ажиглалт.")
    if locations or occupancy:
        summary=pd.DataFrame([{'Тал':side, 'Байршилтай тоглолтын шидэлт':locations[side],
                               'Tracking байрлал':occupancy[side],
                               'Tracking байрлалын хувь':round(100*occupancy[side]/len(tracking),1) if tracking else None}
                              for side in SIDES])
        charts=[]
        if locations:
            charts.append(('Шидэлтийн тоо','Байршилтай тоглолтын шидэлт','#67DFC8'))
        if occupancy:
            charts.append(('Тоглогчдын байрлалын хувь','Tracking байрлалын хувь','#8CB9FF'))
        for panel,(title,field,color) in zip(st.columns(len(charts)),charts):
            with panel:
                st.markdown(f'**{title}**')
                bars=alt.Chart(summary).encode(
                    y=alt.Y('Тал:N',sort=list(SIDES),title=None),
                    x=alt.X(f'{field}:Q',title='Хувь (%)' if field.endswith('хувь') else 'Оролдлого',
                            scale=alt.Scale(domain=[0,100] if field.endswith('хувь') else [0,max(locations.values())+2])),
                    tooltip=['Тал:N',f'{field}:Q'])
                st.altair_chart((bars.mark_bar(color=color,cornerRadiusEnd=4)
                                 +bars.mark_text(align='left',dx=5).encode(text=alt.Text(f'{field}:Q'))).properties(height=145),
                                width='stretch')
        st.dataframe(summary,hide_index=True,width='stretch')
    st.caption('Tracking нь бөмбөгтэй болон бөмбөггүй байрлалыг хамарна. Шидэлтийн тал нь довтолгоо эхэлсэн талыг тогтоохгүй. Тоглолтын бүх эзэмшил, алдсан шидэлтийг хамруулсан дүгнэлт хийхэд бүрэн бүртгэл хэрэгтэй.')
    if tracking:
        report=pd.DataFrame(tracking)
        with st.expander('Довтолгооны хэсэг бүрийн байрлалын задаргаа'):
            per_attack=report.groupby(['Эхлэх секунд','Дуусах секунд','Тал']).size().unstack(fill_value=0).reset_index()
            st.dataframe(per_attack,hide_index=True)
        st.download_button('Байрлалын өгөгдөл татах',report.to_csv(index=False).encode('utf-8-sig'),
                           file_name='coaching-player-positions.csv')
    if details:
        report=pd.DataFrame(details)
        with st.expander('Шидэлт тус бүрийн байрлал ба үр дүн'):
            st.dataframe(report,hide_index=True)
        st.download_button('Шидэлтийн өгөгдөл татах',report.to_csv(index=False).encode('utf-8-sig'),
                           file_name='coaching-shot-locations.csv')


def scored_attacks(db,run,cfg,shots):
    examples={
        'film-08775':('Довтолгооны самбарын дараах төгсгөл',72.3,89.5,87.75,93.25,
                     'Монгол эхний оролдлогын дараа бөмбөгөө үргэлжлүүлэн эзэмшиж, цагирагт ойроос төгсгөсөн.'),
        'film-52700':('Баруун талын скрин → pull-up',519,530.5,527,533.5,
                     'Баруун талд скрин ашиглаж зай гаргаад, залалтаас нумын гадна шидсэн.'),
        'film-173800':('Дамжуулалт → catch-and-shoot',1731,1739.5,1738,1740.25,
                       '№5 буцааж дамжуулсан бөмбөгийг хүлээн авч, залалгүйгээр нумын гаднаас шидсэн.'),
    }
    left,right=cfg['interval']
    options={shot['id']:shot for shot in shots if shot['id'] in examples
             and left<=examples[shot['id']][1] and examples[shot['id']][2]<=right}
    if not options:
        return
    with st.expander('Оноотой довтолгоо · эхлэл, тактик, tracking',expanded=True):
        key=st.selectbox('Довтолгоо сонгох',list(options),
            format_func=lambda k:f'{examples[k][1]:g}–{examples[k][2]:g} сек · {examples[k][0]}')
        shot=options[key]
        title,start,end,release,score_s,tactic=examples[key]
        st.markdown(f"**{title} · {shot['points']} оноо**")
        st.write(tactic)
        st.caption(f'Эх дүрсийн хэсэг {start:g}–{end:g} сек · Шидэлт ≈ {release:g} сек · Самбарын нотолгоо {score_s:g} сек')
        st.caption('Эхлэх хугацаа нь дүрсээр ойролцоолсон довтолгооны контекст. Бөмбөг эзэмшиж эхэлсэн яг кадр тусдаа баталгаажаагүй.')
        tracked=clip_path(cfg,start,end)
        source=cfg['registration']['video_path']
        if tracked.is_file():
            st.video(str(tracked))
            st.caption('YOLO + ByteTrack · Түр ID тухайн клип дотор үйлчилнэ. Шугам нь нэг кадрт танигдсан Монголын тоглогчдын байрлалыг холбоно. Халхлалт ID тасалдуулж болно.')
        elif Path(source).is_file():
            st.video(str(review_clip(source,start,end,cache_dir='outputs/autonomous/clips')))
            st.caption('Tracking overlay бэлэн болох хүртэл эх дүрсийг харуулж байна.')
        if Path(source).is_file():
            with st.expander('Шидэлт ба самбарын өөрчлөлтийг хамтад нь үзэх'):
                st.video(str(review_clip(source,max(start,release-2),min(right,score_s+1),
                                         cache_dir='outputs/autonomous/clips')))
        with st.expander('Давхацсан Ollama интервалууд'):
            overlaps=[]
            for stage,label in [('primary','Анхны'),('reviewer','Давтан'),('targeted','Нэмэлт')]:
                for packet in records(db,run,stage):
                    interval=packet.get('interval')
                    if interval and interval[0]<end and interval[1]>start:
                        overlaps.append({'Шат':label,'Хугацаа':f'{interval[0]:.2f}–{interval[1]:.2f} сек',
                                         'Шидэлтийн агшин багтсан':interval[0]<=release<interval[1],
                                         'Хариу': 'Шалгалтын алдаа' if packet.get('error') else 'Хадгалсан'})
            if overlaps:
                st.dataframe(overlaps,hide_index=True,height=225)
                st.caption('Интервал давхацсан эсэхийг харуулна. Оноо ба тактикийн тайлбар нь эх дүрсийн тоймоос гарсан.')
            else:
                st.info('Энэ generation-д давхацсан Ollama интервал хадгалагдаагүй.')

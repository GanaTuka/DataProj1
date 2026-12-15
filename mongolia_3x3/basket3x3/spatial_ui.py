import streamlit as st


def spatial_review(db, run, cfg, default_s):
    from .attack_video import attacks,clip_path

    intervals=attacks(cfg)
    if not intervals:
        st.info('Энэ бичлэгт шалгасан Монголын довтолгооны хэсэг бүртгэгдээгүй.')
        return
    ready=[(a,b) for a,b in intervals if clip_path(cfg,a,b).is_file()]
    st.caption(f'Монголын довтолгооны tracking бичлэг · {len(ready)}/{len(intervals)} бэлэн')
    if not ready:
        st.info('Tracking бичлэг бэлтгэж байна.')
        return
    a,b=st.selectbox('Монголын довтолгоо · эх бичлэгийн секунд',ready,
                     format_func=lambda interval:f'{interval[0]:g}–{interval[1]:g} сек',key='attack-'+run)
    st.video(str(clip_path(cfg,a,b)))
    st.caption('Цэнхэр хүрээ нь өмсгөл ба талбайн өнгөөр шүүсэн Монголын тоглогчийн санал. T дугаар тухайн хэсгийн түр tracking ID.')


def movement_review(cfg):
    import json
    from io import BytesIO

    import numpy as np

    from .movement import MADE_ATTACK,SOURCE,output_path
    from .attack_video import attacks

    intervals=attacks(cfg)
    if not intervals:
        return
    made_path=output_path(cfg,MADE_ATTACK)
    made_available=cfg['source_sha256']==SOURCE and made_path.is_file()
    view=st.radio('Хөдөлгөөний зураг', ['Оноогоор дууссан довтолгоо','Шидэлт орчмын хэсгүүд'],
                  horizontal=True) if made_available else 'Шидэлт орчмын хэсгүүд'
    made=view=='Оноогоор дууссан довтолгоо'
    if made:
        intervals=[MADE_ATTACK]
    saved={}
    for interval in intervals:
        path=output_path(cfg,interval)
        if path.is_file():
            saved[interval]=json.loads(path.read_text())
    st.subheader('Монголын довтолгооны байрлалын heatmap')
    scope=MADE_ATTACK if made else st.selectbox('Heatmap-ийн хамрах хүрээ', [None,*intervals],
                       format_func=lambda v:'Бүх довтолгоо · нэгдсэн' if v is None else f'{v[0]:g}–{v[1]:g} сек')
    if scope is not None and scope not in saved:
        st.info('Энэ довтолгооны heatmap бэлтгэгдээгүй.')
        return
    selected=list(saved.values()) if scope is None else [saved[scope]]
    points=np.asarray([point for data in selected for point in data['points']])
    st.caption(f"{sum(bool(d['points']) for d in selected)}/{len(intervals) if scope is None else 1} довтолгооноос байрлал авсан · "
               f"{sum(d['aligned'] for d in selected)}/{sum(d['samples'] for d in selected)} кадр таарсан · {len(points)} ажиглалт")
    if not len(points):
        st.info('Талбайд буулгах боломжтой tracking координат олдсонгүй.')
        return
    tracks=sorted({int(row[3]) for row in points}) if scope is not None else []
    if tracks:
        track_scope=st.selectbox('Байрлалын зурагт харуулах track', ['Бүх track',*tracks])
        if track_scope!='Бүх track':
            points=points[points[:,3]==track_scope]
    _,x,y,_=points.T
    if made:
        st.write('**72.3–89.5 сек · Монгол 0 → 1**')
        st.caption('Эх дүрсийн тоймоор авсан ойролцоо интервал. Монгол бөмбөг авснаас эхэлж, цагирагт ойр довтолгоогоор оноо авсан.')
    figure, ax, counts = plot_court(x, y, made)
    if tracks and st.checkbox('Хөдөлгөөний зам харуулах', value=True):
        for track in tracks:
            rows=points[points[:,3]==track]
            if not len(rows):
                continue
            for segment in np.split(rows,np.flatnonzero(np.diff(rows[:,0])>.15)+1):
                ax.plot(segment[:,1],segment[:,2],color='#ffae45' if made else '#42e8ff',linewidth=1)
            if made:
                ax.scatter(*rows[0,1:3],marker='o',facecolors='none',edgecolors='white',s=26)
                ax.scatter(*rows[-1,1:3],marker='x',color='#ffae45',s=30)
            ax.annotate(f'T{track}',rows[-1,1:3],color='white',fontsize=9)
    if made:ax.set_title('○ Track эхэлсэн цэг     × Track дууссан цэг')
    image=BytesIO()
    figure.savefig(image,format='png',dpi=150)
    st.image(image.getvalue(),width="stretch")
    row,col=np.unravel_index(counts.argmax(),counts.shape)
    st.write(f'Хамгийн олон ажиглалттай бүс · зүүн талаас {col/2:g}–{(col+1)/2:g} м, цагирагтай суурь шугамаас {row/2:g}–{(row+1)/2:g} м · {int(counts[row,col])} ажиглалт')
    st.caption('Талбайн шугамыг гараар ойролцоогоор тааруулсан туршилт. Өнгө нь байрлалын давтамжийг харуулна. T дугаар нь тухайн хэсгийн түр ID. Зам нь дараалсан, харагдсан цэгүүдийг холбодог.')

def plot_court(x, y, made):
    import numpy as np
    from matplotlib.figure import Figure
    from matplotlib.patches import Arc, Circle, Rectangle

    counts,_,_=np.histogram2d(y,x,bins=(22,30),range=((0,11),(0,15)))
    figure=Figure(figsize=(12,8),layout='constrained')
    ax=figure.subplots()
    ax.set_facecolor('#172332')
    colored=ax.imshow(np.ma.masked_equal(counts,0),extent=(0,15,11,0),cmap='PuBuGn' if made else 'YlOrRd',origin='upper')
    ax.add_patch(Rectangle((0,0),15,11,fill=False,edgecolor='white'))
    ax.add_patch(Rectangle((5.05,0),4.9,5.8,fill=False,edgecolor='white'))
    ax.add_patch(Circle((7.5,1.575),.225,fill=False,edgecolor='white'))
    ax.add_patch(Arc((7.5,1.575),13.5,13.5,theta1=-6,theta2=186,color='white'))
    ax.set(xlim=(0,15),ylim=(11,0),xticks=[],yticks=[],aspect='equal')
    figure.colorbar(colored,ax=ax,label='Tracking ажиглалт / 0.5 × 0.5 м')
    return figure, ax, counts


def court_heatmap(points):
    x, y = zip(*points)
    figure, _, _ = plot_court(x, y, True)
    st.pyplot(figure)

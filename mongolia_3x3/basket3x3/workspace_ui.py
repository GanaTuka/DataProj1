"""Shared presentation for the match workspaces."""
import streamlit as st

STATUS = {
    'complete': ('Completed', '#80e5bc'), 'running': ('Running', '#8cd6ff'),
    'paused': ('Paused', '#ffcf85'), 'partial': ('Partial results', '#ffcf85'),
    'blocked': ('Blocked', '#ffa7b2'), 'failed': ('Failed', '#ffa7b2'),
    'cancelled': ('Cancelled', '#b3becd'), 'pending': ('Pending', '#b3becd'),
}


def state(status):
    return STATUS.get(status, (status.replace('_', ' ').capitalize(), '#b3becd'))[0]


def workspace_style():
    st.html("""
    <style>
    [data-testid="stMainBlockContainer"] {max-width: 1550px; padding-top: 3.8rem;}
    [data-testid="stMain"] h1 {font-size: 1.65rem; letter-spacing: -.025em; padding: .25rem 0;}
    [data-testid="stMain"] h2 {font-size: 1.35rem;}
    [data-testid="stMain"] h3 {font-size: 1.13rem; padding: .3rem 0;}
    [data-testid="stMain"] [data-testid="stMetric"] {background: #111b28; border-radius: .65rem;}
    [data-testid="stMain"] [data-testid="stMetricValue"] {font-size: 1.6rem; font-variant-numeric: tabular-nums;}
    [data-testid="stSidebar"] [role="radiogroup"] label {padding: .45rem .65rem; border-radius: .45rem;}
    [data-testid="stSidebar"] [role="radiogroup"] label:has(input:checked) {background: #1c3841; color: #8bf3df;}
    [data-testid="stSidebar"] [role="radiogroup"] label:hover {background: #233547;}
    [data-testid="stSidebar"] label:focus-within {outline: 2px solid #67dfc8;}
    [data-testid="stMain"] video {border-radius: .6rem;}
    [data-testid="stMetricLabel"] p {white-space: normal; overflow-wrap: anywhere;}
    @media(max-width: 1100px) {
      [data-testid="stMainBlockContainer"] {padding-inline: 1.5rem;}
      [data-testid="stMain"] [data-testid="stMetric"] {padding: .55rem;}
    }
    @media(max-width: 850px) {
      [data-testid="stMainBlockContainer"] {padding-inline: 1rem;}
      [data-testid="stMain"] h1 {font-size: 1.35rem; overflow-wrap:anywhere;}
    }
    </style>
    """)


def metrics(items):
    for col,(label,value) in zip(st.columns(len(items)),items):
        col.metric(label,value,border=True)


def page_header(workspace, match=None, generation=None):
    title, status = st.columns([3,1], vertical_alignment='center')
    with title:
        st.title(workspace)
        if match:
            st.write(match['title'])
    if generation:
        with status:
            kind = generation['status']
            color = {'complete':'green','running':'blue','blocked':'red','failed':'red',
                     'partial':'orange','paused':'orange'}.get(kind,'gray')
            st.badge(state(kind), color=color)
            st.caption(f"Generation · {generation['id'][:10]}")


def progress_stage(label, current, maximum, overall, unit):
    if maximum and current >= maximum - 1e-6:
        status = 'Completed'
    elif current:
        status = 'In progress' if overall == 'running' else state(overall)
    else:
        status = 'Pending'
    st.progress(min(1., current / maximum) if maximum else 0.,
                text=f'{label} · {status} · {current:g}/{maximum:g} {unit}')

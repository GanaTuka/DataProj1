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


def page_header(workspace, match=None, generation=None):
    st.title(workspace)
    if match:
        st.markdown(f"**{match['title']}**")
    if generation:
        label, color = STATUS.get(generation['status'], (state(generation['status']), '#b3becd'))
        st.markdown(f":{ 'green' if color == '#80e5bc' else 'gray' }-badge[{label}] "
                    f"Generation `{generation['id'][:10]}`")


def progress_stage(label, current, maximum, overall, unit):
    if maximum and current >= maximum - 1e-6:
        status = 'Completed'
    elif current:
        status = 'In progress' if overall == 'running' else state(overall)
    else:
        status = 'Pending'
    st.progress(min(1., current / maximum) if maximum else 0.,
                text=f'{label} · {status} · {current:g}/{maximum:g} {unit}')

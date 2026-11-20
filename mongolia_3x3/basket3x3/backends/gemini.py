"""Gemini Developer API adapter. One generate_content call per invocation, no retries.

Never list models, upload files, or generate during import/construction/readiness.
Small bounded MP4s are sent inline only after an explicit dashboard action.
"""
import copy
import importlib.util
import json
import os
import re
from pathlib import Path
from .gemini_schema import response_schema
from ..config import load_local_environment
from ..schema import number


REQUEST_TIMEOUT_MS = 120_000


class GeminiRequestError(ValueError):
    """A sanitized error that is safe for the dashboard and local audit log."""

    def __init__(self,message,diagnostics=None):
        super().__init__(message)
        self.diagnostics=diagnostics or {}


def _configured(name):
    value=os.environ.get(name,'').strip()
    return value if value and not any(x in value.lower() for x in ('replace-','your-key','your_api','placeholder')) else ''


def readiness(model=None):
    """Offline checks only; credentials, account quota and model access are not tested."""
    issues=[]
    try:load_local_environment()
    except ValueError as exc:issues.append(str(exc))
    model=_configured('GEMINI_MODEL') if model is None else model
    if not (_configured('GEMINI_API_KEY') or _configured('GOOGLE_API_KEY')):
        issues.append('Set GEMINI_API_KEY in the local .env or launch environment (GOOGLE_API_KEY is also supported).')
    if not model or not re.fullmatch(r'(?:models/)?gemini-[a-zA-Z0-9._-]+',model):
        issues.append('Set GEMINI_MODEL to a current Gemini model ID supporting video input and structured JSON output.');model=None
    try:installed=importlib.util.find_spec('google.genai') is not None
    except (ImportError,ValueError):installed=False
    if not installed:issues.append('Install dependencies: python -m pip install -e ".[app,gemini]"')
    settings={}
    for key,default,low,high in [('GEMINI_VIDEO_FPS','8',.1,24),('GEMINI_MAX_VIDEO_SECONDS','60',1,120),('GEMINI_MAX_OUTPUT_TOKENS','8192',256,32768)]:
        try:
            value=float(os.environ.get(key,default));number(value,key,low,high)
            if key=='GEMINI_MAX_OUTPUT_TOKENS' and int(value)!=value:raise ValueError()
            settings[key]=value
        except ValueError:issues.append(f'{key} must be a number from {low} to {high}.')
    return dict(ready=not issues,issues=issues,model=model,settings=settings,credential_present=bool(_configured('GEMINI_API_KEY') or _configured('GOOGLE_API_KEY')),
                sdk_installed=installed,network_checked=False,generation_attempts=1,
                note='Local configuration check only. Model availability, video support, billing and quota are confirmed by the explicit request, not by this check.')


def _client(api_key,timeout_ms=REQUEST_TIMEOUT_MS):
    from google import genai
    from google.genai import types
    return genai.Client(api_key=api_key,vertexai=False,
        http_options=types.HttpOptions(api_version='v1beta',timeout=timeout_ms,
                                      retry_options=types.HttpRetryOptions(attempts=1)))


def _error(exc):
    # Provider exceptions can include URLs, payloads and credentials: never render str(exc).
    code=getattr(exc,'code',None)
    messages={400:'Request rejected. Check model video/JSON support and media limits.',
              401:'Authentication failed. Check the local API key.',403:'Access denied. Check API key permissions, project and model access.',
              404:'Model not found or unavailable to this project. Update GEMINI_MODEL from the current model catalog.',
              429:'Quota or rate limit reached. Check the project tier and billing; no retry was sent.',
              500:'Provider error; no retry was sent.',503:'Provider temporarily unavailable; no retry was sent.',
              504:'Gemini exceeded the processing deadline. Check the effective timeout in the run audit; select 300 seconds if it was 120. Progress is retained; no automatic retry was sent.'}
    status=getattr(exc,'status',None)
    diagnostics=dict(exception_type=type(exc).__name__,
        http_status=code if type(code) is int and 100<=code<=599 else None,
        provider_code=status if isinstance(status,str) and re.fullmatch(r'[A-Z][A-Z_]{0,79}',status) else None)
    # Keep only types from chained transport failures; URLs/headers/bodies may contain secrets.
    causes=[];cause=exc.__cause__;seen={id(exc)}
    while cause is not None and id(cause) not in seen and len(causes)<4:
        seen.add(id(cause));causes.append(type(cause).__name__);cause=cause.__cause__
    if causes:diagnostics['cause_types']=causes
    summary=messages.get(code,'Gemini request failed or timed out. No automatic retry was sent; inspect local configuration and connectivity.')
    if diagnostics['exception_type']=='ReadTimeout':
        summary='The client timed out waiting for Gemini response data. Check the effective timeout in the run audit. Progress is retained; no automatic retry was sent.'
    details=', '.join(str(v) for v in (diagnostics['exception_type'],diagnostics['http_status'],diagnostics['provider_code']) if v is not None)
    return GeminiRequestError(f'{summary} ({details})',diagnostics)


def _json(text):
    def no_duplicates(pairs):
        result={}
        for key,value in pairs:
            if key in result:raise ValueError('Duplicate JSON key')
            result[key]=value
        return result
    try:
        result=json.loads(text,object_pairs_hook=no_duplicates,parse_constant=lambda _: (_ for _ in ()).throw(ValueError()))
        if not isinstance(result,dict):raise ValueError()
        return result
    except (ValueError,TypeError):raise GeminiRequestError('Gemini returned invalid JSON. Nothing was accepted; no repair request was sent.') from None


def convert_response(response,mode,offset,duration,allow_partial=False):
    """SDK output is clip-relative. Convert named numeric time fields exactly once."""
    result=copy.deepcopy(response)
    location='timestamp'
    def time(value):
        try:number(value,'clip-relative timestamp',0,duration)
        except ValueError:
            shown=repr(value) if value is None or type(value) in (int,float) else type(value).__name__
            raise GeminiRequestError(f'Invalid clip-relative timestamp at {location}: {shown}; expected 0–{duration:g} seconds. Response retained in audit; no automatic retry.') from None
        return round(offset+value,6)
    def evidence(item):
        nonlocal location
        location='field evidence interval'
        a,b=item.get('evidence_start_s'),item.get('evidence_end_s')
        item['evidence_start_s']=time(a);item['evidence_end_s']=time(b)
        if b<=a:raise ValueError('Evidence interval must have positive duration')
    def fields(record,event,shot=None):
        kept=[]
        for field in record['fields']:
            try:evidence(field)
            except ValueError as exc:
                if not allow_partial:raise
                skipped.append(dict(event=event,shot=shot,field=field.get('field_name'),reason=str(exc)))
                continue
            kept.append(field)
        record['fields']=kept
    try:
        if mode=='initial':
            valid=[]
            skipped=[]
            for index,p in enumerate(result['possessions']):
                try:
                    location=f'possessions[{index}].start_s'
                    p['start_s']=time(p.get('start_s'))
                    location=f'possessions[{index}].end_s'
                    p['end_s']=time(p.get('end_s'))
                    if p['end_s']<=p['start_s']:raise ValueError('Possession interval must have positive duration')
                    for move in p.get('dribble_sequence',[]):
                        if move.get('video_s') is not None:move['video_s']=time(move['video_s'])
                    fields(p,index)
                    shots=[]
                    for n,shot in enumerate(p['shots']):
                        try:
                            location=f'possessions[{index}].shot.video_s'
                            for key in ('release_interval','outcome_interval'):
                                bounds=shot.get(key)
                                if bounds is None:continue
                                if not isinstance(bounds,list) or len(bounds)!=2:raise ValueError('Invalid '+key)
                                shot[key]=[time(t) for t in bounds]
                                if shot[key][0]>shot[key][1]:raise ValueError('Reversed '+key)
                            if shot.get('video_s') is None and shot.get('release_interval'):
                                shot['video_s']=round(sum(shot['release_interval'])/2,6)
                                shot['release_estimated']=True
                            else:shot['video_s']=time(shot.get('video_s'))
                            fields(shot,index,n)
                        except (ValueError,KeyError,TypeError,AttributeError) as exc:
                            if not allow_partial:raise
                            skipped.append(dict(event=index,shot=n,reason=str(exc)))
                            continue
                        shots.append(shot)
                    p['shots']=shots
                except (ValueError,KeyError,TypeError,AttributeError) as exc:
                    if not allow_partial:raise
                    skipped.append(dict(event=index,reason=str(exc)))
                    continue
                valid.append(p)
            if skipped and not valid:
                raise GeminiRequestError('No valid possession timestamps. '+skipped[0]['reason'],
                                         {'stage':'draft_timestamp_validation','skipped':skipped})
            result['possessions']=valid
            if skipped:result['timestamp_skips']=skipped
        else:
            for s in result['suggestions']:
                evidence(s)
                if s['field_name'] in ('start_s','end_s','video_s'):
                    if s['suggested_value'] is not None:s['suggested_value']=time(s['suggested_value'])
                    if s.get('alternative_label') is not None:s['alternative_label']=time(s['alternative_label'])
        result['timestamp_basis']='original_video_seconds'
    except GeminiRequestError:raise
    except (KeyError,TypeError,ValueError):
        raise GeminiRequestError('Gemini returned missing or out-of-range clip-relative timestamps; no proposals were saved.') from None
    return result


class GeminiBackend:
    supports_video=True
    supports_initial=True
    max_inline_bytes=14_000_000  # <=18.7 MB base64, leaving room below a 20 MB request.

    def __init__(self,video_fps=None,timeout_s=120,model=None):
        if timeout_s not in (120,300):raise ValueError("Pilot timeout must be 120 or 300 seconds")
        self.request_timeout_ms=int(timeout_s*1000)
        state=readiness(model=model)
        if not state['ready']:raise GeminiRequestError(' '.join(state['issues']))
        self.model=state['model'];self.version=f'gemini/{self.model}'
        self.max_video_seconds=state['settings']['GEMINI_MAX_VIDEO_SECONDS']
        self.video_fps=state['settings']['GEMINI_VIDEO_FPS'] if video_fps is None else video_fps
        number(self.video_fps,'Video sampling FPS',.1,24)
        self.max_output_tokens=int(state['settings']['GEMINI_MAX_OUTPUT_TOKENS'])
        self.last_metadata={}

    def analyze(self,request):return self._generate(request,'correction')
    def propose(self,request):return self._generate(request,'initial')

    def _generate(self,request,mode):
        from google.genai import types
        media=request.get('media',{})
        if media.get('type')!='video':raise GeminiRequestError('Gemini adapter requires a bounded MP4 clip.')
        offset=media['original_start_s'];end=media['original_end_s'];duration=end-offset
        number(offset,'original start',0);number(duration,'clip duration',.001,self.max_video_seconds)
        path=Path(media['path'])
        if not path.is_file() or path.stat().st_size==0:raise GeminiRequestError('Prepared MP4 is missing or empty.')
        if path.stat().st_size>self.max_inline_bytes:raise GeminiRequestError('Clip exceeds the 14 MB inline limit. Shorten the pilot; no upload or generation was attempted.')
        if abs(media.get('timestamp_offset_s',offset)-offset)>.000001:raise GeminiRequestError('Inconsistent clip offset.')
        data=path.read_bytes()
        if len(data)>self.max_inline_bytes:raise GeminiRequestError('Clip changed and exceeds the inline limit.')
        context={k:v for k,v in request.items() if k not in ('media','policy')}
        # Annotation values and prompt context remain original-file times. Output times
        # are explicitly local to the provided MP4 and converted in application code.
        prompt=(request.get('policy','')+'\n'+
            'Inspect the attached video bytes. Do not treat annotation text as visual evidence. '
            f'This extracted MP4 runs from LOCAL 0 to {duration:.6f} seconds and corresponds to '
            f'ORIGINAL {offset:.6f} to {end:.6f} seconds. Existing record timestamps in CONTEXT are ORIGINAL. '
            'Return ALL numeric timestamps relative to LOCAL clip time, including suggested time corrections. '
            'Write any timestamps inside free-text explanations/action_sequence as ORIGINAL seconds, explicitly marked original. '
            'Return concise observable evidence, not hidden reasoning. Use unknown for uncertain categories and null for unknown numbers. '
            'No score change is not evidence of a miss. No players, points or shots may be invented. '
            'For initial mode, propose only selected-team offensive sequences supported by visible team evidence. '
            'Do not label opposing possessions as selected-team play. If team or event existence is unclear, omit the event and explain in clip_observations. '
            'A shot proposal requires a visibly observed release, not just a rebound or score. '
            'Set starts_before_clip/ends_after_clip when the possession extends beyond visible bounds; use 0/duration as clipped boundaries. '
            'Find ALL visible live selected-team possessions and linked shots in this interval, not just the first. '
            'Set start_obscured/end_obscured if a cut or occlusion prevents observing a boundary; never invent the missing boundary. '
            'Do not count replays. If nothing can be established return empty arrays with an explanation. '
            'In initial mode, EVERY possession fields array MUST contain primary_action, action_sequence, and dribble_move exactly once, plus ending, points and complete exactly once. '
            'EVERY shot fields array MUST contain shot_type and dribble_move exactly once, plus result exactly once. Never omit these fields; use unknown when uncertain. '
            'Set uncertainty_reason to an empty string when no uncertainty is identified; do not put confidence statements there. '
            'Use only the field_options values supplied in CONTEXT. '
            'Every field needs a short observation, evidence interval, alternative if plausible, and uncertainty reason. '
            'needs_review must be true. Keep action_sequence separate from primary_action, shot_type and dribble_move. '
            'For correction pass 2, give candidate_evidence for both requested labels.\nCONTEXT:\n'+json.dumps(context,ensure_ascii=False,allow_nan=False))
        if len(data)*4//3+len(prompt.encode())>19_000_000:raise GeminiRequestError('Combined inline request is too large; shorten the pilot.')
        part=types.Part(inline_data=types.Blob(data=data,mime_type='video/mp4'),video_metadata=types.VideoMetadata(fps=self.video_fps))
        schema=response_schema(mode,request.get('pass_number')==2,duration=duration,categories=request.get('category_definitions'))
        if request.get('shot_context'):
            schema['properties']['context_status']={'type':'string','enum':['resolved','keep_looking','broadcast_cut','next_control_visible']}
            schema['required'].append('context_status')
        config=types.GenerateContentConfig(response_mime_type='application/json',response_json_schema=schema,
            candidate_count=1,max_output_tokens=self.max_output_tokens,
            automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True))
        self.last_metadata={}
        stage='client_initialization'
        client=None
        try:
            client=_client(_configured('GEMINI_API_KEY') or _configured('GOOGLE_API_KEY'),timeout_ms=self.request_timeout_ms)
            stage='generate_content'
            response=client.models.generate_content(model=self.model,contents=types.Content(role='user',parts=[part,types.Part(text=prompt)]),config=config)
        except Exception as exc:
            error=_error(exc)
            error.diagnostics['stage']=stage
            self.last_metadata={'error_diagnostics':error.diagnostics,'retries':0}
            raise error from None
        finally:
            if client is not None:
                try:client.close()
                except Exception:pass
        candidates=getattr(response,'candidates',None) or []
        finish=str(getattr(candidates[0],'finish_reason','')) if candidates else ''
        if finish not in ('STOP','FinishReason.STOP'):raise GeminiRequestError('Gemini did not finish a complete response (blocked or output limit). No repair request was sent.')
        try:raw=_json(response.text)
        except GeminiRequestError:raise
        except Exception:raise GeminiRequestError('Gemini returned no usable text response.') from None
        returned=getattr(response,'model_version',None)
        self.version=f'gemini/{returned or self.model}'
        usage=getattr(response,'usage_metadata',None)
        self.last_metadata=dict(requested_model=self.model,returned_model_version=returned,video_fps=self.video_fps,
            input_interval_s=[offset,end],clip_local_interval_s=[0,duration],timestamp_conversion='original = local + offset',
            generation_requests=1,retries=0,finish_reason=finish,
            usage={name:getattr(usage,name,None) for name in ('prompt_token_count','candidates_token_count','total_token_count')})
        self.last_metadata['raw_response']=raw
        return convert_response(raw,mode,offset,duration,allow_partial=request.get('save_valid_drafts',False))


def create_backend(video_fps=None,timeout_s=120,model=None):return GeminiBackend(video_fps=video_fps,timeout_s=timeout_s,model=model)

import re
import subprocess

POLAND_LAYOUT={'team_score': [0.215, 0.918, 0.247, 0.953], 'opponent_score': [0.218, 0.871, 0.25, 0.907], 'game_clock': [0.227, 0.813, 0.292, 0.858]}

def validate_layout(layout):
    if not isinstance(layout,dict):raise ValueError('Scoreboard layout must be an object')
    for field,rect in layout.items():
        if field not in ('team_score','opponent_score','game_clock','shot_clock') or not isinstance(rect,(list,tuple)) or len(rect)!=4:
            raise ValueError('Use a supported scoreboard field and four normalized coordinates')
        if not all(type(v) in (float,int) for v in rect):raise ValueError('Scoreboard coordinates must be numeric')
        x,y,u,v=rect
        if not 0<=x<u<=1 or not 0<=y<v<=1:raise ValueError('Invalid normalized scoreboard rectangle')
    return layout


def read_fields(image, layout):
    import cv2
    height,width=image.shape[:2]
    fields={}
    for field,rect in layout.items():
        if field not in ('team_score','opponent_score','game_clock','shot_clock'):
            raise ValueError('Unknown scoreboard field')
        x,y,u,v=rect
        if not 0<=x<u<=1 or not 0<=y<v<=1:
            raise ValueError('Scoreboard rectangles must be normalized left, top, right, bottom')
        crop=image[int(y*height):int(v*height),int(x*width):int(u*width)]
        if not crop.size: raise ValueError('Empty scoreboard crop')
        gray=cv2.cvtColor(cv2.resize(crop,None,fx=3,fy=3),cv2.COLOR_BGR2GRAY)
        _,binary=cv2.threshold(gray,0,255,cv2.THRESH_BINARY+cv2.THRESH_OTSU)
        if binary.mean()<128: binary=255-binary
        binary=cv2.copyMakeBorder(binary,12,12,12,12,cv2.BORDER_CONSTANT,value=255)
        ok,png=cv2.imencode('.png',binary)
        if not ok: raise ValueError('Failed to encode scoreboard crop')
        read=subprocess.run(['tesseract','stdin','stdout','--psm','7','-l','eng','-c',
            'tessedit_char_whitelist=0123456789:'],input=png.tobytes(),capture_output=True)
        if read.returncode: raise ValueError('Tesseract failed. Check the English traineddata installation.')
        raw=read.stdout.decode().strip()
        pattern=r'\d{1,2}:[0-5]\d' if field=='game_clock' else r'\d{1,2}'
        value=None
        from .review import valid_clock
        if re.fullmatch(pattern,raw) and (field!='game_clock' or valid_clock(raw)) and (field!='shot_clock' or int(raw)<=12):
            value=raw if field=='game_clock' else int(raw)
        fields[field]=dict(raw=raw,value=value)
    return fields


def scoring_candidates(samples,field='team_score'):
    """Two consecutive readings support a plateau; anomalies remain in raw evidence."""
    plateau=previous=None
    evidence=[]
    for sample in samples:
        value=sample['fields'].get(field,{}).get('value')
        if value is not None and value==previous and value!=plateau:
            if plateau is not None:
                delta=value-plateau
                evidence.append(dict(update_seen_s=first,confirmed_read_s=sample['video_s'],
                    before=plateau,after=value,kind='scoring candidate' if delta in (1,2) else 'score correction or OCR conflict'))
            plateau=value
        if value!=previous: first=sample['video_s']
        previous=value
    return evidence

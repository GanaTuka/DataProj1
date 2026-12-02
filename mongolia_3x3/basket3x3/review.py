import math

def valid_clock(value):
    try:
        parts=str(value).split(':')
        if len(parts)==2:return parts[0].isdigit() and 0<=int(parts[0])<=10 and 0<=float(parts[1])<60 and (int(parts[0])<10 or float(parts[1])==0)
        return len(parts)==1 and 0<=float(parts[0])<=600 and math.isfinite(float(parts[0]))
    except ValueError:return False

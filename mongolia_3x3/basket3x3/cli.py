import argparse
import json
import os
from pathlib import Path
from .generation import connect,bundle
from .autonomous import start,run_analysis


def main():
    p=argparse.ArgumentParser(description='Autonomous basketball analysis')
    p.add_argument('--db',default='data/autonomous.sqlite')
    sub=p.add_subparsers(dest='command',required=True)
    sub.add_parser('matches')
    ev=sub.add_parser('evaluate',help='Evaluate frozen predictions against independent passage references')
    ev.add_argument('passages',type=Path)
    a=sub.add_parser('run');a.add_argument('match');a.add_argument('--interval',type=float,nargs=2)
    a.add_argument('--model',default=os.getenv('BASKET3X3_MODEL','qwen3-vl:2b-instruct'));a.add_argument('--budget',type=int,default=3)
    a.add_argument('--new',action='store_true')
    for name in ('resume','pause','cancel','status','export'):
        a=sub.add_parser(name);a.add_argument('generation')
        if name=='export':a.add_argument('file')
    args=p.parse_args()
    if args.command=='evaluate':
        from .evaluation import detection_metrics
        print(json.dumps(detection_metrics(json.loads(args.passages.read_text())),indent=2))
        return
    db=connect(args.db)
    try:
        if args.command=='matches':
            print(json.dumps([json.loads(r[0]) for r in db.execute('select metadata from matches')],indent=2));return
        if args.command in ('run','resume'):
            key=start(db,args.match,args.interval,args.model,args.budget,args.new) if args.command=='run' else args.generation
            print(key,flush=True);run_analysis(db,key);return
        key=args.generation
        if not db.execute('select 1 from runs where id=?',(key,)).fetchone():raise ValueError('Unknown generation')
        if args.command=='export':
            data=bundle(db,key)
            with Path(args.file).open('x') as f:json.dump(data,f)
        elif args.command=='status':
            from .summary import summary
            print(json.dumps(summary(db,key),indent=2))

        else:
            with db:db.execute("update runs set status=? where id=? and status not in ('complete','cancelled')",
                ('paused' if args.command=='pause' else 'cancelled',key))
    finally:db.close()

if __name__=='__main__':main()

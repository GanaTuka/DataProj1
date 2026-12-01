import argparse
import csv
import io
import json
from pathlib import Path
from .store import Store
from .analytics import shot_summary, tactic_summary, quality


def main():
    parser = argparse.ArgumentParser(description="Mongolia women's 3x3 analysis")
    parser.add_argument("--db", default="data/project.sqlite")
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("init")
    sub.add_parser("games")
    p = sub.add_parser("inspect"); p.add_argument("video")
    p = sub.add_parser("report"); p.add_argument("game_id")
    p = sub.add_parser("export"); p.add_argument("game_id"); p.add_argument("--out", default="outputs/export")
    p = sub.add_parser("review-import")
    p.add_argument("game_id"); p.add_argument("--possessions", required=True); p.add_argument("--shots", required=True)
    p = sub.add_parser("review-queue"); p.add_argument("game_id")
    p = sub.add_parser("validate"); p.add_argument("game_id")
    p = sub.add_parser('prepare-media');p.add_argument('game_id')
    p.add_argument('--start',type=float,required=True);p.add_argument('--end',type=float,required=True)
    p.add_argument('--event',type=float,action='append',default=[])
    p.add_argument('--out',default='outputs/prepared_media')
    p = sub.add_parser('analyze');p.add_argument('game_id');p.add_argument('possession_id')
    p.add_argument('--context',type=float,default=3);p.add_argument('--coarse-fps',type=float,default=1)
    p.add_argument('--dense-fps',type=float,default=12);p.add_argument('--max-frames',type=int,default=192)
    p = sub.add_parser('evaluate');p.add_argument('--split',choices=['tuning','held_out'],default='held_out')
    p = sub.add_parser("calibrate-frame")
    p.add_argument("landmarks", help="Single-frame pixel and court landmarks JSON")
    p = sub.add_parser("evaluate-passages")
    p.add_argument("json_file", help="Independently labelled passages and frozen predictions")
    p = sub.add_parser("scan-scenes")
    p.add_argument("game_id")
    p.add_argument("--limit", type=int, help="Maximum new 60-second windows for this invocation")
    p = sub.add_parser("track")
    p.add_argument("video"); p.add_argument("--out", default="outputs/tracking")
    p.add_argument("--start", type=float, default=0); p.add_argument("--seconds", type=float, default=30)
    p.add_argument("--device", default="auto"); p.add_argument("--imgsz", type=int, default=640)
    p.add_argument("--model", default="yolo11n.pt")
    args = parser.parse_args()
    store = None
    try:
        if args.cmd == "calibrate-frame":
            from .calibration import fit_frame
            result=fit_frame(json.loads(Path(args.landmarks).read_text()))
        elif args.cmd == "evaluate-passages":
            from .evaluation import detection_metrics
            result=detection_metrics(json.loads(Path(args.json_file).read_text()))
        elif args.cmd == "inspect":
            from .video import inspect_video
            result = inspect_video(args.video)
        elif args.cmd == "track":
            from .tracking import track
            result = track(args.video, args.out, args.start, args.seconds, args.model, args.device, args.imgsz)
        else:
            store = Store(args.db)
            if args.cmd == 'scan-scenes':
                from .scenes import scan_match
                result = scan_match(store, args.game_id, limit=args.limit)
            elif args.cmd == 'prepare-media':
                from .inference import Sampling,frame_packet
                from .video import review_clip
                game=store.game(args.game_id)
                if not 0<=args.start<args.end<=game['duration_s']:raise ValueError('Invalid original-video interval')
                if Path(args.out).exists():raise ValueError('Output exists; choose a new --out directory')
                result=frame_packet(game['video_path'],args.start,args.end,Sampling(),args.event,out=args.out)
                result['review_clip']=str(review_clip(game['video_path'],args.start,args.end))
            elif args.cmd == 'analyze':
                from .inference import Sampling,analyze_possession
                result=analyze_possession(store,args.game_id,args.possession_id,Sampling(context_s=args.context,coarse_fps=args.coarse_fps,dense_fps=args.dense_fps,max_frames=args.max_frames))
            elif args.cmd == 'evaluate':
                from .evaluation import evaluate
                result=evaluate(store,args.split)
            elif args.cmd == "init":
                result = {"database": args.db}
            elif args.cmd == "games":
                result = store.games()
            elif args.cmd == "review-import":
                from .review import import_csvs
                result = import_csvs(store, args.game_id, args.possessions, args.shots)
                if any(i['level']=='error' for i in result['issues']):
                    print(json.dumps(result,indent=2,ensure_ascii=False))
                    parser.exit(1,"CSV intake blocked; annotations preserved.\n")
            elif args.cmd == "review-queue":
                from .review import queue
                result = queue(store,args.game_id)
            elif args.cmd == "validate":
                from .review import validate_bundle
                result=validate_bundle(store.game(args.game_id),store.records(args.game_id,'possession'),store.records(args.game_id,'shot'))
                if any(i['level']=='error' for i in result):
                    print(json.dumps(result,indent=2,ensure_ascii=False));parser.exit(1,"Validation failed.\n")
            else:
                bundle = store.export(args.game_id)
                shots, poss = bundle["shots"], bundle["possessions"]
                if args.cmd == "report":
                    result = dict(game=bundle["game"], quality=quality(shots, poss),
                                  shooting=shot_summary(shots, poss,team=bundle["game"]["team"]), tactics=tactic_summary(poss,shots,bundle["game"]["team"]))
                else:
                    from .review import validate_bundle
                    issues=validate_bundle(bundle['game'],poss,shots)
                    if any(i['level']=='error' for i in issues):
                        raise ValueError('Export blocked: '+json.dumps(issues,ensure_ascii=False))
                    out = Path(args.out); out.mkdir(parents=True, exist_ok=True)
                    if any((out / name).exists() for name in ("game.json", "shots.csv", "possessions.csv", "validation_report.json")):
                        raise ValueError("Export exists. Choose a new --out directory")
                    (out / "game.json").write_text(json.dumps(bundle, indent=2, ensure_ascii=False))
                    (out / 'validation_report.json').write_text(json.dumps(issues,indent=2,ensure_ascii=False))
                    from .review import csv_text
                    for name,kind in (("shots","shot"),("possessions","possession")):
                        (out / f"{name}.csv").write_text(csv_text(bundle[name],kind),encoding='utf-8')
                    result = {"export": str(out)}
        print(json.dumps(result, indent=2, ensure_ascii=False))
    except (ValueError, ImportError, OSError) as exc:
        parser.exit(1, f"Error: {exc}\n")
    finally:
        if store:
            store.close()


if __name__ == "__main__":
    main()

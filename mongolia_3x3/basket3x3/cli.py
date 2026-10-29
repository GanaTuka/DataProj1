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
    sub.add_parser("demo")
    sub.add_parser("games")
    p = sub.add_parser("inspect"); p.add_argument("video")
    p = sub.add_parser("report"); p.add_argument("game_id")
    p = sub.add_parser("export"); p.add_argument("game_id"); p.add_argument("--out", default="outputs/export")
    p = sub.add_parser("track")
    p.add_argument("video"); p.add_argument("--out", default="outputs/tracking")
    p.add_argument("--start", type=float, default=0); p.add_argument("--seconds", type=float, default=30)
    p.add_argument("--device", default="auto"); p.add_argument("--imgsz", type=int, default=640)
    p.add_argument("--model", default="yolo11n.pt")
    args = parser.parse_args()
    store = None
    try:
        if args.cmd == "inspect":
            from .video import inspect_video
            result = inspect_video(args.video)
        elif args.cmd == "track":
            from .tracking import track
            result = track(args.video, args.out, args.start, args.seconds, args.model, args.device, args.imgsz)
        else:
            store = Store(args.db)
            if args.cmd == "init":
                result = {"database": args.db}
            elif args.cmd == "demo":
                from .demo import seed
                result = {"synthetic_game": seed(store)}
            elif args.cmd == "games":
                result = store.games()
            else:
                bundle = store.export(args.game_id)
                shots, poss = bundle["shots"], bundle["possessions"]
                if args.cmd == "report":
                    result = dict(game=bundle["game"], quality=quality(shots, poss),
                                  shooting=shot_summary(shots, poss), tactics=tactic_summary(poss))
                else:
                    out = Path(args.out); out.mkdir(parents=True, exist_ok=True)
                    if (out / "game.json").exists():
                        raise ValueError("Export exists. Choose a new --out directory")
                    (out / "game.json").write_text(json.dumps(bundle, indent=2, ensure_ascii=False))
                    for name in ("shots", "possessions"):
                        rows = bundle[name]
                        if rows:
                            with (out / f"{name}.csv").open("w", newline="", encoding="utf-8") as f:
                                writer = csv.DictWriter(f, fieldnames=list(rows[0]))
                                writer.writeheader(); writer.writerows(rows)
                    result = {"export": str(out)}
        print(json.dumps(result, indent=2, ensure_ascii=False))
    except (ValueError, ImportError, OSError) as exc:
        parser.exit(1, f"Error: {exc}\n")
    finally:
        if store:
            store.close()


if __name__ == "__main__":
    main()

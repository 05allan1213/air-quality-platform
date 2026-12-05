"""Run on the dedicated collector: python -m scripts.s09_compare_station_hour."""

import argparse
import json
import os


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--batch", type=int, required=True)
    parser.add_argument("--actor", type=int, required=True)
    parser.add_argument(
        "--check-only", action="store_true", help="Verify A07 inventory; no source request"
    )
    args = parser.parse_args()
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
    import django

    django.setup()
    from collection.station_comparison import compare_once
    from observations.policy import actor

    from scripts.s09_station_hour_snapshot import load_a07_snapshot

    if args.check_only:
        actor(args.actor, "review_observation")
        snapshot = load_a07_snapshot(args.batch)
        result = dict(
            original_batch=snapshot.batch_id,
            hour=snapshot.hour.isoformat(),
            manifest=snapshot.manifest_count,
            cells=len(snapshot.cells),
            outbounds=0,
        )
    else:
        result = compare_once(args.batch, args.actor)
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()

"""Delete cached TTS audio not used for 7 days (#1752).

Run daily by cron (deploy/crontab.managed), from the repository root:
    python3 scripts/prune_tts_cache.py [--days N]

Audio is content-addressed by text+voice, so a deleted file is simply
generated again the next time the sentence or word is played.
"""
import argparse
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

import tts  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--days", type=int, default=tts.CACHE_DAYS)
    args = parser.parse_args()
    deleted, freed = tts.prune_cache(args.days)
    print(f"tts cache: deleted {deleted} file(s) not used for {args.days} days, "
          f"freed {freed / 1e6:.1f} MB")


if __name__ == "__main__":
    main()

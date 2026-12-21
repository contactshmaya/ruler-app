"""Daily photo-retention run (T-025, D-17; the numbers live in cloud/retention.py only).

    1. open jobs with no activity for INACTIVE_CLOSE_MONTHS are closed (closed_at = last activity + that);
    2. closed jobs without the training tick, closed PHOTO_RETENTION_DAYS ago or more, lose their photos, renders and
       any training copy (the job, maps and photo sizes stay; the job is marked photos_purged_at).
Idempotent: running it twice the same day does nothing the second time. Prints ids and counts only.
--dry-run writes nothing and lists what the real run would do now, also the jobs it would close AND purge in the
same run (inactive ≥ 6 months + 90 days). Before the first real run: a dry run on the target, list to the CTO.

Needs the engine's variables (names only): DATA_MODE=supabase, STORAGE_MODE=supabase, SUPABASE_URL,
SUPABASE_SECRET_KEY, RULER_ENV (required, T-027) and AUTH_MODE=supabase (the fake login is refused next to a Supabase adapter). Migration 20261219000001_photo_retention.sql must be applied first.
Run from server/:   .venv/Scripts/python scripts/retention_purge.py [--dry-run]
Exit: 0 = done · 1 = some job's delete failed (named; the next run tries again) · 2 = refused to run.

Schedule (T-033): the engine runs the same purge itself, every MAINTENANCE_INTERVAL_S (default 900 s), in its
maintenance thread (cloud/maintenance.py), together with the stale-reservation sweep and the lost-job check. No outside
cron is needed; this script stays for dry runs and a manual run.
"""
import logging
import sys
from datetime import datetime, timezone
from pathlib import Path

SERVER = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(SERVER))

from cloud import retention  # noqa: E402
from cloud.config import ConfigError, Settings  # noqa: E402
from cloud.supabase import SupabaseClient, SupabaseRepo, SupabaseStorage  # noqa: E402


def main(argv=None, env=None, *, transport=None, now=None, out=print) -> int:
    argv = sys.argv[1:] if argv is None else argv
    try:
        s = Settings.from_env(env)
    except ConfigError as e:
        out(f"retention purge not run: {e}")
        return 2
    if s.data_mode != "supabase" or s.storage_mode != "supabase":
        out("retention purge not run: DATA_MODE and STORAGE_MODE must be 'supabase' (the in-memory / local engine "
            "keeps nothing between runs)")
        return 2
    client = SupabaseClient(s.supabase_url, s.supabase_secret_key, transport=transport)
    try:
        rep = retention.run(SupabaseRepo(client), SupabaseStorage(client), now or datetime.now(timezone.utc),
                            dry_run="--dry-run" in argv)
    finally:
        client.close()
    dry = " (dry run: nothing changed)" if "--dry-run" in argv else ""
    out(f"retention: {len(rep.auto_closed)} jobs closed by inactivity, {len(rep.purged)} jobs purged, "
        f"{rep.objects} objects deleted{dry}")
    for pid in rep.auto_closed:
        out(f"  {'would close' if dry else 'closed'} (inactive): {pid}")
    for pid in rep.purged:
        out(f"  {'would purge' if dry else 'purged'}: {pid}")
    for pid in rep.skipped:
        out(f"  skipped (opened again during the run, not marked): {pid}")
    if rep.failed:
        out("  failed (tried again next run): " + ", ".join(rep.failed))
        return 1
    return 0


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    sys.exit(main())

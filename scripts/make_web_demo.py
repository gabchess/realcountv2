"""Regenerate the web demo's synthetic data and the scorer parity fixture.

  python scripts/make_web_demo.py          write the files
  python scripts/make_web_demo.py --check  exit 1 if any committed file is stale

Everything here is synthetic and seeded. snapshot.json (aggregate counts of the owner's own audit)
is written by "realcount export web" and only leak-checked here.
"""
from __future__ import annotations

import argparse
import csv
from datetime import datetime, timedelta, timezone
import io
import json
from pathlib import Path
import random
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from realcount import audit, export  # noqa: E402
from realcount.runner import Runner  # noqa: E402

DATA = ROOT / "web" / "demo" / "realcount" / "data"
FIXTURE = ROOT / "tests" / "fixtures" / "scoring-parity.json"
AS_OF = "2026-12-17T14:00:00Z"
WORDS = ("river", "mango", "pixel", "atlas", "comet", "delta", "ember", "fable", "grove", "harbor",
         "indigo", "juniper", "kettle", "lumen", "maple", "nova", "orbit", "pepper", "quartz", "raven")
BIOS = (None, "", "  ", "coffee, code and long walks", "DM for promo", "crypto signals daily",
        "I dislike giveaways", "builder. dad. runner.", "giveaway every friday", "onlyfans link below")


def iso(moment: datetime) -> str:
    return moment.strftime("%Y-%m-%dT%H:%M:%S.000Z")


def synthetic_users(seed: int, count: int) -> list[dict]:
    rng = random.Random(seed)
    now = datetime(2026, 12, 17, 14, tzinfo=timezone.utc)
    users = []
    for i in range(count):
        handle = rng.choice(WORDS) + (str(rng.randint(100000, 9999999)) if rng.random() < 0.08 else rng.choice(WORDS))
        posts = 0 if rng.random() < 0.02 else rng.randint(1, 20000)
        created = now - timedelta(days=rng.choice((5, 20, 200, 900, 2400, 4000)))
        last = None if posts == 0 else now - timedelta(days=rng.choice((1, 10, 45, 75, 120, 400, 1500)))
        followers = rng.choice((3, 20, 45, 300, 1200, 20000))
        following = rng.choice((10, 200, 1500, 2500, 5000))
        user = {"id": f"s{i:05d}", "username": f"{handle}{i}", "created_at": iso(created),
                "public_metrics": {"followers_count": followers, "following_count": following, "post_count": posts},
                "profile_image_url": "https://example.invalid/" + ("default_profile_images/x.png" if rng.random() < 0.05 else "u.png"),
                "verified": rng.random() < 0.1, "protected": rng.random() < 0.04,
                "connection_status": ["following", "followed_by"] if rng.random() < 0.15 else ["followed_by"]}
        bio = rng.choice(BIOS)
        if bio is not None:
            user["description"] = bio
        if last is not None:
            user["last_post_at"] = iso(last)
        users.append(user)
    return users


def parity_fixture() -> dict:
    """Synthetic X-shaped snapshot plus what realcount.audit makes of it. The browser scorer must agree."""
    users, posts = [], []
    rng = random.Random(5)
    for i, u in enumerate(synthetic_users(7, 400)):
        last = u.pop("last_post_at", None)
        if last is not None:
            if rng.random() < 0.15:  # no lookup: the post time comes from the snowflake id
                moment = datetime.fromisoformat(last.replace("Z", "+00:00"))
                ms = int(moment.timestamp() * 1000) - audit.SNOWFLAKE_EPOCH_MS
                u["most_recent_post_id"] = str((ms << 22) + i)
            else:
                u["most_recent_post_id"] = str(1000 + i)
                posts.append({"id": str(1000 + i), "created_at": last})
        users.append(u)
    users[0]["created_at"] = "2026-12-01"  # date only: no timezone, so unknown in both scorers
    users[1]["public_metrics"]["tweet_count"] = users[1]["public_metrics"].pop("post_count")
    snapshot = {"fetched_at": AS_OF, "users": users, "posts": posts}
    rows = audit.score_rows(snapshot)
    return {"snapshot": snapshot,
            "rows": [{k: r[k] for k in ("id", "score", "tier", "flags", "bot_class", "recency")} for r in rows],
            "summary": audit.summarize(rows, AS_OF)}


def sample_csv() -> str:
    buffer = io.StringIO()
    fields = ["username", "bio", "created_at", "followers", "following", "posts", "default_avatar",
              "last_post_at", "mutual", "verified", "protected"]
    writer = csv.DictWriter(buffer, fieldnames=fields, lineterminator="\n")
    writer.writeheader()
    for u in synthetic_users(11, 240):
        m = u["public_metrics"]
        writer.writerow({"username": u["username"], "bio": u.get("description", ""), "created_at": u["created_at"],
                         "followers": m["followers_count"], "following": m["following_count"],
                         "posts": m["post_count"], "default_avatar": "default_profile_images" in u["profile_image_url"],
                         "last_post_at": u.get("last_post_at", ""), "mutual": "following" in u["connection_status"],
                         "verified": u["verified"], "protected": u["protected"]})
    return buffer.getvalue()


def synthetic_run() -> dict:
    rng = random.Random(3)
    clock = [datetime(2026, 12, 17, 15, 0, tzinfo=timezone.utc).timestamp()]
    with tempfile.TemporaryDirectory() as tmp:
        runner = Runner(Path(tmp) / "run", clock=lambda: clock[0], rng=rng)
        names = [{"id": f"s{i}", "username": rng.choice(WORDS) + rng.choice(WORDS) + str(i)} for i in range(2565)]
        runner.freeze([{**n, "mutual": False, "verified": False, "protected": False} for n in names], 2565)
        for _ in range(40):
            for _action in ("block", "unblock"):
                step = runner.next()
                clock[0] += 1
                nxt = runner.record(step.seq, step.action, True, '{"data":{"blocking":%s}}'
                                    % ("true" if step.action == "block" else "false"))
                clock[0] += nxt.wait_s
        return export.run_snapshot(runner.targets(), runner.journal(), stop_reason=None,
                                   updated_at=iso(datetime.fromtimestamp(clock[0], timezone.utc)))


def outputs() -> dict[Path, str]:
    dump = lambda payload: json.dumps(payload, indent=2, ensure_ascii=False) + "\n"  # noqa: E731
    return {DATA / "rules.json": dump(export.scoring_rules()), DATA / "run.json": dump(synthetic_run()),
            DATA / "sample-followers.csv": sample_csv(), FIXTURE: dump(parity_fixture())}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    snapshot = json.loads((DATA / "snapshot.json").read_text())
    export.assert_public(snapshot, snapshot["owner_handle"])
    stale = []
    for path, text in outputs().items():
        if args.check:
            if not path.exists() or path.read_text() != text:
                stale.append(str(path.relative_to(ROOT)))
        else:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text)
    if stale:
        print("stale: " + ", ".join(stale) + ". Run python scripts/make_web_demo.py", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

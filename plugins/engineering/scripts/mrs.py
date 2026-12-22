#!/usr/bin/env python3
"""Print my GitLab activity (authored MRs + pushes/comments/approvals) as JSON, via glab api."""
import argparse
import json
import subprocess
import sys
from datetime import date, timedelta


def api(path):
    """GET every page of a GitLab API path."""
    out = subprocess.run(["glab", "api", "--paginate", path], capture_output=True, text=True, timeout=120)
    if out.returncode != 0:
        sys.exit(f"glab api {path} failed: {out.stderr.strip() or out.stdout.strip()}")
    # --paginate may emit one JSON document per page, back to back.
    decoder, text, docs = json.JSONDecoder(), out.stdout.strip(), []
    while text:
        doc, end = decoder.raw_decode(text)
        docs.extend(doc if isinstance(doc, list) else [doc])
        text = text[end:].lstrip()
    return docs


def project_name(pid):
    try:
        return api(f"projects/{pid}?simple=true")[0]["path"]
    except SystemExit:  # deleted project or lost access
        return str(pid)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--since", help="YYYY-MM-DD, default Monday this week")
    ap.add_argument("--until", help="YYYY-MM-DD inclusive, default today")
    a = ap.parse_args()
    today = date.today()
    since = date.fromisoformat(a.since) if a.since else today - timedelta(days=today.weekday())
    until = date.fromisoformat(a.until) if a.until else today
    day = timedelta(days=1)

    # Events `after`/`before` are exclusive dates.
    events = api(f"events?per_page=100&after={since - day}&before={until + day}")

    touched = set()
    for e in events:
        note, push = e.get("note") or {}, e.get("push_data") or {}
        if note.get("noteable_type") == "MergeRequest":
            touched.add((e["project_id"], note["noteable_iid"]))
        elif e.get("target_type") == "MergeRequest":
            touched.add((e["project_id"], e["target_iid"]))
        elif push.get("ref_type") == "branch":
            touched.add((e["project_id"], push["ref"]))

    mrs = [
        {
            "repo": m["references"]["full"].split("!")[0].rsplit("/", 1)[-1],
            "iid": m["iid"],
            "title": m["title"],
            "state": "draft" if m.get("draft") and m["state"] == "opened" else m["state"],
            "updated_at": m["updated_at"][:10],
            "web_url": m["web_url"],
            "is_today": m["updated_at"][:10] == today.isoformat(),
        }
        for m in api(f"merge_requests?scope=created_by_me&per_page=100&updated_after={since}T00:00:00Z")
        if m["updated_at"][:10] <= until.isoformat()
        or {(m["project_id"], m["iid"]), (m["source_project_id"], m["source_branch"])} & touched
    ]

    repos = {pid: project_name(pid) for pid in {e["project_id"] for e in events if e["project_id"]}}
    activity = {}
    for e in events:
        push, note = e.get("push_data") or {}, e.get("note") or {}
        row = {
            "repo": repos.get(e["project_id"]),
            "action": e["action_name"],
            "target_type": push.get("ref_type") or note.get("noteable_type") or e.get("target_type"),
            "target": push.get("ref") or note.get("noteable_iid") or e.get("target_iid"),
            "title": push.get("commit_title") or e.get("target_title"),
            "date": e["created_at"][:10],
        }
        # Events arrive newest first; keep the latest per repo/action/target.
        key = (row["repo"], row["action"], row["target_type"], row["target"])
        activity.setdefault(key, {**row, "count": 0})["count"] += 1

    print(json.dumps({"mrs": mrs, "activity": list(activity.values())}, indent=2))


if __name__ == "__main__":
    main()

"""GitHub Actions で15分ごとに動き、時刻が来た投稿を Threads に出す（@yado.kippu 用）。

- schedule.json：予約の一覧（手元の tools/travel_cloud.py push で足す）
- posted.json  ：出した記録（このスクリプトが書き、ワークフローがコミットする）
1組＝1投稿目（画像か動画＋文）→ 2投稿目（1投稿目への返信。文＋リンク）。
予定時刻から MAX_LATE_MIN 分より遅れたものは出さずに "skipped" にする（深夜に古い投稿が出ないように）。
"""
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone

API = "https://graph.threads.net/v1.0"
JST = timezone(timedelta(hours=9))
MAX_LATE_MIN = 180
TOKEN = os.environ["THREADS_ACCESS_TOKEN"]
REPO = os.environ["GITHUB_REPOSITORY"]  # owner/name（Actions が自動で入れる）
BRANCH = os.environ.get("GITHUB_REF_NAME", "main")
DRY_RUN = os.environ.get("DRY_RUN") == "1"


def call(method, path, params):
    params = dict(params, access_token=TOKEN)
    data = urllib.parse.urlencode(params).encode()
    url = f"{API}/{path}"
    if method == "GET":
        req = urllib.request.Request(url + "?" + data.decode())
    else:
        req = urllib.request.Request(url, data=data, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return json.loads(r.read())
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"{method} {path} -> {e.code} {e.read().decode(errors='replace')}")


def wait_ready(container_id):
    for _ in range(20):
        st = call("GET", container_id, {"fields": "status,error_message"})
        if st.get("status") == "FINISHED":
            return
        if st.get("status") in ("ERROR", "EXPIRED"):
            raise RuntimeError(f"container {container_id}: {st}")
        time.sleep(6)
    raise RuntimeError(f"container {container_id} が準備できない")


def publish(user_id, params):
    c = call("POST", f"{user_id}/threads", params)["id"]
    wait_ready(c)
    return call("POST", f"{user_id}/threads_publish", {"creation_id": c})["id"]


def raw_url(path):
    return f"https://raw.githubusercontent.com/{REPO}/{BRANCH}/{urllib.parse.quote(path)}"


def main():
    schedule = json.load(open("schedule.json", encoding="utf-8"))
    posted = json.load(open("posted.json", encoding="utf-8")) if os.path.exists("posted.json") else {}
    now = datetime.now(JST)
    me = call("GET", "me", {"fields": "id,username"})
    uid = me["id"]
    print(f"account @{me['username']}  now {now:%Y-%m-%d %H:%M} JST")

    changed = False
    failed = False
    for item in sorted(schedule, key=lambda x: x["time"]):
        key = item["id"]
        rec = posted.get(key, {})
        if rec.get("state") in ("done", "skipped"):
            continue
        at = datetime.fromisoformat(item["time"])
        if at > now:
            continue
        if "first_id" not in rec and now - at > timedelta(minutes=MAX_LATE_MIN):
            posted[key] = {"state": "skipped", "reason": f"{MAX_LATE_MIN}分以上遅れた", "at": now.isoformat()}
            print(f"[skip] {key}")
            changed = True
            continue
        if DRY_RUN:
            print(f"[dry-run] {key} を出す予定")
            continue
        try:
            if "first_id" not in rec:
                p = {"text": item["text"]}
                if item.get("video"):
                    p.update(media_type="VIDEO", video_url=raw_url(item["video"]))
                elif item.get("image"):
                    p.update(media_type="IMAGE", image_url=raw_url(item["image"]))
                else:
                    p.update(media_type="TEXT")
                rec = {"state": "first_done", "first_id": publish(uid, p), "at": now.isoformat()}
                posted[key] = rec
                changed = True
                print(f"[1st] {key} -> {rec['first_id']}")
            if item.get("reply"):
                time.sleep(10)
                rid = publish(uid, {"media_type": "TEXT", "text": item["reply"], "reply_to_id": rec["first_id"]})
                rec["reply_id"] = rid
                print(f"[2nd] {key} -> {rid}")
            rec["state"] = "done"
            changed = True
        except Exception as e:  # 次の回（15分後）にもう一度ためす。1投稿目が出ていれば2投稿目だけ
            failed = True
            rec["last_error"] = str(e)[:500]
            posted[key] = rec
            changed = True
            print(f"[error] {key}: {e}", file=sys.stderr)

    if changed:
        with open("posted.json", "w", encoding="utf-8") as f:
            json.dump(posted, f, ensure_ascii=False, indent=1)
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()

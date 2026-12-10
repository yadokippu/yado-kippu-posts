"""Threads の長期トークン（60日で切れる）を延長し、GitHub の Secret を新しい値に置き換える。
毎週1回、GitHub Actions で動く。GH_PAT（このリポジトリの Secrets を書ける個人トークン）が必要。
トークンの中身はログに出さない。
"""
import base64
import json
import os
import urllib.parse
import urllib.request

from nacl import encoding, public

TOKEN = os.environ["THREADS_ACCESS_TOKEN"]
PAT = os.environ["GH_PAT"]
REPO = os.environ["GITHUB_REPOSITORY"]


def gh(method, path, body=None):
    req = urllib.request.Request(
        f"https://api.github.com/repos/{REPO}/{path}",
        data=json.dumps(body).encode() if body is not None else None,
        method=method,
        headers={"Authorization": f"Bearer {PAT}", "Accept": "application/vnd.github+json"},
    )
    with urllib.request.urlopen(req, timeout=60) as r:
        raw = r.read()
        return json.loads(raw) if raw else {}


q = urllib.parse.urlencode({"grant_type": "th_refresh_token", "access_token": TOKEN})
with urllib.request.urlopen(f"https://graph.threads.net/refresh_access_token?{q}", timeout=60) as r:
    res = json.loads(r.read())
new_token = res["access_token"]
print(f"延長できた：あと {int(res.get('expires_in', 0)) // 86400} 日")

key = gh("GET", "actions/secrets/public-key")
box = public.SealedBox(public.PublicKey(key["key"].encode(), encoding.Base64Encoder()))
enc = base64.b64encode(box.encrypt(new_token.encode())).decode()
gh("PUT", "actions/secrets/THREADS_ACCESS_TOKEN", {"encrypted_value": enc, "key_id": key["key_id"]})
print("Secret THREADS_ACCESS_TOKEN を更新した")

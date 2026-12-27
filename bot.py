#!/usr/bin/env python3
# -*- coding: utf-8 -*-

import subprocess
import time
import os
import re
import json
import requests

# ===================== AYARLAR =====================
RTMP_URL = "rtmp://ssh101.bozztv.com:1935/ssh101"
STREAM_KEY = "maxani"
RTMP_SERVER = f"{RTMP_URL}/{STREAM_KEY}"

M3U_URL = "https://raw.githubusercontent.com/gistmeryaa/0101/refs/heads/main/deneme.m3u"
LOGO_URL = "https://raw.githubusercontent.com/ibrahirahim/png/refs/heads/main/1787069704883.png"

STREAM_USER_AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"

# ===== STATE (GitHub Releases) =====
GH_REPO = os.getenv("GITHUB_REPOSITORY", "")   # örn: kullanici/repo (Actions otomatik verir)
GH_TOKEN = os.getenv("GITHUB_TOKEN", "")       # Actions'ın otomatik tokeni
STATE_TAG = "stream-state"
RELEASE_API = f"https://api.github.com/repos/{GH_REPO}/releases"
_release_id = None


def _gh_headers():
    h = {"Accept": "application/vnd.github+json"}
    if GH_TOKEN:
        h["Authorization"] = f"Bearer {GH_TOKEN}"
    return h


def get_state():
    """Release açıklamasındaki JSON'dan indeks ve saniyeyi okur."""
    global _release_id
    if not GH_REPO:
        print("⚠️ GITHUB_REPOSITORY tanımlı değil!")
        return 0, 0
    try:
        res = requests.get(f"{RELEASE_API}/tags/{STATE_TAG}", headers=_gh_headers(), timeout=10)
        if res.status_code == 200:
            rel = res.json()
            _release_id = rel["id"]
            data = json.loads(rel.get("body") or "{}")
            idx = int(data.get("last_index", 0))
            sec = int(data.get("last_seconds", 0))
            print(f"✅ State okundu -> İndeks: {idx}, Saniye: {sec}")
            return idx, sec
        print(f"ℹ️ State release yok/okunamadı (HTTP {res.status_code}), baştan başlanıyor.")
    except Exception as e:
        print(f"⚠️ State okuma hatası: {e}")
    return 0, 0


def update_state(index, seconds):
    """Konumu release açıklamasına kaydeder (yoksa release oluşturur)."""
    global _release_id
    if not GH_REPO or not GH_TOKEN:
        print("⚠️ GITHUB_REPOSITORY veya GITHUB_TOKEN eksik, state kaydedilemiyor!")
        return
    body = json.dumps({"last_index": int(index), "last_seconds": int(seconds)})
    try:
        if _release_id is None:
            r = requests.get(f"{RELEASE_API}/tags/{STATE_TAG}", headers=_gh_headers(), timeout=10)
            if r.status_code == 200:
                _release_id = r.json()["id"]

        if _release_id is None:
            res = requests.post(RELEASE_API, headers=_gh_headers(), timeout=10, json={
                "tag_name": STATE_TAG,
                "name": "Stream State",
                "body": body,
                "prerelease": True
            })
            if res.status_code == 201:
                _release_id = res.json()["id"]
        else:
            res = requests.patch(f"{RELEASE_API}/{_release_id}", headers=_gh_headers(),
                                 json={"body": body}, timeout=10)

        if res.status_code in (200, 201):
            print(f"💾 Konum Release'e kaydedildi -> İndeks: {index}, Saniye: {int(seconds)}")
        else:
            print(f"⚠️ State güncelleme hatası HTTP: {res.status_code} {res.text[:150]}")
    except Exception as e:
        print(f"⚠️ State güncelleme hatası: {e}")


def get_m3u_playlist(m3u_url):
    """M3U listesindeki tüm yayın linklerini çekip liste olarak döner."""
    try:
        headers = {'User-Agent': STREAM_USER_AGENT}
        response = requests.get(m3u_url, headers=headers, timeout=15)
        if response.status_code == 200:
            playlist = []
            for line in response.text.splitlines():
                line = line.strip()
                if line and not line.startswith('#') and line.startswith('http'):
                    playlist.append(line)
            return playlist
    except Exception as e:
        print(f"⚠️ M3U çekme hatası: {e}")
    return [m3u_url]


def download_logo():
    try:
        headers = {'User-Agent': STREAM_USER_AGENT}
        response = requests.get(LOGO_URL, headers=headers, timeout=15)
        if response.status_code == 200 and len(response.content) > 0:
            with open('logo.png', 'wb') as f:
                f.write(response.content)
            print("✅ Logo başarıyla indirildi.")
    except Exception as e:
        print(f"⚠️ Logo indirme hatası: {e}")


def start_m3u_stream():
    download_logo()

    current_index, last_seconds = get_state()

    while True:
        playlist = get_m3u_playlist(M3U_URL)
        if not playlist:
            time.sleep(10)
            continue

        if current_index >= len(playlist):
            current_index = 0
            last_seconds = 0

        target_stream_url = playlist[current_index]

        print("=" * 60)
        print("📺 SSH101 Canlı M3U Aktarım Yayını (1080p 60fps - 2000k) Başlatılıyor")
        print(f"📡 Kaynak Yayın     : {target_stream_url}")
        print(f"⏱️ Başlangıç Saniyesi: {last_seconds}")
        print(f"🚀 Hedef RTMP       : {RTMP_SERVER}")
        print("=" * 60)

        has_logo = os.path.exists('logo.png') and os.path.getsize('logo.png') > 0

        if has_logo:
            filter_str = (
                '[0:v]scale=1920:1080:force_original_aspect_ratio=decrease,'
                'pad=1920:1080:(ow-iw)/2:(oh-ih)/2:black,fps=60[main];'
                '[1:v]scale=-2:80[logo];'
                '[main][logo]overlay=55:55[v]'
            )
            logo_input = ['-i', 'logo.png']
        else:
            filter_str = (
                '[0:v]scale=1920:1080:force_original_aspect_ratio=decrease,'
                'pad=1920:1080:(ow-iw)/2:(oh-ih)/2:black,fps=60[v]'
            )
            logo_input = []

        headers_arg = f"User-Agent: {STREAM_USER_AGENT}\r\n"

        command = [
            'ffmpeg',
            '-headers', headers_arg,
            '-ss', str(last_seconds),
            '-re',
            '-i', target_stream_url
        ] + logo_input + [
            '-filter_complex', filter_str,
            '-map', '[v]',
            '-map', '0:a?',
            '-c:v', 'libx264',
            '-preset', 'veryfast',
            '-pix_fmt', 'yuv420p',
            '-r', '60',
            '-b:v', '2000k',
            '-maxrate', '2000k',
            '-bufsize', '4000k',
            '-g', '120',
            '-c:a', 'aac',
            '-b:a', '128k',
            '-ar', '44100',
            '-f', 'flv',
            RTMP_SERVER
        ]

        print("▶ FFmpeg başlatıldı, 1080p 60fps @ 2000k yayın iletiliyor...")

        process = subprocess.Popen(
            command,
            stderr=subprocess.PIPE,
            universal_newlines=True
        )

        last_save_time = time.time()
        current_stream_seconds = last_seconds

        while True:
            line = process.stderr.readline()
            if not line and process.poll() is not None:
                break

            if "time=" in line:
                time_match = re.search(r'time=(\d+):(\d+):(\d+\.\d+)', line)
                if time_match:
                    hrs, mins, secs = time_match.groups()
                    played_seconds = int(hrs) * 3600 + int(mins) * 60 + float(secs)
                    current_stream_seconds = last_seconds + played_seconds

                    if time.time() - last_save_time > 15:
                        update_state(current_index, current_stream_seconds)
                        last_save_time = time.time()

        if process.returncode == 0:
            current_index += 1
            last_seconds = 0
            update_state(current_index, 0)
        else:
            last_seconds = current_stream_seconds
            update_state(current_index, last_seconds)

        print("⚠️ Yayın durdu! 5 saniye sonra tekrar bağlanılıyor...")
        time.sleep(5)


if __name__ == "__main__":
    start_m3u_stream()

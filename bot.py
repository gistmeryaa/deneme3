
#!/usr/bin/env python3
# -*- coding: utf-8 -*-

import os
import re
import sys
import json
import time
import signal
import shutil
import subprocess
import threading
import urllib.request
from datetime import datetime

# =========================================================
# AYARLAR
# =========================================================

PLAYLIST_URL = os.getenv(
    "PLAYLIST_URL",
    "https://raw.githubusercontent.com/gistmeryaa/0101/refs/heads/main/deneme.m3u"
)

LOGO_URL = os.getenv(
    "LOGO_URL",
    "https://raw.githubusercontent.com/gistmeryaa/0101/refs/heads/main/maxtv.png"
)

RTMP_URL = os.getenv(
    "RTMP_URL",
    "rtmp://ssh101.bozztv.com/ssh101/"
)

STREAM_KEY = os.getenv("STREAM_KEY", "maxtv")

REFERER = os.getenv("REFERER", "https://vidmody.com/")
USER_AGENT = os.getenv(
    "USER_AGENT",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/120.0.0.0 Safari/537.36"
)

STATE_FILE_NAME = os.getenv("STATE_FILE_NAME", "fixtv.json")
STATE_FILE = f"state_{STATE_FILE_NAME}"

VIDEO_WIDTH = 1920
VIDEO_HEIGHT = 1080
FPS = 25
VIDEO_BITRATE = "2500k"
AUDIO_BITRATE = "128k"

RETRY_DELAY = 3
MAX_RETRIES = 999999

TITLE = os.getenv("CHANNEL_TITLE", "MAX TV")
TICKER_TEXT = os.getenv("TICKER_TEXT", "")

# Kaynakta seek hatası olursa output seek denemesi yapılır.
ENABLE_OUTPUT_SEEK_FALLBACK = True

# =========================================================
# GLOBAL
# =========================================================

running = True
publisher = None
current_title = ""
current_index = 0
current_seconds = 0


# =========================================================
# YARDIMCI FONKSİYONLAR
# =========================================================

def log(message):
    print(
        f"[{datetime.now().strftime('%H:%M:%S')}] {message}",
        flush=True
    )


def run_command(command):
    try:
        return subprocess.run(
            command,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            timeout=30
        )
    except Exception as exc:
        log(f"Komut hatası: {exc}")
        return None


def download_file(url, destination):
    try:
        request = urllib.request.Request(
            url,
            headers={"User-Agent": USER_AGENT}
        )

        with urllib.request.urlopen(request, timeout=20) as response:
            data = response.read()

        with open(destination, "wb") as file:
            file.write(data)

        return os.path.getsize(destination) > 0

    except Exception as exc:
        log(f"Dosya indirilemedi: {exc}")
        return False


def load_state():
    default = {
        "last_index": 0,
        "last_seconds": 0,
        "last_url": "",
        "last_title": ""
    }

    try:
        with open(STATE_FILE, "r", encoding="utf-8") as file:
            data = json.load(file)

        default.update(data)
        return default

    except Exception:
        return default


def save_state(index, seconds, url, title):
    data = {
        "last_index": int(index),
        "last_seconds": max(0, int(seconds)),
        "last_url": url,
        "last_title": title,
        "updated_at": datetime.now().isoformat()
    }

    temporary = STATE_FILE + ".tmp"

    try:
        with open(temporary, "w", encoding="utf-8") as file:
            json.dump(data, file, ensure_ascii=False, indent=2)

        os.replace(temporary, STATE_FILE)

    except Exception as exc:
        log(f"State kaydedilemedi: {exc}")


# =========================================================
# M3U OKUMA
# =========================================================

def download_playlist():
    request = urllib.request.Request(
        PLAYLIST_URL,
        headers={"User-Agent": USER_AGENT}
    )

    with urllib.request.urlopen(request, timeout=30) as response:
        return response.read().decode("utf-8", errors="replace")


def parse_playlist(content):
    items = []
    lines = content.splitlines()

    title = None

    for line in lines:
        line = line.strip()

        if not line:
            continue

        if line.startswith("#EXTINF"):
            match = re.search(r",\s*(.*)$", line)
            title = match.group(1).strip() if match else "İsimsiz"

        elif line.startswith("#"):
            continue

        else:
            items.append({
                "title": title or f"Video {len(items) + 1}",
                "url": line
            })

            title = None

    return items


# =========================================================
# RTMP PUBLISHER
# =========================================================

class RtmpPublisher:

    def __init__(self):
        self.process = None
        self.lock = threading.Lock()

    def start(self):
        self.stop()

        command = [
            "ffmpeg",
            "-hide_banner",
            "-loglevel", "warning",
            "-fflags", "+genpts",
            "-f", "mpegts",
            "-i", "pipe:0",
            "-c", "copy",
            "-f", "flv",
            "-flvflags", "no_duration_filesize",
            RTMP_URL + STREAM_KEY
        ]

        log("RTMP publisher başlatılıyor...")

        self.process = subprocess.Popen(
            command,
            stdin=subprocess.PIPE,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            bufsize=0
        )

        time.sleep(2)

        if self.process.poll() is not None:
            log("RTMP publisher başlatılamadı.")
            self.process = None
            return False

        log("RTMP bağlantısı hazır.")
        return True

    def write(self, data):
        with self.lock:
            if not self.process or self.process.poll() is not None:
                return False

            try:
                self.process.stdin.write(data)
                self.process.stdin.flush()
                return True

            except Exception:
                return False

    def stop(self):
        with self.lock:
            if self.process:
                try:
                    self.process.stdin.close()
                except Exception:
                    pass

                try:
                    self.process.terminate()
                    self.process.wait(timeout=5)
                except Exception:
                    try:
                        self.process.kill()
                    except Exception:
                        pass

                self.process = None


# =========================================================
# FFMPEG GÖRSEL FİLTRELERİ
# =========================================================

def make_video_filter(title, logo_exists):
    filters = [
        f"scale={VIDEO_WIDTH}:{VIDEO_HEIGHT}:force_original_aspect_ratio=decrease",
        f"pad={VIDEO_WIDTH}:{VIDEO_HEIGHT}:(ow-iw)/2:(oh-ih)/2",
        f"fps={FPS}",
        "format=yuv420p"
    ]

    safe_title = (
        title.replace("\\", "\\\\")
        .replace(":", "\\:")
        .replace("'", "\\'")
        .replace("%", "\\%")
    )

    filters.append(
        "drawtext="
        "font='DejaVuSans-Bold':"
        f"text='{safe_title}':"
        "fontcolor=white:"
        "fontsize=34:"
        "borderw=2:"
        "bordercolor=black:"
        "x=40:y=40"
    )

    if TICKER_TEXT:
        safe_ticker = (
            TICKER_TEXT.replace("\\", "\\\\")
            .replace(":", "\\:")
            .replace("'", "\\'")
            .replace("%", "\\%")
        )

        filters.append(
            "drawtext="
            "font='DejaVuSans-Bold':"
            f"text='{safe_ticker}':"
            "fontcolor=white:"
            "fontsize=25:"
            "box=1:"
            "boxcolor=black@0.55:"
            "x=w-mod(t*120\\,w+tw):y=h-65"
        )

    if logo_exists:
        filters.append(
            "movie=logo.png,scale=180:-1[logo];"
            "[in][logo]overlay=W-w-40:35[out]"
        )

    return ",".join(filters)


# =========================================================
# FFMPEG KAYNAK KOMUTU
# =========================================================

def build_reader_command(url, title, start_seconds=0, output_seek=False):
    command = [
        "ffmpeg",
        "-hide_banner",
        "-loglevel", "warning",
        "-nostdin"
    ]

    # HTTP başlıkları
    headers = (
        f"User-Agent: {USER_AGENT}\r\n"
        f"Referer: {REFERER}\r\n"
    )

    # Input-side seek: sunucu destekliyorsa doğrudan konuma gider.
    if start_seconds > 0 and not output_seek:
        command += ["-ss", str(int(start_seconds))]

    command += [
        "-headers", headers,
        "-i", url
    ]

    # Output-side seek: input seek başarısızsa alternatif.
    if start_seconds > 0 and output_seek:
        command += ["-ss", str(int(start_seconds))]

    logo_exists = os.path.exists("logo.png")

    video_filter = make_video_filter(title, False)

    if logo_exists:
        command += [
            "-i", "logo.png",
            "-filter_complex",
            (
                f"[0:v]{video_filter}[base];"
                "[1:v]scale=180:-1[logo];"
                "[base][logo]overlay=W-w-40:35[outv]"
            ),
            "-map", "[outv]"
        ]

    else:
        command += [
            "-vf", video_filter,
            "-map", "0:v:0"
        ]

    command += [
        "-map", "0:a:0?",
        "-c:v", "libx264",
        "-preset", "veryfast",
        "-tune", "zerolatency",
        "-b:v", VIDEO_BITRATE,
        "-maxrate", VIDEO_BITRATE,
        "-bufsize", "5000k",
        "-r", str(FPS),
        "-g", str(FPS * 2),
        "-pix_fmt", "yuv420p",
        "-c:a", "aac",
        "-b:a", AUDIO_BITRATE,
        "-ar", "44100",
        "-ac", "2",
        "-f", "mpegts",
        "pipe:1"
    ]

    return command


# =========================================================
# FFMPEG ÇALIŞTIRMA VE SÜRE TAKİBİ
# =========================================================

def run_reader(url, title, index, start_seconds):
    global current_seconds

    output_seek = False
    attempt_start_seconds = int(start_seconds)

    for seek_attempt in range(2):

        if seek_attempt == 1:
            if not ENABLE_OUTPUT_SEEK_FALLBACK or start_seconds <= 0:
                break

            output_seek = True
            log("Input seek başarısız. Output seek deneniyor.")

        command = build_reader_command(
            url,
            title,
            start_seconds,
            output_seek
        )

        log(
            f"FFmpeg başlatılıyor: {title} | "
            f"Başlangıç: {start_seconds} saniye"
        )

        process = subprocess.Popen(
            command,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            bufsize=0
        )

        played_seconds = 0
        last_progress_time = time.time()
        last_save_time = time.time()
        last_data_time = time.time()

        time_pattern = re.compile(
            rb"time=(\d+):(\d+):(\d+(?:\.\d+)?)"
        )

        error_lines = []

        def read_stderr():
            while process.poll() is None:
                try:
                    line = process.stderr.readline()

                    if not line:
                        break

                    match = time_pattern.search(line)

                    if match:
                        hours = int(match.group(1))
                        minutes = int(match.group(2))
                        seconds = float(match.group(3))

                        value = (
                            hours * 3600 +
                            minutes * 60 +
                            seconds
                        )

                        nonlocal_values["played"] = max(
                            nonlocal_values["played"],
                            int(value)
                        )

                    else:
                        message = line.decode(
                            "utf-8",
                            errors="replace"
                        ).strip()

                        if message:
                            error_lines.append(message)
                            log(message)

                except Exception:
                    break

        nonlocal_values = {"played": 0}

        stderr_thread = threading.Thread(
            target=read_stderr,
            daemon=True
        )
        stderr_thread.start()

        received_data = False

        try:
            while running:
                data = process.stdout.read(65536)

                if not data:
                    break

                received_data = True
                last_data_time = time.time()

                if publisher and not publisher.write(data):
                    log("RTMP yazma hatası.")
                    break

                played_seconds = nonlocal_values["played"]

                current_seconds = (
                    attempt_start_seconds + played_seconds
                )

                if time.time() - last_save_time >= 5:
                    save_state(
                        index,
                        current_seconds,
                        url,
                        title
                    )
                    last_save_time = time.time()

                if time.time() - last_progress_time >= 30:
                    log(
                        f"Yayın devam ediyor: {title} | "
                        f"{current_seconds} saniye"
                    )
                    last_progress_time = time.time()

        except Exception as exc:
            log(f"Okuma hatası: {exc}")

        finally:
            try:
                process.terminate()
                process.wait(timeout=5)
            except Exception:
                try:
                    process.kill()
                except Exception:
                    pass

            try:
                process.stdout.close()
            except Exception:
                pass

            stderr_thread.join(timeout=2)

        played_seconds = nonlocal_values["played"]

        current_seconds = (
            attempt_start_seconds + played_seconds
        )

        save_state(
            index,
            current_seconds,
            url,
            title
        )

        exit_code = process.returncode

        log(
            f"FFmpeg sona erdi. Kod: {exit_code} | "
            f"İlerleme: {current_seconds} saniye"
        )

        if received_data:
            return True

        # Seek denemesi boş çıktı verdiyse ikinci yönteme geç.
        if start_seconds > 0 and seek_attempt == 0:
            log("Seek sonucu boş çıktı. Alternatif yöntem deneniyor.")
            continue

        if error_lines:
            log("Kaynak hatası nedeniyle yayın başlatılamadı.")

        return False

    return False


# =========================================================
# SİNYAL VE KAPATMA
# =========================================================

def stop_handler(signum, frame):
    global running
    running = False
    log("Kapatma sinyali alındı.")


signal.signal(signal.SIGTERM, stop_handler)
signal.signal(signal.SIGINT, stop_handler)


# =========================================================
# ANA PROGRAM
# =========================================================

def main():
    global publisher
    global current_index
    global current_seconds
    global current_title

    log("MAXANİMASYON yayın motoru başlatılıyor.")

    if not shutil.which("ffmpeg"):
        log("FFmpeg bulunamadı.")
        sys.exit(1)

    if not shutil.which("ffprobe"):
        log("FFprobe bulunamadı. Devam ediliyor.")

    # Logo
    if LOGO_URL:
        download_file(LOGO_URL, "logo.png")

    # Playlist
    try:
        content = download_playlist()
        playlist = parse_playlist(content)

    except Exception as exc:
        log(f"M3U alınamadı: {exc}")
        sys.exit(1)

    if not playlist:
        log("M3U listesinde içerik bulunamadı.")
        sys.exit(1)

    log(f"Playlist yüklendi: {len(playlist)} içerik")

    # State
    state = load_state()

    current_index = int(state.get("last_index", 0))
    current_seconds = int(state.get("last_seconds", 0))

    if current_index >= len(playlist):
        current_index = 0
        current_seconds = 0

    # Aynı URL'yi bulma
    saved_url = state.get("last_url", "")

    if saved_url:
        for i, item in enumerate(playlist):
            if item["url"] == saved_url:
                current_index = i
                break

    # RTMP publisher
    publisher = RtmpPublisher()

    if not publisher.start():
        log("RTMP bağlantısı kurulamadı.")
        sys.exit(1)

    retry_count = 0

    try:
        while running:

            if current_index >= len(playlist):
                current_index = 0
                current_seconds = 0

            item = playlist[current_index]

            current_title = item["title"]
            url = item["url"]

            log("=" * 55)
            log(f"İçerik: {current_title}")
            log(f"Sıra: {current_index + 1}/{len(playlist)}")
            log(f"Başlangıç: {current_seconds} saniye")
            log("=" * 55)

            save_state(
                current_index,
                current_seconds,
                url,
                current_title
            )

            success = run_reader(
                url,
                current_title,
                current_index,
                current_seconds
            )

            if not running:
                break

            if success:
                # Kaynak sona erdiyse sıradaki içeriğe geç.
                # Bağlantı hatasında kaldığı konum korunur.
                if current_seconds > 0:
                    log("Yeniden bağlanma kontrolü yapılıyor.")

                retry_count += 1

                # FFmpeg'in normal tamamlanması ile hata ayrımı.
                # Kaynak bittiğinde süre bilgisini kontrol etmek için
                # ffprobe kullanılabilir; burada güvenli varsayılan
                # olarak mevcut içerik tekrar denenir.
                time.sleep(1)

            else:
                retry_count += 1
                log(
                    f"Yayın başlatılamadı. "
                    f"Tekrar: {retry_count}"
                )

            if retry_count >= MAX_RETRIES:
                log("Maksimum tekrar sayısına ulaşıldı.")
                break

            # RTMP publisher kopmuşsa yeniden kur.
            if not publisher.process or publisher.process.poll() is not None:
                log("RTMP bağlantısı yenileniyor.")

                while running and not publisher.start():
                    time.sleep(RETRY_DELAY)

            time.sleep(RETRY_DELAY)

    finally:
        save_state(
            current_index,
            current_seconds,
            playlist[current_index]["url"],
            current_title
        )

        if publisher:
            publisher.stop()

        log("Yayın motoru kapatıldı.")


if __name__ == "__main__":
    main()

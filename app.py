import os
import uuid
import subprocess
from collections import OrderedDict
from flask import Flask, request, jsonify, Response
import yt_dlp

app = Flask(__name__)

# Cache recent stream URLs in memory (avoids calling yt-dlp twice)
STREAM_CACHE = OrderedDict()
MAX_CACHE = 50


def cache_put(stream_url: str, headers: dict):
    key = uuid.uuid4().hex[:12]
    STREAM_CACHE[key] = {"url": stream_url, "headers": headers or {}}
    while len(STREAM_CACHE) > MAX_CACHE:
        STREAM_CACHE.popitem(last=False)
    return key


def pick_best_audio_url(entry: dict):
    if entry.get("url") and not str(entry.get("url")).startswith("https://api.soundcloud.com"):
        return entry["url"], entry.get("http_headers") or {}
    formats = entry.get("formats") or []
    # Prefer direct mp3 / http audio over m3u8/hls when available, else any audio
    http_audio = [f for f in formats if f.get("url") and f.get("protocol") in ("http", "https")]
    chosen = http_audio[-1] if http_audio else (formats[-1] if formats else None)
    if chosen:
        return chosen["url"], chosen.get("http_headers") or entry.get("http_headers") or {}
    return None, {}


def search_track(query: str):
    for prefix in ("scsearch1:", "ytsearch1:"):
        ydl_opts = {
            "quiet": True,
            "no_warnings": True,
            "format": "bestaudio/best",
            "skip_download": True,
            "noplaylist": True,
            "extractor_args": {"youtube": {"player_client": ["android_vr", "tv_embedded"]}},
        }
        try:
            with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                info = ydl.extract_info(f"{prefix}{query}", download=False)
                entries = info.get("entries") or []
                if not entries:
                    continue
                entry = entries[0]
                stream_url, headers = pick_best_audio_url(entry)
                if not stream_url:
                    continue
                key = cache_put(stream_url, headers)
                return {
                    "key": key,
                    "title": entry.get("title") or query,
                    "artist": entry.get("uploader") or entry.get("channel") or "",
                    "duration": int(entry.get("duration") or 0),
                }
        except Exception:
            continue
    return None


@app.route("/stream_pcm")
def stream_pcm():
    song = (request.args.get("song") or "").strip()
    artist = (request.args.get("artist") or "").strip()
    if not song:
        return jsonify({"error": "missing song"}), 400

    query = f"{song} {artist}".strip()
    try:
        res = search_track(query)
        if not res:
            return jsonify({"error": "not found"}), 404
        return jsonify({
            "title": res["title"],
            "artist": res["artist"],
            "audio_url": f"/play?k={res['key']}",
            "lyric_url": "",
            "duration": res["duration"],
        })
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.route("/play")
def play():
    key = (request.args.get("k") or "").strip()
    item = STREAM_CACHE.get(key)
    if not item:
        return "track expired or missing key", 404

    audio_url = item["url"]
    cmd = [
        "ffmpeg",
        "-reconnect", "1",
        "-reconnect_streamed", "1",
        "-reconnect_delay_max", "5",
        "-i", audio_url,
        "-vn",
        "-acodec", "libmp3lame",
        "-b:a", "96k",
        "-ar", "24000",
        "-ac", "1",
        "-f", "mp3",
        "pipe:1",
    ]

    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)

    def generate():
        try:
            while True:
                chunk = proc.stdout.read(8192)
                if not chunk:
                    break
                yield chunk
        finally:
            proc.kill()
            proc.wait()

    return Response(generate(), mimetype="audio/mpeg")


@app.route("/")
def health():
    return jsonify({"status": "ok", "service": "esp32-music-proxy-v3"})


if __name__ == "__main__":
    port = int(os.environ.get("PORT", "5005"))
    app.run(host="0.0.0.0", port=port, threaded=True)

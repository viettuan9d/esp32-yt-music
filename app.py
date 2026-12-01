import os
import subprocess
from urllib.parse import quote, unquote
from flask import Flask, request, jsonify, Response
import yt_dlp

app = Flask(__name__)


def search_track(query: str):
    # 1. SoundCloud first: reliable on cloud datacenter IPs, huge VN + global catalog
    for prefix in ("scsearch1:", "ytsearch1:"):
        ydl_opts = {
            "quiet": True,
            "no_warnings": True,
            "extract_flat": True,
            "skip_download": True,
            "extractor_args": {"youtube": {"player_client": ["android_vr", "tv_embedded"]}},
        }
        try:
            with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                info = ydl.extract_info(f"{prefix}{query}", download=False)
                entries = info.get("entries") or []
                if not entries:
                    continue
                entry = entries[0]
                webpage_url = entry.get("url") or entry.get("webpage_url")
                if prefix == "ytsearch1:" and webpage_url and not webpage_url.startswith("http"):
                    webpage_url = f"https://www.youtube.com/watch?v={webpage_url}"
                if webpage_url:
                    return {
                        "url": webpage_url,
                        "title": entry.get("title") or query,
                        "artist": entry.get("uploader") or entry.get("channel") or "",
                        "duration": int(entry.get("duration") or 0),
                    }
        except Exception:
            continue
    return None


def get_audio_stream_url(track_url: str):
    ydl_opts = {
        "quiet": True,
        "no_warnings": True,
        "format": "bestaudio/best",
        "skip_download": True,
        "extractor_args": {"youtube": {"player_client": ["android_vr", "tv_embedded"]}},
    }
    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
        info = ydl.extract_info(track_url, download=False)
        return info.get("url")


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
            "audio_url": f"/play?u={quote(res['url'], safe='')}",
            "lyric_url": "",
            "duration": res["duration"],
        })
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.route("/play")
def play():
    raw_u = (request.args.get("u") or "").strip()
    video_id = (request.args.get("id") or "").strip()
    track_url = unquote(raw_u) if raw_u else (f"https://www.youtube.com/watch?v={video_id}" if video_id else "")
    if not track_url:
        return "missing track url", 400

    try:
        audio_url = get_audio_stream_url(track_url)
        if not audio_url:
            return "no audio stream", 404
    except Exception as e:
        return str(e), 500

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
    return jsonify({"status": "ok", "service": "esp32-music-proxy-v2"})


if __name__ == "__main__":
    port = int(os.environ.get("PORT", "5005"))
    app.run(host="0.0.0.0", port=port, threaded=True)

# MeetBox - Copyright (C) 2026 Conan Chang - SPDX-License-Identifier: AGPL-3.0-or-later
"""Saves the camera's own video without conversion. Runs apart from the AI: if one fails, the other continues."""
import os, re, subprocess, threading, time


def hide(s): return re.sub(r"//[^/@\s]+@", "//***@", s)


def found(url):
    """Does the camera send a picture now?"""
    if not url or url.startswith("lavfi:"): return bool(url)
    try: return "video" in subprocess.run(["ffprobe", "-loglevel", "error", *(["-rtsp_transport", "tcp"] if url.startswith("rtsp") else []), "-show_entries", "stream=codec_type", "-of", "csv=p=0", url], stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=8).stdout
    except (subprocess.TimeoutExpired, OSError): return False


class Recorder:
    def __init__(self, url, folder, t0, on_file, on_error=lambda t: None):
        self.url, self.dir, self.t0, self.on_file, self.on_error = url, folder, t0, on_file, on_error
        self.stopping = threading.Event(); self.p = None
        self.th = threading.Thread(target=self.run, daemon=True); self.th.start()

    def cmd(self, f):
        src = ["-re", "-f", "lavfi", "-i", self.url[6:], "-c:v", "libx264", "-preset", "ultrafast", "-g", "25"] if self.url.startswith("lavfi:") else (["-rtsp_transport", "tcp", "-timeout", "5000000"] if self.url.startswith("rtsp") else []) + ["-i", self.url, "-c:v", "copy"]
        # fragmented MP4: the file stays playable after a power cut
        return ["ffmpeg", "-nostdin", "-loglevel", "error", *src, "-an", "-movflags", "+frag_keyframe+empty_moov+default_base_moof", "-flush_packets", "1", "-y", str(f)]

    def run(self):
        n = 0
        while not self.stopping.is_set():
            n += 1; f = self.dir / f"video{n}.mp4"
            self.p = subprocess.Popen(self.cmd(f), stdin=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
            started = False
            while self.p.poll() is None:
                if not started and f.exists() and f.stat().st_size: started = True; self.on_file(f.name, time.time() - self.t0)
                if self.stopping.wait(.05): break
            if self.stopping.is_set(): break
            err = hide((self.p.stderr.read() or "").strip().splitlines()[-1] if self.p.stderr else "")
            self.on_error("Camera stopped. Trying again. " + err[:120]); self.stopping.wait(3)
        if self.p and self.p.poll() is None:
            self.p.send_signal(2)
            try: self.p.wait(5)
            except subprocess.TimeoutExpired: self.p.kill(); self.p.wait()

    def stop(self): self.stopping.set(); self.th.join(10)


class Finish:
    """After Stop the sound of the meeting is put into the video file, so both play together and people can jump in it. H.264 is not converted; H.265 is, because many browsers cannot show it.
    In the background; deleting the meeting stops it."""
    def __init__(self): self.jobs, self.lock = {}, threading.Lock()

    def start(self, mid, folder, files, done=lambda: None):
        stop = threading.Event(); th = threading.Thread(target=self.run, args=(mid, folder, files, done, stop), daemon=True)
        with self.lock: self.jobs[mid] = (th, stop)
        th.start()

    def run(self, mid, folder, files, done, stop):
        try:
            for name, off in files:
                f, new = folder / name, folder / ("new_" + name)
                h264 = subprocess.run(["ffprobe", "-loglevel", "error", "-select_streams", "v:0", "-show_entries", "stream=codec_name", "-of", "csv=p=0", str(f)], stdin=subprocess.DEVNULL, capture_output=True, text=True).stdout.strip() == "h264"
                p = subprocess.Popen(["nice", "ffmpeg", "-nostdin", "-loglevel", "error", "-i", str(f), "-ss", f"{max(0, off):.3f}", "-i", str(folder / "audio.wav"), "-map", "0:v", "-map", "1:a", *(["-c:v", "copy"] if h264 else ["-c:v", "libx264", "-preset", "veryfast", "-crf", "23", "-pix_fmt", "yuv420p", "-threads", "3"]), "-c:a", "aac", "-b:a", "64k", "-shortest", "-movflags", "+faststart", "-y", str(new)], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                while p.poll() is None:
                    if stop.wait(.1): p.kill(); p.wait()
                if stop.is_set() or p.returncode: new.unlink(missing_ok=True)  # the video without sound stays
                else: os.replace(new, f)
        finally:
            with self.lock: self.jobs.pop(mid, None)
        if not stop.is_set(): done()

    def cancel(self, mid):
        with self.lock: j = self.jobs.get(mid)
        if j: j[1].set(); j[0].join(10)

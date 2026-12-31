# MeetBox - Copyright (C) 2026 Conan Chang - SPDX-License-Identifier: AGPL-3.0-or-later
"""MeetBox itself and every part that is not our own work, with the licence text. Shown in Settings > License, works without internet."""
import functools, importlib.metadata as meta, pathlib, re
HERE = pathlib.Path(__file__).parent.parent / "licenses"; DOC = pathlib.Path("/usr/share/doc"); COMMON = pathlib.Path("/usr/share/common-licenses")
OWN, MODEL, PROG, PY, SYS = "MeetBox", "AI models", "Programs", "Python parts", "System parts"
FIXED = [  # group, name, what it does here, licence, files with the text
    (OWN, "MeetBox", "This app. Copyright (C) 2026 Conan Chang", "AGPL-3.0 or later", [HERE.parent / "NOTICE", HERE.parent / "LICENSE"]),
    (MODEL, "Gemma 4 E4B (Google)", "Translation and minutes", "Apache-2.0", [COMMON / "Apache-2.0"]),
    (MODEL, "Qwen3 4B (Alibaba Cloud)", "Translation, only on request", "Apache-2.0", [HERE / "qwen.txt"]),
    (MODEL, "Qwen3-ASR 0.6B and 1.7B (Alibaba Cloud)", "Speech to text", "Apache-2.0", [HERE / "qwen.txt"]),
    (MODEL, "Whisper medium (OpenAI)", "Speech to text, only for comparing", "Apache-2.0", [COMMON / "Apache-2.0"]),
    (MODEL, "Silero VAD", "Finds where speech starts and ends", "MIT", [HERE / "silero-vad.txt"]),
    (MODEL, "YuNet (Shiqi Yu, OpenCV)", "Finds faces in the camera picture", "MIT", [HERE / "yunet.txt"]),
    (PROG, "llama.cpp", "Runs the AI models on the graphics chip", "MIT", [HERE / "llama.cpp.txt"]),
    (PROG, "NVIDIA CUDA and JetPack", "Lets programs use the graphics chip", "NVIDIA licence", [HERE / "nvidia-cuda.txt"]),
    (PROG, "ONNX Runtime (Microsoft)", "Runs the small speech models", "MIT", [HERE / "onnxruntime.txt"]),
    (PROG, "go2rtc 1.11.0 (Alexey Khit)", "Shows the camera picture on the page", "MIT", [HERE / "go2rtc.txt"]),
    (SYS, "FFmpeg", "Sound and camera files", "GPL-2.0 or later", [DOC / "ffmpeg/copyright", COMMON / "GPL-2"]),
    (SYS, "ALSA tools", "Reads the microphone", "GPL-2.0 or later", [DOC / "alsa-utils/copyright", COMMON / "GPL-2"]),
    (SYS, "ALSA library", "Reads the microphone", "LGPL-2.1 or later", [DOC / "libasound2/copyright", COMMON / "LGPL-2.1"]),
    (SYS, "Python", "The language of the app", "PSF-2.0", sorted(pathlib.Path("/usr/local/lib").glob("python3.*/LICENSE.txt"))),
]
TIDY = {"Apache License": "Apache-2.0", "Apache licensed, as found in the LICENSE file": "Apache-2.0"}


def python_parts():
    out = []
    for d in sorted(meta.distributions(), key=lambda d: d.name.lower()):
        lic = d.metadata.get("License-Expression") or (d.metadata.get("License") or "").split("\n")[0]
        files = [d.locate_file(f) for f in d.files or [] if re.search(r"(?i)(^|/)(licen[cs]e|copying|notice)[^/]*$", str(f)) and not str(f).endswith(".py")]
        if d.name.startswith("sherpa") and not files: files = [COMMON / "Apache-2.0"]
        out.append((PY, f"{d.name} {d.version}", (d.metadata.get("Summary") or "")[:90], "Apache-2.0" if "apache" in lic.lower() else TIDY.get(lic, lic) or "see text", files))
    return out


@functools.cache  # the parts do not change while the app runs
def items():
    n = len(list(DOC.glob("*/copyright")))
    return FIXED + [(SYS, f"Debian Linux, {n} small packages", "The base of the app", "different free licences", [])] + python_parts()


def listing(): return [{"id": i, "group": g, "name": n, "use": u, "license": l} for i, (g, n, u, l, _) in enumerate(items())]


def text(i):
    _, n, _, _, files = items()[i]
    if not files and n.startswith("Debian"): return "The full texts are on the box, inside the app, in /usr/share/doc/<name>/copyright.\n\n" + "\n".join(sorted(p.parent.name for p in DOC.glob("*/copyright")))
    return "\n\n----------\n\n".join(pathlib.Path(f).read_text(errors="replace") for f in files if pathlib.Path(f).is_file()) or "No text was delivered with this part."

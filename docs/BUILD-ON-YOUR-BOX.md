# Building MeetBox on your own box

## Why
Two images of MeetBox stand on NVIDIA's JetPack image: `meetbox-llama` (speech and translation) and `meetbox-face` (face detection). NVIDIA's licence does not let us hand out all of JetPack. So we give the source and the build files, and each box makes its images itself. The NVIDIA parts, also those for face detection, then come straight from NVIDIA, under NVIDIA's licence, which the user accepts.

## How
`meetbox_install.sh` in the main folder does everything on a new box: Docker and the tools, the code, then `scripts/install`, then the start. `scripts/install` loads and builds. `install.json` is its list, in the form that the Deck reads too (all but the commit of the code):

| What | From | Size | Fixed by |
|---|---|---|---|
| Four AI models | huggingface.co/ggml-org, github.com/k2-fsa | 5.8 GB | SHA-256 |
| NVIDIA JetPack image r36.4.0 | nvcr.io (NVIDIA) | 5.6 GB, on the disk 21 GB with the loaded layers | Checksum of the image |
| llama.cpp v1.2.0, source | github.com/ggml-org | small | Commit |
| Face model YuNet | huggingface.co/opencv | 0.2 MB | Commit and SHA-256 |
| go2rtc 1.11.0 | github.com/AlexxIT | 5 MB | SHA-256 |
| Python images 3.13 and 3.11 | Docker Hub | about 0.1 GB | Checksum of the image |
| Python packages | PyPI | about 0.1 GB | Version (`requirements.lock`) |
| FFmpeg, ALSA tools, cmake, ninja, git | Debian, Ubuntu | about 0.2 GB | Not fixed: the newest repair version of that Debian or Ubuntu |

Nothing asks for a sign-in. After that nothing needs the internet.

## How long it takes

| Step | Time | How we know |
|---|---|---|
| Load models and NVIDIA's image, 11.4 GB | about 15 min at 100 Mbit/s, 80 min at 20 Mbit/s | Calculated from the size, without unpacking |
| Build llama.cpp | about 26 min | Measured on the Orin NX 16 GB, 2026-12-26 |
| Build the face program | 37 s | Measured 2026-12-31, NVIDIA's image was there |
| Build the app | 50 s | Measured 2026-12-31, on a fast connection |
| **Together** | **about 45 min to 1 hour at 100 Mbit/s, about 2 hours at 20 Mbit/s** | Sum, with some time for unpacking |

Free disk: 40 GB. Calculated: about 31 GB are used at the worst moment, about 28 GB stay.

**Not done yet:** one full run on an empty box, with NVS off. It gives the real time, the highest memory and the disk use. The build uses seven of the eight processor cores.

## Later: smaller images
The speech and translation image needs only three NVIDIA files when it runs (`libcudart`, `libcublas`, `libcublasLt`), and all three may be passed on inside an app. An image with only these would be much smaller than 16.3 GB, and it could perhaps be handed out ready-made. That needs a test, and an answer on NVIDIA's other conditions.

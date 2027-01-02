# MeetBox: offline meeting box (v0.9.3)

Live captions in the languages you choose (English, Japanese, Simplified and Traditional Chinese), recording with sound and camera picture, minutes with sources, and search. No internet needed after installation.

**State, 2026-12-28**
- Runs on the Orin NX 16 GB box: speech to text and translation on the graphics chip, face detection on the DLA. Captions come about 2 seconds after a sentence. All figures: `bench/BOX.md`.
- Tested on the box: 186 automatic tests, a click-test of every button (53 steps), a 30-minute run.
- **Not tested yet:** installing on a second box, a USB camera, a network drive as save folder, several people in the picture, two real microphones, sound over HDMI, a power cut.
- **No login.** Use it only on a separate network until roles are added.

## Install on a new box
**You need:** an NVIDIA Jetson Orin NX with 16 GB and JetPack 6.2, a microphone, 40 GB free, and internet for this once. Quit NVS and other AI apps first. It takes about 45 minutes to 2 hours (calculated).

### The easy way: one command
Open a terminal on the box, paste this line, press Enter:

```
wget -qO- https://raw.githubusercontent.com/ConanChang728/meetbox/main/meetbox_install.sh | bash
```

It asks for the password of the box, and once for `yes` to NVIDIA's licence. Then it does everything, also Docker and Docker Compose, and opens MeetBox. **If it stops, paste the same line again:** it goes on where it was. Meetings, settings and models stay.

Only this box can open the page. For every device on the network (there is no password!), put `bash -s -- --all` in place of `bash` at the end, on the first install.

### Step by step
The same by hand. Paste one block after the other, and wait until each one is finished.

**1. Install the tools and NVIDIA's part for Docker**
```
echo "deb https://repo.download.nvidia.com/jetson/common r36.4 main" | sudo tee /etc/apt/sources.list.d/meetbox-nvidia.list
sudo apt-get update
sudo apt-get install -y git curl nvidia-container-toolkit
sudo rm /etc/apt/sources.list.d/meetbox-nvidia.list
```
The first line is needed because some boxes come with NVIDIA's source switched off. The last line takes it away again. "Configured multiple times" is no fault.

**2. Install Docker and Docker Compose.** First look what is there:
```
docker compose version
docker buildx version
```
Both answer with a version: go on with step 3. `docker: command not found`: paste this:
```
sudo apt-get install -y docker.io docker-buildx docker-compose-v2
```
Docker is there, but one of the two is missing: paste this. If it says "Unable to locate package", paste the block above:
```
sudo apt-get install -y docker-buildx-plugin docker-compose-plugin
```

**3. Connect Docker with the graphics chip**
```
sudo nvidia-ctk runtime configure --runtime=docker
sudo systemctl restart docker
```

**4. Allow yourself to use Docker**
```
sudo usermod -aG docker $USER
newgrp docker
```
`newgrp` is only for this terminal. Everywhere else it counts after you restart the box.

**5. Check Docker.** Each line must answer with a version, without an error
```
docker version
docker compose version
docker buildx version
```

**6. Get MeetBox and make its settings file**
```
git clone https://github.com/ConanChang728/meetbox.git ~/meetbox
cd ~/meetbox
cp .env.example .env
sed -i 's/^MB_HOST=.*/MB_HOST=127.0.0.1/' .env
```
The last line lets only this box open the page. Leave it out for every device on the network (there is no password!).

**7. Load the AI models** (5.8 GB)
```
scripts/get-models
```

**8. Build MeetBox** (loads 5.6 GB from NVIDIA, under [NVIDIA's licence](https://docs.nvidia.com/jetson/jetpack/eula/index.html); the longest step, the compiler alone takes about 26 minutes)
```
docker compose build
```

**9. Make the icon and the command, and start**
```
scripts/install-launcher.sh
~/.local/bin/meetbox start
```
The page opens by itself, or open http://localhost:8090

### If something is wrong
| You see | Do this |
|---|---|
| `docker: 'compose' is not a docker command` or `unknown command: docker compose` | Step 2: Docker Compose is missing |
| `permission denied` with `docker.sock` | Step 4, or restart the box |
| `unknown or invalid runtime name: nvidia` | Steps 1 and 3: NVIDIA's part for Docker is missing, or Docker does not know it |
| `Unable to locate package nvidia-container-toolkit` | Step 1, with its first line |
| `NVS is running` | `nvs off`, then again |

What comes from where: `install.json` and `docs/BUILD-ON-YOUR-BOX.md`. `meetbox demo` puts an example meeting into the list, when there is one in `demo/demo2` (made with `app/demo.py` from a recording of your own).

**Every day:** `meetbox start` or a double click on the icon. `meetbox off` (or right click on the icon in the app menu) turns off only MeetBox and frees its memory; meetings, settings and models stay. It refuses while a meeting runs. MeetBox does not start while NVS runs: `nvs off` first.

The next chapter tells more about each part, with the optional models.

## More about the parts
Rules: use your own folder `~/meetbox`, port 8090. Do not change the NVS setup. Stop NVS during a test and start it again after.

1. `git clone` this repository to `~/meetbox`, then `cp .env.example .env`.
2. Models (needs internet once), into `models/`:
   - `silero_vad.onnx` and `sherpa-onnx-qwen3-asr-0.6B-int8-2026-03-25.tar.bz2` from github.com/k2-fsa/sherpa-onnx/releases/tag/asr-models. Unpack the second and rename its folder to `speech`.
   - **Larger speech model to compare: Qwen3-ASR 1.7B**, about 2.3 GB, about 3.5 GB memory (figure from another program). A community conversion, Apache-2.0, tested by its author with our sherpa-onnx version. Do not take the plain int8 version from ModelScope: the author of this one found loops and empty text in it.
     ```
     B=https://huggingface.co/mccma/sherpa-onnx-qwen3-asr-1.7B-q8-2026-12-10/resolve/main
     mkdir -p models/qwen-1.7b/tokenizer && cd models/qwen-1.7b
     for f in conv_frontend.onnx encoder.int8.onnx decoder.int8.onnx decoder.q8a4g4.onnx.data tokenizer/merges.txt tokenizer/tokenizer_config.json tokenizer/vocab.json; do curl -fL -o $f $B/$f; done; cd ../..
     ```
   - For the comparison, optional: `sherpa-onnx-whisper-medium.tar.bz2` from the same page, folder renamed to `whisper-medium`.
   - Translation: Gemma 4 E4B, `gemma-4-E4B-it-Q4_0.gguf` (4.6 GB, Apache-2.0) from huggingface.co/ggml-org, into `models/gemma/`.
   - Optional, the translator before: Qwen3 4B Instruct, Q4_K_M GGUF, as `llm.gguf`. Switch between them in Settings > AI Models.
3. Speech and translation run on the graphics chip as `speech` (port 8092) and `translate` (8091) in `compose.yaml`; `docker compose build` builds llama.cpp from `llm/Dockerfile`. Speech files into `models/gpu/`, from huggingface.co/ggml-org/Qwen3-ASR-0.6B-GGUF: `Qwen3-ASR-0.6B-Q8_0.gguf` and `mmproj-Qwen3-ASR-0.6B-BF16.gguf`.
   Face detection runs as `face` (port 8093, this box only) on the DLA. Its model is loaded while `docker compose build` runs; the app also works without this part.
   **Do not run together with NVS.** `docker compose stop` frees the memory and the graphics chip, `docker compose up -d` starts again.
4. Microphone: nothing to set. `MB_AUDIO=auto` takes a USB microphone first, then the 3.5 mm jack, also when it is plugged in later.
   Cameras: on the page, Settings > Cameras (IP or USB). Set the camera to H.264: some browsers cannot show H.265. `MB_CAMERA` is only for the tests.
5. `docker compose build`, then `docker compose up -d`, open `http://<box>:8090`. After a change in `.env`: `docker compose up -d app` again.
   Tests: `docker compose run --rm dev`. The box's own Python 3.10 cannot run this code. After a change of the page also run `sh tests/check_page.sh` (needs the `node:22-alpine` image) and `sh tests/ui.sh`. After a change of `scripts/install`, `install.json` or a Dockerfile: `python3 tests/install_check.py` and `sh tests/box/run.sh`.
   **Click-test** `sh tests/ui.sh` (about 4 minutes, needs the `zenika/alpine-chrome:124` image and the AI servers): a real browser presses every button and creates, edits, saves and deletes meetings and words. It uses copies of the app with empty data and a pretend microphone, camera and monitor, so the real meetings are never touched. At the end it names each control that was shown and never pressed. A fault the owner finds gets a step in `tests/ui.py`.
   **Health check**: every hour, and with Settings > Device > Check now (`app/health.py`).

## Save folder
Settings > Save Folder: where Save makes the folder of a meeting. On the box that is `~/Documents/MeetBox` (another place: `MB_SAVED_DIR` in `.env`). A USB disk appears by itself when the desktop has mounted it. A network drive appears when it is mounted in a folder under `/mnt`; one opened only in the Files window does not.

## Box LEDs
Settings > Device is the same page in all apps of the box. Its figures come from the Deck (https://github.com/ConanChang728/deck). On a box without the Deck, MeetBox measures itself (`app/device.py`, `shared/`).

Settings > Device > LEDs switches the system light and the Wi-Fi light of the box (`MB_LED`, `MB_LED_WIFI` in `.env`, `app/light.py`). The Wi-Fi itself is not touched. The choices also stay when MeetBox is off. After a restart of the box the lights are on until MeetBox starts. By hand: `echo 1 | sudo tee /sys/class/leds/sys-led/brightness`, and `echo 1 | sudo tee /sys/class/leds/wlan-led/link /sys/class/leds/wlan-led/tx`.

## Remote use, without a screen on the box
Set `MB_HOST` in `.env` to the box's Tailscale address (`tailscale ip -4`). Then only devices in the same Tailscale network can open `http://<that address>:8090`. Empty = every network, and the page has no login. The microphone is always the one on the box.

On the box's own screen the page is always at `http://localhost:8090`, also without Tailscale.

## Self-test with a normal microphone (one person, first PoC)
1. Any USB headset or USB conference microphone. Do not use the 3.5 mm jack for the first test: the box documents call it line-out only.
2. Leave `MB_CAMERA` empty. Start the box, open the page, press Start > **Microphone test**. If the dashes move when you speak, the microphone works.
3. Press Start (camera off, Recording on), speak 5 minutes: English, Japanese, then English words inside Japanese, with numbers, codes and "do not".
4. **Tap every wrong sentence** and say what is wrong: heard, translated, or words missing. Then repeat with a fan or engine sound beside you.
5. Press Stop. **Test result** shows the count and the delay; **Copy test report** gives a table to keep.

## The 3.5 mm jack (found on the box, 2026-12-26)
The board has an RT5640 sound chip with a microphone path, but it does not report a plug: nothing appears when a microphone is connected. With `MB_AUDIO=auto` it is used when there is no USB microphone (in stereo, mono gives no sound at all). Close the Sound settings window on the box: it blocks the microphone for the app. Not proven yet with a real voice.

## Order of the tests
First the self-test above. Later: a 30-minute meeting with the network cable unplugged, and pulling the power during a meeting (at most about 5 s of sound may be lost).

## Languages
- Any two of English, Japanese and Chinese. Default: English + Japanese. Choose in the Start window, or tap the language name on a box, also during a meeting. After a change the last 5 sentences are translated again; older ones stay as they are.
- People may speak any of the three at any time. Each sentence is stored in `en`, `zh`, `ja`; `langs` of the meeting says which two are shown.
- **Other spoken languages are not translated (owner, 2026-12-26: limited scope).** Recognised: both boxes show the name, for example `[Korean …]`. Not recognised: `[other language …]`. The heard words are kept in `original`; minutes skip them. The language is found from the text (`other()` in `engines.py`), because the speech model does not report it. When in doubt it counts as English.
- Simplified/Traditional is for Chinese only; Japanese text is never converted.
- A sentence ends after 0.6 s of silence (`PAUSE` in `pipeline.py`).

## Choose and compare AI models
Page **AI usage** (live load, history, memory, models). Tick the languages people speak → the box suggests a model → choose it, or record 8 seconds and compare all installed models.
- `models.json` is the list. A speech model is installed when its folder is in `models/` (`speech` = Qwen 0.6B, `qwen-1.7b`, `whisper-medium`, `whisper-large-v3`, sherpa-onnx format). A translation model is installed when its file is there; added files are in `models/added`.
- Translation: one model is in the memory at a time (`llm/models.ini`, llama-server in router mode). **Settings > AI Models** switches, adds (a `.gguf` file up to 6.5 GB, by Hugging Face link or from the computer) and deletes. Each model is tested with 8 sentences when it is switched on.
- Models are used in the order of `models.json` until you choose one; the choice is saved.
- Models can be changed only when no meeting runs. Languages can be changed at any time.
- Suggestions are fixed rules in `static/index.html` (`advise`), from published error rates and our test. They are not measured on the box.

Speech runs on the graphics chip. If that server is not there, the app uses the processor (slow) and changes back before the next meeting.

## Files
`app/checks.py` rules for numbers, codes, "not" · `app/pipeline.py` live meeting · `app/recorder.py` camera · `app/faces.py` and `face/` face detection on the DLA · `app/minutes.py` minutes and source check · `app/store.py` data and search · `app/engines.py` model connections · `app/models.py` choose and compare · `app/main.py` web server · `static/index.html` all screens (opens alone with sample data) · `bench/` speech test · `bench/run_translate.py` translation test · `tests/` automatic tests

## Licences to check before any sale
Whisper MIT · Qwen3 and Qwen3-ASR Apache-2.0 · sherpa-onnx Apache-2.0 · Silero VAD MIT · FastAPI MIT · OpenCC Apache-2.0 · **FFmpeg: LGPL or GPL, depends on the build** · Kokoro (test voices only) Apache-2.0

## After a meeting
Meetings > open one. **Save** keeps all and locks it, **Save scripts only** deletes sound and video, **Discard** (in the list: Delete) moves it to Settings > Deleted, where Undo brings it back. The minutes appear by themselves, about a minute or two after Stop. **Play as a demo** lets the AI hear the sound as if it were spoken now and makes a new meeting of it; the first one stays as it is. **Play back** shows the saved transcript with its sound, without AI.

The browser plays sound through the speaker of the computer it runs on. Choosing the speaker on the page needs https; without it, change the speaker in Windows or macOS.

## Licences
Copyright (C) 2026 Conan Chang. MeetBox is free software under the **Apache License 2.0** ([LICENSE](LICENSE)), without any warranty. Parts made by others: [NOTICE](NOTICE).

Settings > License lists every part made by others with its text. Add new parts in `app/licenses.py`. Recordings are never in git.

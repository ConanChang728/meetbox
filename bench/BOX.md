# Measurements on the box

## Steps 1 and 2: 2026-12-26
Box: Orin NX 16 GB, L4T 36.4.4, power mode 40W, 8 CPU cores. NVS was not running; no other containers.

- Sound: no USB microphone connected yet. `arecord -l` shows only the board's own sound card (APE), which does not prove that the 3.5 mm jack has a microphone input.
- No CUDA compiler on the system: llama.cpp must be built inside an NVIDIA container (step 4).
- Docker build works. **48 of 48 tests pass** (7.6 s). One warning only: `httpx` with Starlette's test client is deprecated.

| Model | Source | Checked |
|---|---|---|
| Qwen3-ASR 0.6B (`speech`) | k2-fsa, `sherpa-onnx-qwen3-asr-0.6B-int8-2026-03-25` | size only, no checksum published |
| Qwen3-ASR 1.7B (`qwen-1.7b`) | mccma, revision `f3a7b44c355d` | model files by checksum |
| Whisper medium (`whisper-medium`) | k2-fsa, `sherpa-onnx-whisper-medium` | size only, no checksum published |
| Qwen3 4B Instruct 2507 Q4_K_M (`llm.gguf`) | unsloth, revision `a06e946bb6b6`, `Qwen3-4B-Instruct-2507-Q4_K_M.gguf` | checksum |
| Silero VAD (`silero_vad.onnx`) | k2-fsa, `asr-models` release | downloaded, not checked |

The models are downloaded, not yet run. Speed and quality: step 3.

## Steps 3 and 4: 2026-12-26
Power mode 40W (CPU limit 1.5 GHz), NVS not running.

### Speech: the processor is too slow, the graphics chip is fast enough
Wait in seconds for one second of sound (target below 0.5, lower is better):

| Model | Processor | Graphics chip (llama.cpp v1.2.0) |
|---|---|---|
| Qwen3-ASR 0.6B | 0.52 (4 threads, owner's recordings; 6 or 8 threads do not help) | **0.09** |
| Qwen3-ASR 1.7B | 1.3 (2 threads, other work was running) | 0.16 |
| Whisper medium | 3.3 (2 threads, other work was running) | not tested |

Japanese list, wrong characters quiet / engine 10 dB below / engine as loud: 0.6B 16 / 19 / 32 %, 1.7B 14 / 17 / 23 %. Numbers right: 0.6B 11, 11, 8 of 11; 1.7B 10, 9, 7 of 11. English and Chinese list: almost the same for both.
Choice: **0.6B on the graphics chip.** 1.7B plus the 4B translation filled the memory (13.8 of 15.6 GB, swapping; measured before the server's own cache was switched off).

### Translation: Qwen3 4B on the graphics chip
16 of 16 Japanese test sentences passed the rules; 0.9 s typical, 1.3 s slowest (with the speech model loaded beside it).

### Everything together
100 s played through the full app: owner's recording (a video), Japanese and Chinese test sentences. Computer voices for the last two.
Sentence end to finished translation: typical 2.6 s, slowest 4.7 s, 11 of 16 in 3 s or less. Chinese is slowest: it needs two translations. GPU 45 % on average, 99 % at the peak. Memory 9 GB in total with the desktop. 53 °C. Power 11 W on average, 21 W at the peak.

### Faults found and fixed
- Speech without a pause gave no text at all: now cut after 6 to 10 s.
- A busy microphone ended the sound for the whole meeting: now it keeps trying.
- A tiny rest of sound gave a false "speech model did not answer".

### Weak points seen
Codes in Japanese (P-304 heard as "B三ゼロ四", V-117 as V-17: the first is flagged, **the second is not**). Words from the site dictionary are sent to the speech model and helped a little. Names of products.

### 30-minute meeting: 2026-12-26, 11:32 to 12:03
The same 100 s played 18 times through the full app, 276 sentences, nothing else running. Not a real meeting and no real microphone.
Sentence end to finished translation: typical 2.5 s, slowest 4.4 s, 197 of 276 (71 %) in 3 s or less. Japanese 2.0 s, English 2.8 s, Chinese 3.8 s typical. No sentence without translation, no slowing down (first quarter 2.6 s, last quarter 2.7 s on average).
GPU 29 % on average, 54 °C at most, memory steady at 9.0 GB.

### Words while somebody speaks: 2026-12-26, afternoon
40W, NVS not running, sound files through the full app (owner's recording, then computer voices), 100 s, English + Japanese on screen, 16 sentences.

| | Before | Now |
|---|---|---|
| First words on the screen | after the sentence | **0.9 s after speech starts** (typical; slowest 1.8 s) |
| Translation starts, after the sentence ends | complete at 2.6 s | English 0.7 s, Japanese 1.1 s typical |
| Translation finished, typical / slowest | 2.6 / 4.7 s | 2.2 / 4.5 s |
| Chinese (two translations, now at the same time) | 3.8 s typical in the 30-minute test | 2.4 s |
| Graphics chip, average | 45 % | 66 % |

Memory 9.2 GB, 48 °C. With English + Chinese on screen (61 s, 9 sentences): finished 2.0 s typical, 2.5 s slowest, graphics chip 64 %.
First words of a Chinese sentence with English + Japanese on screen: about 1 s, as a first translation. It changes while the person speaks, above all in Japanese.
Not tested: a long meeting with this version, a real microphone and voice.

### Three languages, four boxes: 2026-12-26, afternoon
40W, NVS not running, 61 s of computer voices (5 Japanese, 4 Chinese sentences), English + Japanese + Chinese: finished 1.9 s typical, 2.9 s slowest, all 9 within 3 s; graphics chip 45 % on average, 49 °C, memory 9.6 GB. No slower than two languages: the spoken language is on the screen, so two translations are enough and no early ones are needed. English speech with three languages: not measured.

### USB microphone: 2026-12-26
A small USB microphone works without a driver. `.env`: `MB_AUDIO=plughw:CARD=USBMIC,DEV=0`, `MB_AUDIO_CHANNELS=1`. Quality with a real voice: not measured yet.

### Memory of the AI models: 2026-12-26
Free memory before and after stopping both model servers: about 4.0 GB for the two together (4.0 when started again, 4.6 when stopped). A figure for each one alone was not reliable, repeated runs differed by gigabytes.

### The owner's 9-minute recording: 2026-12-26, evening
40W, NVS not running, through the full app at real speed. English, Japanese and Chinese on screen. It is played-back video speech with almost no pauses, so most cuts are forced in the middle of a sentence. Tool: `bench/replay.py`.

| | Old version (live meeting) | Whole sentences (`MB_WHOLE=1`) | Now (`MB_WHOLE=0`), first 85 s only |
|---|---|---|---|
| Typical / slowest delay | 2.7 / 4.0 s | 5.2 / 9.2 s | 2.95 / 3.4 s |
| Warnings | 16, all false | 1 | 3 |
| Translation in the wrong language | 1 | 0 | 0 |
| Graphics chip, average | not measured | 82 % | not measured |

Minutes of this meeting failed before: the model wrote an endless list of actions until its room was full (73 s for each try). With short lists of fixed length: ready for 51 sentences in about 65 s, for 81 sentences in about 85 s, in three languages.

### Gemma 4 E4B as translator, compared with Qwen3 4B: 2026-12-26, evening
40W, NVS not running, llama.cpp v1.2.0, ggml-org Q4_0 file (4.6 GB) in `models/gemma/`, same prompt. Speech to text stayed Qwen3-ASR 0.6B. One run each.

| | Qwen3 4B | Gemma 4 E4B |
|---|---|---|
| 62 translations, typical / slowest | 1.19 / 2.85 s | 1.23 / 2.64 s |
| Captions, owner's recording, first 80-85 s, typical / slowest | 2.95 / 3.4 s | 2.73 / 3.09 s |
| Memory used, whole box with speech model | about 9 GB | 10.8 GB |

Read by Claude, not yet by the owner. English to Japanese: Gemma clearly better (natural, "Claude" stays "Claude"; Qwen wrote クレア, クラウド, アグエント). To English and Chinese: about equal, each has some mistakes.
Dangerous mistakes: Qwen turned "Close V-117 before you open V-118" around in Japanese, and "moved from March 4 to March 14" into "takes place from ... to". Gemma wrote "2 to 4 pm" once as 2時から16時 and once without "pm". Not tested: minutes, a long meeting, GPU load.

### Gemma 4 E4B is the translator: 2026-12-26, evening
40W, NVS not running. One run each.
- Minutes of the owner's recording (81 sentences, three languages): 51 s, with the Japanese section (Qwen3 4B: about 85 s, without it).
- Captions, three pieces of 28 s of that recording (English, Japanese, Chinese), real speed, three languages on screen: typical 2.31 s, slowest 3.52 s, 12 of 13 within 3 s, no false warnings. Graphics chip 52 % on average, 48 °C after the run.
- Memory: the two model servers take about 6.2 GB together (6.5 freed when stopped, 6.0 when started again); whole box 10 to 10.6 GB.

### Long meeting, 30 minutes, Gemma 4 E4B: 2026-12-26, night
40W, NVS not running, test copy of the app, owner's recording (9 min) four times at real speed, three languages. One run.
- 275 sentences, all translated. Typical delay 2.55 s, the same in each quarter; 226 of 275 (82 %) within 3 s; slowest 25.3 s, see below. 26 sentences with a warning (not read yet).
- Graphics chip 57 % on average, peak 77 %. Memory 10.8 GB at the start, 10.9 GB at the end. Highest 56 °C. Minutes ready 145 s after Stop, in three languages.
- After the fix, the whole recording once (9 min, 83 sentences): typical 2.46 s, slowest 4.51 s, 69 of 83 within 3 s, minutes 46 s after Stop.
- **Fault found and fixed:** once the speech model repeated one phrase for 23 s, until its room was full, and all captions waited. The answer now has a limit (40 tokens + 15 for each second of sound). The same fault came again by chance in a check with 175 pieces of the recording: 22.5 s without the limit, 2.4 s with it. No normal sentence was cut. Repeated text was already removed before.

### HDMI monitor and the graphics chip: 2026-12-27, morning
40W, NVS not running, monitor 2560 x 1440 at 60 Hz; the desktop is drawn at 4096 x 2304 (scaling) and made smaller. Same 84 s of the owner's recording, English + Japanese, GPU read 10 times a second for 80 s. One run each, no monitor two runs.

| | GPU quiet | GPU with captions | Clock with captions | Typical / slowest delay |
|---|---|---|---|---|
| No monitor | 1-2 % | 62 and 66 % | 966 and 1006 MHz | 2.24 / 3.22 s and 2.60 / 3.82 s |
| Monitor on, only the desktop | 0 % | 61 % | 961 MHz | 2.21 / 3.09 s |
| Monitor on, MeetBox full screen in Firefox on the box | 2 % | 77 % | 1117 MHz | 3.08 / 4.42 s |

Memory: 11.7 GB with only the desktop, 12.3 GB with the page (another Firefox window was open in both). Not measured: sound on the monitor, 120/144 Hz, a desktop without scaling.

### Correction of cut sentences: 2026-12-27, afternoon
40W, NVS not running, no page open for the test. 128 s of a test meeting (speech from the microphone, English, Japanese, Chinese, nearly no pauses), three languages on the screen, `bench/replay.py --speed 1`. One run each.

| | Without | First version | Now (`MB_MEND=1`) |
|---|---|---|---|
| Typical / slowest delay | 2.41 / 3.54 s | 2.76 / 5.30 s | 2.35 / 3.33 s |
| Within 3 s | 20 of 21 | 16 of 21 | 20 of 21 |
| GPU average | 59 % | 85 % | 70 % |

Now: no correction is started when the next piece is near, and translations that are still right are used again. Two sentences became better, one place name worse. Not measured: with the page open on the box's own monitor (about 15 points more GPU before the dots stood still).

The same day, the test meeting itself (390 s, before the correction, page on the box's monitor): typical 2.56, slowest 4.21 s, 75 % within 3 s, GPU 63 % / 80 %, memory 11.9 GB. Its three warnings were all false; the rules are corrected.

### Switching translation models: 2026-12-27
40W, NVS not running. Settings > AI Models, one model in memory at a time, each switch includes 8 test sentences (numbers, codes, "not").

| | Switch | One sentence, typical | Kept numbers, codes, "not" |
|---|---|---|---|
| Qwen3 4B | 16 s | 1.1 s | 8 of 8 |
| Gemma 4 E4B | 22 s | 1.2 s | 8 of 8 |
| Qwen3 0.6B (only to test adding: 0.43 GB downloaded in 26 s, deleted again) | not timed | 0.2 s | 5 of 8 |

The 8 sentences show gross faults only; they do not judge how natural the text is.

### Changing the models on the live page, same recording with each: 2026-12-27, evening
40W, NVS not running. Real presses on Settings > AI Models, then the first 45 s of the test meeting at real speed, three languages on the screen, 5 finished sentences each. One run each; too short for a verdict on quality.

| Speech to text | Translation | Typical delay | One translation | GPU average / peak | Memory |
|---|---|---|---|---|---|
| graphics chip | Qwen3 4B | 2.23 s | 1.39 s | 69 / 75 % | 10.2 GB |
| graphics chip | Gemma 4 E4B | 2.21 s | 1.39 s | 55 / 60 % | 12.1 GB |
| processor | Gemma 4 E4B | 4.35 s | 1.31 s | 32 / 44 % | 13.5 GB |

All four changes worked (2, 18, 24 and 10 s); the page and the server showed the same model each time.

### Does a camera slow the captions? 2026-12-27, night
40W, NVS not running. A real 54 s clip played as the microphone, three languages, speech on the graphics chip, Gemma 4 E4B, 10 sentences each, one run each. Camera: 1280 × 720 H.264 recorded, 704 × 480 passed on to one viewer (no browser on the box's own screen: not measured).

| | Typical delay | GPU average |
|---|---|---|
| no camera | 2.06 s | 52 % |
| recording | 2.01 s | 55 % |
| recording and live picture | 1.98 to 2.03 s | 48 to 60 % |
| started right after another meeting, before | 4.17 and 4.33 s | 95 % |
| started right after another meeting, now | 2.02 s | 63 % |

The camera costs nothing that can be measured. The slow case was the minutes of the meeting before: with a schema Gemma thought silently for 54 s, and a new meeting could not stop it. Now `thinking_budget_tokens: 0`, and it stops within 2 s. Minutes of this clip: 71 s before, 18 s now, the text as good (one meeting compared).
The owner's own test that evening had 4.4 to 4.7 s: speech to text was set to the processor.

### Face detection on the DLA, 2026-12-27, night
YuNet 2023mar (MIT), 480 x 288, 16-bit numbers, translated for the DLA alone ("standalone": nothing on the GPU, else the translation fails). 40W, NVS not running.
- One picture: 5.6 to 6 ms with everything around it. As fast as possible: 139 pictures a second, no change of the GPU load that can be told from the normal ups and downs.
- Same result as the unchanged model on the processor: score and box equal to about two decimals (17 pictures).
- Captions, the 54 s clip as the microphone, 10 sentences each, without camera: **without faces 2.02 and 2.06 s, with 2 pictures a second 2.01 and 2.02 s**; GPU 49 to 51 % in all four.
- Recording + live picture + faces with the real camera: 2.13 s; with the face server restarted in the middle: 2.06 s, the boxes came back by themselves.
- Clip "cam test", 2 pictures a second: a box in 58 of 102 pictures, that is almost all while the face can be seen (side view, top of the head cut off); none while a hand covers it. One picture had a second box on the same head. Limit 0.4.
- A smaller picture with a grey border finds this face better than a large one (480 wide: 0.41 to 0.75, 1280 wide: 0.30 to 0.73).
- Memory: about 40 MB for the server itself.
- Load of the DLA (2026-12-28): 5.3 of the 6 ms are the DLA itself. **2 pictures a second = 1.2 % of one DLA**; the second DLA is not used. Same boxes as the version before on 60 pictures of the clip.
- Earlier NVS tests found that a DLA model slows the GPU. That was with models 100 times larger; with this one at 2 pictures a second it cannot be measured.

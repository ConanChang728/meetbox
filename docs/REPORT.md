# MeetBox: technical report

2026-12-27. What was built and measured on a Jetson Orin NX 16 GB from 24 to 27 December 2026. Every run with its conditions is in [bench/BOX.md](../bench/BOX.md); the first speech tests are in [bench/RESULTS.md](../bench/RESULTS.md). Most figures come from one run, so read them as a direction, not as a guarantee.

## 1. How it works
```
microphone → cut at pauses → speech to text → translation → rules check → boxes on the screen
             Silero VAD      Qwen3-ASR 0.6B   Gemma 4 E4B    numbers, codes, "not"
             processor       graphics chip    graphics chip  processor
```
The sound is saved first; nothing after it can lose it. Three containers: the app, the speech server and the translation server (both llama.cpp with CUDA).

## 2. Speech to text: the graphics chip decides
Seconds of work for one second of sound (below 0.5 is needed for live use):

| Model | Processor | Graphics chip | Japanese errors, quiet / loud |
|---|---|---|---|
| **Qwen3-ASR 0.6B** | 0.52 | **0.09** | 16 / 32 % |
| Qwen3-ASR 1.7B | 1.3 | 0.16 | 14 / 23 % |
| Whisper medium | 3.3 | not tested | 12 / 28 % (other computer) |

Errors: 14 sentences with a computer voice; another correct spelling counts as wrong, so the real rate is lower. The 1.7B model hears a little better, but together with the translation it filled the memory (13.8 of 15.6 GB).

## 3. Translation: Gemma 4 E4B against Qwen3 4B
| | Qwen3 4B | Gemma 4 E4B |
|---|---|---|
| 62 translations, typical / slowest | 1.19 / 2.85 s | 1.23 / 2.64 s |
| Caption delay, typical / slowest | 2.95 / 3.4 s | 2.73 / 3.09 s |
| Memory, whole box | about 9 GB | 10.8 GB |
| Switching to it, with 8 test sentences | 16 s | 22 s |
| Quality, read by Claude, not by a native speaker | Names wrong in Japanese, one safety order turned around | Japanese clearly more natural, one time of day wrong |

## 4. What made it fast enough
| Change | Effect |
|---|---|
| Speech from the processor to the graphics chip | one sentence 3.5 s → 0.55 s |
| Live words and translation while people speak | first words after 0.9 s instead of after the sentence; GPU 45 → 66 % |
| Show a cut sentence at once, correct it later in idle time | 2.35 s instead of 5.2 s when nobody pauses; GPU 59 → 70 % |
| Length limits for every answer of a model | one repeated phrase had stopped all captions for 25 s; the same fault then took 2.4 s |
| Fixed length for the minutes | they never ended before; now 46 to 145 s after Stop |
| One translation model in memory at a time | room for a model up to about 6.5 GB (estimate) |

## 5. Load of the box
| Test | GPU average | Memory | Delay, typical / slowest |
|---|---|---|---|
| 30 minutes, three languages | 57 % (peak 77 %) | 10.9 GB, steady | 2.55 / 25.3 s (fault above, since fixed) |
| 9 minutes after the fix | not noted | not noted | 2.46 / 4.51 s |
| Page full screen on the box's own monitor | 77 % | 12.3 GB | 3.08 / 4.42 s |
| Now, with sentence correction | 70 % | not noted | 2.35 / 3.33 s |

Up to 56 °C. Power 11 W on average and 21 W at the peak in the first full run (with the older translator).

## 6. Weak points
- Loud noise in Japanese: "do not enter area 2" became "please come to meet". It looks normal, so no rule can catch it.
- Codes such as P-304 and V-117 are often misheard. The rules flag many, not all.
- The rules check numbers, codes and "not", nothing else.
- Tests used computer voices, played recordings and one speaker. A real meeting with several people is still missing.

## 7. How it is tested
Automatic tests of the program, and a click-test that presses every control of the page with a pretend microphone, camera and monitor. Each fault found by the owner becomes a step. A health check runs every hour.

## 8. Licences and privacy
All parts made by others and their licence texts are in Settings > License. Sound, text and minutes stay on the box.

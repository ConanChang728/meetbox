# MeetBox: product specification

Version of 2026-12-27. Figures are measured on one box (see [REPORT.md](REPORT.md)); what is not tested is marked.

## What it is
A small box for one meeting room that listens, writes down what is said and translates it on the screen while people speak. All AI runs inside the box. No cloud, no internet, no fee per minute.

**For:** teams who speak different languages at places with weak or no internet, or where sound may not leave the site: construction, mines, oil and gas, factories. A few people in the room, one or two talking.

## What it does
| Part | Function |
|---|---|
| Live captions | Words appear in grey while somebody speaks; the finished sentence and its translation follow |
| Languages in | English, Chinese (Mandarin), Japanese, mixed in one meeting, no switching. Other languages: the name is shown, for example [Korean …]; not translated yet |
| Languages out | One to four boxes at the same time: English, Japanese, Chinese simplified, Chinese traditional. Can be changed during the meeting |
| Warnings | Marks a sentence when a number, an equipment code or a "not" differs between speech and translation |
| Minutes | A short summary in each language after Stop, with source sentences to check |
| Recordings | Sound and transcript saved on the box; search in all languages; Play back with time line; Save, Save scripts only, Delete with Undo |
| Save folder | Each saved meeting also as a folder with its name: on the box, a USB disk or a network drive. Bring back puts it into MeetBox again, with its clips |
| Camera | Network (IP) or USB camera: live picture, recording with sound, green boxes round faces. It finds faces only: no names, nothing stored about them |
| Demo | Lets the AI hear a saved recording again as a new meeting |
| Dictionary | Own names and terms help hearing and translating |
| AI models | Compare, switch, add and delete in Settings; only one translation model is in memory |
| AI usage | GPU, memory, temperature, power and caption delay, live and as history |
| Box LEDs | Switch the system light and the Wi-Fi light of the box off, for example at night, and on again |
| Health check | Every hour: models, microphone, disk, memory, temperature |

## Hardware and software
| | |
|---|---|
| Box | NVIDIA Jetson Orin NX, 16 GB memory shared by processor and graphics chip, 40 W mode, JetPack 6.2.1 |
| Microphone | USB (tested with one) or a line/mic input; found automatically |
| Screen | HDMI monitor on the box, or a browser on another computer in the same private network |
| Speech to text | Qwen3-ASR 0.6B on the graphics chip. Reserve: the same on the processor (slow) |
| Translation, minutes | Gemma 4 E4B (4.6 GB). Option: Qwen3 4B (2.5 GB) or an own .gguf file up to 6.5 GB |
| Face detection | YuNet on the DLA, a separate part of the chip; the graphics chip is not used. AI usage shows its load beside the graphics chip |
| Programs | Docker, llama.cpp, FastAPI, SQLite, one web page |
| Start and stop | `meetbox start`, `meetbox off`, or the icon on the desktop |

## Performance
| | Goal | Measured |
|---|---|---|
| First words after somebody starts to speak | about 1 s | 0.9 s typical |
| Sentence end to finished translation | 3 s | 2.3 to 2.7 s typical, 3 to 4.5 s slowest in most runs |
| 30-minute meeting, three languages | no slowing down | 2.55 s in each quarter; 82 % within 3 s |
| Graphics chip | below 80 % on average | 52 to 70 %; 77 % with the page full screen on the box |
| Memory, whole box | below 16 GB | 10 to 12.3 GB |
| Temperature | | 56 °C at most in the 30-minute run |
| Start | | 16 s |

## Limits
- Japanese in loud noise: a sentence can come out wrong and still look normal. Keep the microphone near the speaker.
- Equipment codes are often misheard, above all in Japanese. Two people talking at once is not solved.
- Translations are a help, not a proof. Repeat safety orders in the listener's language.
- No login yet: use it only in a private network. Tell people that they are recorded.
- Not tested: two microphones at once, USB cameras, face detection with several people, sound on an HDMI monitor, a full installation on a second box.
- Not built: email of the minutes, voice output, translation of further languages.

## Next, for the owner to decide
Dictionary with site and place names · test with four real people · second microphone · login · product name.

# Speech test 1: 2026-12-23

16 sentences (6 English, 6 Chinese, 4 mixed; `script.json`), computer-made voices, each in 3 versions: quiet, engine noise 10 dB below the voice (snr10), engine noise as loud as the voice (snr0). CPU, small sample.

| Model | Sound | Codes | Numbers | "Do not" | English words in Chinese |
|---|---|---|---|---|---|
| qwen | clean | 4/4 | 11/11 | 4/4 | 5/8 |
| qwen | snr10 | 4/4 | 11/11 | 4/4 | 3/8 |
| qwen | snr0 | 3/4 | 10/11 | 4/4 | 1/8 |
| qwen-hot | clean | 3/4 | 11/11 | 4/4 | 5/8 |
| qwen-hot | snr10 | 4/4 | 11/11 | 4/4 | 4/8 |
| qwen-hot | snr0 | 2/4 | 10/11 | 4/4 | 2/8 |
| whisper | clean | 2/4 | 11/11 | 4/4 | 6/8 |
| whisper | snr10 | 3/4 | 11/11 | 4/4 | 3/8 |
| whisper | snr0 | 1/4 | 9/11 | 4/4 | 0/8 |
| whisper-large | clean | 4/4 | 11/11 | 4/4 | 4/8 |
| whisper-large | snr10 | 4/4 | 11/11 | 4/4 | 3/8 |
| whisper-large | snr0 | 1/4 | 10/11 | 4/4 | 0/8 |
| whisper-translate | clean | 2/4 | 11/11 | 4/4 | 6/8 |
| whisper-translate | snr10 | 3/4 | 11/11 | 4/4 | 5/8 |
| whisper-translate | snr0 | 1/4 | 9/11 | 4/4 | 2/8 |

qwen = Qwen3-ASR 0.6B INT8. qwen-hot = the same with a word list. whisper = Whisper medium INT8, automatic language. whisper-translate = Whisper medium, direct to English. "Do not" counts only whether a negative word is still there, not whether the sentence is right.

## Findings
1. **Numbers and "do not" are strong** in both models, also with noise.
2. **Qwen3-ASR is better for equipment codes** and stays stable in loud noise. Whisper reads "V" as "fee" and T-201 as "TL01".
3. **English words inside a Chinese sentence are the weak point of both.** Even in quiet, 2 to 3 of 8 are lost; in loud noise, almost all.
4. **Wrong text can look normal.** "This change order is not approved yet" became "this pot is not cooked yet" (Chinese). No rule catches this. A human must approve the minutes.
5. **A word list did not clearly help** in this test (codes slightly worse, words slightly better).
6. Whisper direct to English is wrong in loud noise without any sign of doubt ("The total weight of the aircraft is 28.8 kg").
7. Qwen3-ASR sometimes puts its own tags in the text. The app removes them.

8. **Larger is not better here.** Whisper large-v3 (added in the afternoon) fixes the equipment codes in quiet and medium noise (4/4), but in loud noise it is as weak as medium, and it does not help with English words inside Chinese. Qwen3-ASR 0.6B stays better, at a much smaller size.

## Limits
- Computer voices: clean, no real accent. Some English words inside Chinese may also be badly spoken by the voice generator ("valve" failed for Qwen in every version, but not for Whisper). Real people are needed.
- Two errors in the first runs were mine, not the models': digits read in the wrong language, and Whisper fixed to English. Both corrected before this table.
- Speed here says nothing about the box.

## Choice for now
**Qwen3-ASR first, Whisper as fallback.** Decide after real voices: 3 people, mixed English and Mandarin, on the box.

---

# Speech test 2, Japanese: 2026-12-25

14 sentences for a site meeting (`script_ja.json`), two of them with English words said the Japanese way. Computer-made voice (Open JTalk), the same three sound versions as test 1.

| Model | Sound | Codes | Numbers | "Do not" | Site words | Wrong characters* |
|---|---|---|---|---|---|---|
| Qwen3-ASR 0.6B | quiet | 2/3 | 10/11 | 4/4 | 5/6 | 19 % |
| Qwen3-ASR 0.6B | engine, 10 dB below the voice | 0/3 | 11/11 | 4/4 | 4/6 | 24 % |
| Qwen3-ASR 0.6B | engine as loud as the voice | 0/3 | 9/11 | 3/4 | 3/6 | 41 % |
| Whisper medium | quiet | 2/3 | 11/11 | 4/4 | 4/6 | 12 % |
| Whisper medium | engine, 10 dB below the voice | 1/3 | 11/11 | 4/4 | 4/6 | 18 % |
| Whisper medium | engine as loud as the voice | 0/3 | 10/11 | 4/4 | 1/6 | 28 % |

*Without numbers, codes and punctuation. A different but correct spelling (kanji or kana) counts as wrong, so the real rate is lower.

**Speed in the real app** (2-core computer, no graphics chip, no translation): Qwen ready 1.5 to 2.4 s after each sentence. Whisper fell behind sentence by sentence, up to 27 s. Whisper always works on a 30-second window, so short sentences cost the same as long ones.

## Findings
1. **Whisper medium hears Japanese better, Qwen is fast enough for live captions.** Live: Qwen. Whisper only if the box is fast enough.
2. **Loud noise is dangerous in Japanese.** Qwen turned "do not enter area 2" into "please come to meet". The microphone must be near the speaker.
3. **Codes are weak in both** (P-304, V-117), much weaker than in English.
4. A pause of 0.4 s cut 6 of 14 Japanese sentences at a comma. With 0.6 s none were cut. The app now uses 0.6 s for Japanese.

## Limits
One computer voice, 14 sentences. The voice itself says some English words badly. Whisper large-v3 and Qwen3-ASR 1.7B were not tested. A learner's accent was not tested at all.

**Correction, 2026-12-25:** Qwen3-ASR 1.7B does exist for sherpa-onnx (community conversions). It could not be downloaded to the test computer, so it is not tested yet. Test it on the box (README, step 2).

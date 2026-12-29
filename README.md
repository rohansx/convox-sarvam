# Convox

**Speak your language. Be heard in theirs.**

A delivery rider in Bengaluru speaks Hindi. The customer speaks Kannada. "Gate number 2, third
floor, flat 304" does not survive the call, so the order is late or cancelled, though both of them
wanted it delivered.

Convox is a live interpreter for that call. Each person speaks their own language and hears the
other in theirs.

**Try it: [convox.ai/call](https://convox.ai/call).** No sign-up, no app. Allow the microphone, then:

- **Alone:** call Basavaraj, a Bengaluru bike-taxi rider who speaks only Kannada, Santosh, a
  delivery agent who speaks only Marathi, or Murugan, who speaks only Tamil. Sarvam 105B plays
  them. They hear only Convox's translation of you, and their replies come back through the same
  interpreter.
- **With someone:** start a call and send them the link. Each of you picks your own language.

Hindi, Kannada, Marathi, Tamil, Telugu, Gujarati, Bengali and English, in any pair. This version
runs in the browser, not on phone calls.

Built for the Sarvam AI Year-End Hackathon, December 25–30, 2026.

## It checks itself before it speaks

A wrong translation that sounds confident is worse than none. While building this we saw
"Can you help me?" turn into "Can I help you?", and a medicine "tablet" turn into a "plate". So
every translation is checked first:

1. **Numbers.** Flat numbers, bike numbers and prices must survive unchanged, and are highlighted for both people.
2. **Meaning.** Sarvam Prism scores whether the translation is faithful: same meaning, same person
   doing the action, nothing reversed or dropped.
3. **Second try.** If either check fails, another translator has a go.
4. **Honesty.** If that fails too, both people are told to check the numbers or rephrase.

In a small hand-made test, Prism passed 4 of 4 good translations and caught 3 of 4 bad ones,
including a dropped "do not" in a medicine warning. It missed the "plate", and in Kannada it also
missed "which floor should *I* come to?" turning into "should *you* come to?", so we changed the
translator's instructions for that. Checking lowers the risk; it does not remove it.

## What happens in a turn

```
microphone ─► pause found ─► Saaras v4 ─► Sarvam 105B ─► Prism check ─► Bulbul ─► other person
                             (listen)     (translate)        │          (speak)
                                    └────► Prism: feeling ───┼──────────────▲
                                                             └─► Mayura, if not trusted
```

| Sarvam product | Used for | Code |
|---|---|---|
| Saaras v4 | Speech to text | `transcribe` |
| Sarvam 105B | Translation, and playing the other person when you try it alone | `_translate_105b`, `reply` |
| Sarvam Prism | Is the translation faithful? Which feeling do the words express? | `_doubt`, `feeling` |
| Mayura | Second translator when the first is not trusted | `_translate_mayura` |
| Bulbul | The voice, streamed as it is made | `speak` |

All of it is in [`convox/sarvam.py`](convox/sarvam.py). The AI partner is in
[`convox/partner.py`](convox/partner.py): an ordinary member of the call whose phone is a program.

## Run it

You need [uv](https://docs.astral.sh/uv/) and a Sarvam API key.

```bash
git clone https://github.com/rohansx/convox-sarvam && cd convox-sarvam
cp .env.example .env        # put your key in it
uv run --env-file .env uvicorn convox.app:create_app --factory --port 8000
```

Open http://localhost:8000/call. Browsers only allow the microphone on `localhost` or HTTPS, so to call
from two devices put it behind HTTPS. Use headphones if both people are in the same room.

No second person or microphone? This plays a short call between a Hindi-speaking rider
and a Kannada-speaking customer through your server:

```bash
uv run --env-file .env python simulate.py http://localhost:8000
```

Tests need no key: `uv run pytest`

## Host it

[`deploy/`](deploy) is how it runs on convox.ai: one container behind Traefik, which sends only
`/call` to it. The rest of the domain stays with the main Convox site.

## Limits

- Bulbul has no Tamil woman's voice yet, so that choice borrows a Telugu one.
- The page's own words are in Hindi, Kannada and English; other languages see English there.
- Turns, not talking over each other: it translates when you pause for 0.7 seconds.
- Speech is found by loudness, so a noisy street will confuse it.
- The feeling comes from the words, not from the tone of voice.
- Audio and text go to Sarvam AI to be processed. This server keeps calls in memory only and does
  not save them.
- Anyone who can open the server can spend its credits, so calls are capped by length, number and
  day. See `.env.example`.

## What existed before the hackathon

Convox is an existing, closed-source product by the same author, and convox.ai is its site. This
repository is a separate, smaller open-source version written during the hackathon. The call page's look comes from convox.ai. The pause detector was adapted from the
author's MIT-licensed [convox-twilio](https://github.com/rohansx/convox-twilio).

MIT licence.

# AI lead follow-up

[![tests](https://github.com/faridaboukamel/ai-lead-followup/actions/workflows/tests.yml/badge.svg)](https://github.com/faridaboukamel/ai-lead-followup/actions/workflows/tests.yml)

Turns new enquiries, in English or Arabic, into scored leads with a drafted reply. A person approves every reply before it goes out.

It runs without any account or API key. Add an Anthropic API key and Claude reads the leads and writes the drafts instead of the built-in rules.

![The review queue, sorted by score](docs/queue.png)

> A personal demo project. Palmline Studio and every lead in it are fictional, and no email is ever sent.

## The problem

Small teams get enquiries from a website form, spreadsheets and other tools. Good leads wait while someone reads everything, copies it around and writes a first reply. Letting an AI answer on its own is risky, because anyone can type anything into a contact form.

## What it does

- **Takes leads in three ways:** a form in English and Arabic, a CSV import, and a webhook with signed requests.
- **Removes duplicates** by email or phone, across formats (`050 010 0101` and `+971 50 010 0101` match). A repeat message is kept in the first lead's history, so nothing is lost.
- **Reads each lead** for language, intent, budget and urgency.
- **Scores it from 0 to 100** with fixed rules, and shows the reason for every point.
- **Drafts a reply** in the lead's own language.
- **Waits for a person** to approve, edit or reject. Approved replies go to a mock outbox.
- **Exports** to CSV, which opens in Excel or Google Sheets, and optionally to Notion.

| Review a lead | A message that tries to trick the AI |
| --- | --- |
| ![An Arabic lead with its score and drafted reply](docs/lead.png) | ![A flagged lead with a score of 0](docs/injection.png) |

## How it works

```mermaid
flowchart LR
    F[Web form] --> V
    C[CSV import] --> V
    W[Signed webhook] --> V
    V[Validate] --> D[(SQLite<br>unique email and phone)]
    D --> S{Tries to instruct<br>an AI?}
    S -- yes --> R[Keyword rules<br>and templates]
    S -- no --> K{API key set?}
    K -- no --> R
    K -- yes --> M[Claude]
    M --> Q{Answer passes<br>the checks?}
    Q -- no --> R
    Q -- yes --> P[Score with fixed rules]
    R --> P
    P --> H[Person reviews]
    H -- approve --> O[Mock outbox]
    O -.-> N[Notion, optional]
```

| File | Job |
| --- | --- |
| `app/main.py` | Web routes and sign-in |
| `app/pipeline.py` | The steps for one lead, in order |
| `app/ai.py` | The Claude call and the checks on its answer |
| `app/rules.py` | Demo mode, also the fallback when the model fails |
| `app/scoring.py` | The 0 to 100 score |
| `app/db.py` | SQLite storage, history and outbox |
| `app/export.py` | CSV and Notion |

## Handling untrusted text

Every enquiry is treated as hostile until a person has read it.

1. The model has no tools and cannot send, approve or score anything.
2. Messages that look like orders to an AI are flagged and never reach the model.
3. The model's answer must match a strict schema. A reply with a link, an email address, a price or a percentage is thrown away, and so is one in the wrong language.
4. A budget from the model only counts if that number appears in the message.
5. If any check fails, the app uses its rules and a template, and records why.
6. Only a reviewer can approve, and only once per lead.

The flag in step 2 is a pattern match, so clever wording can get past it. The other steps do not depend on it.

## Run it

You need Python 3.11 or newer.

```bash
git clone https://github.com/faridaboukamel/ai-lead-followup.git
cd ai-lead-followup
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements-dev.txt
uvicorn app.main:create_app --factory
```

Open <http://127.0.0.1:8000/review> and import `data/sample_leads.csv`. The public form is at <http://127.0.0.1:8000>.

To use Claude, a review password, the webhook or Notion, copy `.env.example` to `.env` and fill in the lines you need. For Notion, the data source needs these properties: Name (title), Email (email), Intent (select), Score (number) and Reply (text).

<details>
<summary>Calling the webhook</summary>

`X-Signature` is the hex HMAC-SHA256 of the request body, made with `WEBHOOK_SECRET`.

```bash
BODY='{"name":"Test Person","email":"test@example.com","message":"We need a new website"}'
SIGNATURE=$(printf '%s' "$BODY" | openssl dgst -sha256 -hmac "$WEBHOOK_SECRET" | awk '{print $NF}')
curl -X POST http://127.0.0.1:8000/webhook/leads -H "X-Signature: $SIGNATURE" -d "$BODY"
```

</details>

## Tests and measured accuracy

```bash
python -m pytest             # no network needed
python -m scripts.evaluate   # compares results with hand-written labels
```

The tests run all 30 sample leads from import to outbox. They also cover scoring, duplicates, bad model output, API errors, prompt injection, sign-in and the webhook signature. The AI tests use the real Anthropic SDK against a fake API.

`scripts/evaluate.py` compares the app with labels in `data/labels.csv`. Result for **demo mode (keyword rules, no model)** on the 30 sample leads, 26 December 2026:

| Field | Correct |
| --- | --- |
| Language | 30 of 30 |
| Budget | 28 of 30 |
| Urgency | 28 of 30 |
| Intent | 23 of 30 |

The same author wrote the rules, the leads and the labels, so expect lower numbers on real enquiries. The misses are mostly indirect wording, such as "we retype the same details into four systems". That is the gap the AI mode is meant to close, but **AI mode has not been measured yet**. With a key set, the same script measures it.

## Limitations

- AI mode has been tested against a fake API only, not with live calls.
- Sending is a mock. There is no email integration.
- There is one shared reviewer login, and no rate limit on the public form.
- A repeat enquiry is added to the first lead's history but does not reopen it or change its score.
- Budgets written as words ("ten thousand dirhams") are not read.
- SQLite and in-process background work suit one server, not many.

## Next steps

- Measure AI mode with the evaluation script, on more leads written by other people.
- Send approved replies through a real email provider.
- Add reviewer accounts, so the history shows who approved what.

## Licence

[MIT](LICENSE)

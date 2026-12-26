# User guide

Upload your documents, ask questions about them, and get answers that show the page they came from.

- [What leaves your computer](#what-leaves-your-computer)
- [Set it up](#set-it-up)
- [Use it](#use-it)
- [Start, stop and update](#start-stop-and-update)
- [Settings](#settings)
- [Backups](#backups)
- [Fix a problem](#fix-a-problem)

## What leaves your computer

Your files, chats and backups are stored on your computer. Two services are needed to answer questions:

- **Voyage** makes searching by meaning possible. It receives the text of the documents you upload and the questions you ask.
- **Gemini**, from Google, writes the answers. It receives your questions, the passages found for them and, for a follow-up, the chat before it.

**On Gemini's free plan, Google may use what it receives to improve its products, and people there may read it.** [Google's terms](https://ai.google.dev/gemini-api/terms) say not to send it anything sensitive, confidential or personal. Turn on billing for your key before you or anyone else adds documents like that: then Google doesn't use them this way. Billing is also required before people in the European Economic Area, Switzerland or the United Kingdom use the app. Or [write the answers on your own computer](#write-the-answers-on-your-own-computer).

Accounts use a few more services. **Google** only takes part if you choose **Continue with Google**, and tells the app your name and email address. **Resend** delivers the emails, so it sees your email address and username. **Have I Been Pwned** tells whether a new password has leaked before. It only gets the first 5 characters of a scrambled copy, never the password.

You need an account: choose **Create an account** the first time, with a username, an email address and a password of at least 15 characters. Then open the link we email you. The app opens once your address is confirmed, and you can use it to reset a forgotten password. You stay logged in for up to 30 days, or 7 days without using the app. **Sign Out** is in the menu at the top right. After 5 wrong passwords you have to wait 15 minutes, or reset your password. Your documents and chats are private: nobody else with an account can see them, and answers only use your own files. For now, the app can only be opened on your own computer.

## Set it up

This was tested on a Mac with 16 GB of memory. Allow about 20 GB of free disk space.

1. **Install [Docker Desktop](https://www.docker.com/products/docker-desktop/) and open it.** In its settings, under Resources, give it at least 6 GB of memory.

2. **Get a Gemini key.** Log in at [aistudio.google.com/apikey](https://aistudio.google.com/apikey) and create an API key. It is free, with a limit on questions per minute and per day, which you can see [there](https://aistudio.google.com/rate-limit).

3. **Get a Voyage key.** Sign up at [dash.voyageai.com](https://dash.voyageai.com) and create an API key. The first 200 million tokens are free, far more than most people's documents need. Without a payment method on your account, Voyage allows only a few requests a minute, so uploads and some questions have to wait. Voyage's help pages don't mention a spending limit, so the app has its own: `DAILY_SPEND_LIMIT_USD`, described below.

4. **Download the app:**

   ```bash
   git clone https://github.com/madhav-02/BasicRetreivalAugmentationGeneration.git rag
   cd rag
   cp .env.example .env
   ```

5. **Open the new `.env` file in a text editor** and fill in three lines. Files starting with a dot are hidden in Finder; press Cmd+Shift+. to see them.

   - `POSTGRES_PASSWORD`: any password you make up. Choose it now, because changing it later doesn't change the database.
   - `GEMINI_API_KEY`: the key from step 2.
   - `VOYAGE_API_KEY`: the key from step 3. Don't share this file or put the keys anywhere else.

6. **Start it.** The first time downloads several gigabytes and can take 10 minutes or more.

   ```bash
   make up
   ```

7. **Open http://localhost:3000.** A green dot at the end of the bar means everything is connected.

Run every `make` command in this guide from the app's folder.

## Use it

### Add documents

Open **Documents**, then drop files in or choose them, several at once if you like. PDF, Word (.docx), Markdown and text files work, up to 50 MB and 200 pages. Scanned PDFs work too.

Files are read one at a time, and each shows how many are ahead of it. You can ask about a document once it says **Ready**. A 60-page PDF takes about two minutes, longer if it is scanned or Voyage makes the app wait. You can close the page meanwhile. Choose a file's name to read it.

If it says **Failed**, the reason is shown next to it. Fix that if you can, then choose **Try again**.

### Ask questions

Type a question and press Enter.

- **Be specific.** “How many days of annual leave do full-time staff get?” works better than “leave?”.
- **Ask follow-ups** in the same chat, such as “When do they expire?”. For a new subject, choose **New chat**.
- **Ask about certain documents only** by choosing **All documents** under the question and ticking the ones you want. The chat remembers them.

If an answer fails or you stop it, choose **Try again** under it. To give a chat a better name, open the chat history with the arrow and choose the pencil. Choose the pin there to keep a chat close by, under **Pinned** in the bar.

The app answers only from your documents. If it says it couldn't find the answer, try the words the document itself uses.

### Check the answer

**Answers can be wrong**, so check anything that matters. Numbers such as [1] show where each statement came from. Point at one to preview the passage. Choose it to open the source beside the answer: for a PDF, its page with the passage highlighted.

**Copy** takes the answer with its sources, to paste somewhere else.

**How was this answered?**, under an answer, shows which passages were found, which ones the model read, how long it took and what it cost. 👍 and 👎 are only saved on your computer.

### Delete

After deleting a document you have 10 seconds to undo it. Deleting removes its file and text, also from the sources in your chats. Answers already given stay, so delete those chats too if they contain something private. **Backups made before then still contain it** until they are deleted (see [Backups](#backups)).

## Start, stop and update

| To | Run |
|---|---|
| Start, or apply a change to `.env` | `make up` |
| Stop, keeping your data | `make down` |
| Get the latest version | `make backup`, then `git pull`, then `make up` |

After restarting your computer, open Docker Desktop, then run `make up` if the app doesn't open.

## Settings

Change these in `.env`, then run `make up`.

| Setting | What it does | Normally |
|---|---|---|
| `DAILY_SPEND_LIMIT_USD` | Most the app may spend on Voyage in a day. It counts list prices, even while your use is still free. One person can use up to half of it | 1 |
| `EMBEDDING_BATCH_TOKENS` | Raise to 100000 once you have a payment method at Voyage, for faster uploads | 6000 |
| `MAX_UPLOAD_MB` | Largest file | 50 |
| `MAX_STORAGE_MB` | Most that all documents together may take up | 1000 |
| `MAX_STORAGE_MB_PER_PERSON` | Most that one person's documents may take up | 250 |
| `MAX_PAGES` | Longest document. For more than 200, raise `WORKER_MEMORY` too | 200 |
| `WORKER_MEMORY` | Memory for reading documents. Must be less than Docker Desktop has | 4g |
| `BACKUPS_KEPT` | How many backups to keep | 7 |
| `ANSWER_MODEL` | The model that writes the answers | gemini-3.5-flash-lite |

### Keep files in the cloud

Files are kept in `data/uploads` until you set up a private Cloudflare R2 bucket. In `.env`, fill in all four lines that start with `R2_`, then run `make up`. The first 10 GB are free. `.env.example` says which kind of key to make.

Files you uploaded before that stay where they are, and don't open until you copy them over:

```bash
docker compose exec api python -m app.storage
```

The nightly backup doesn't include files that are in R2.

### Beta and prod

The same code runs in three stages, chosen by `STAGE`: `dev` on your computer, `beta` for trying changes out online, and `prod` for the one people use. They share nothing, so a mistake in beta can't reach anyone's documents. Each needs its own:

| | dev | beta | prod |
|---|---|---|---|
| `R2_BUCKET`, with a token for only that bucket | `rag-dev` | `rag-beta` | `rag-prod` |
| `MAX_STORAGE_MB` | 1000 | 1000 | 7000 |
| `APP_URL` | `http://localhost:3000` | its https address | its https address |
| `COOKIE_SECURE` | empty | `true` | `true` |
| Database, Google client and API keys | its own | its own | its own |

The free 10 GB at R2 are for your whole Cloudflare account, which is why the three limits add up to less. The app doesn't start if the bucket's name doesn't end with the stage, or if beta or prod would run without HTTPS or R2.

Never copy the tables `sessions`, `auth_tokens` and `password_credentials` from prod to another stage.

### Write the answers on your own computer

Then nothing goes to Google, but answers take longer. Install [Ollama](https://ollama.com/download), open it and download a model (about 4 GB):

```bash
ollama pull qwen3.5:4b
```

Set `ANSWER_MODEL=qwen3.5:4b` in `.env` and run `make up`. Ollama has to be open whenever you ask something.

## Backups

Every night at 3, or as soon as the computer is awake after that, your documents and chats are copied to `data/backups`. The newest 7 copies are kept and older ones are deleted. To make one now:

```bash
make backup
```

**Copy that folder to another disk now and then.** The backups are on the same disk as the app, so they don't help if it breaks or the computer is lost. They don't include `.env`, so keep your keys somewhere safe too.

### Go back to a backup

List them, then choose one by its name:

```bash
make restore
make restore BACKUP=2026-12-25-030000
```

This **replaces everything in the app** with what is in the backup. It asks first, and backs up what is there now, so you can go back.

### Move to a new computer

Follow [Set it up](#set-it-up) up to step 5. Then put your copied backups in `data/backups` inside the app's folder and run the two commands above. Restore before adding anything to the new app.

## Fix a problem

| What you see | What to do |
|---|---|
| “Cannot connect to the Docker daemon” | Open Docker Desktop, wait until it is running, then run `make up` |
| “port is already allocated” | Another program uses port 3000, 8000 or 5433. Close it, then run `make up`. For 5433, you can set another `POSTGRES_PORT` in `.env` instead |
| “password authentication failed” in the logs | `POSTGRES_PASSWORD` was changed after the first start. Put the old one back |
| “Can't reach the API”, or the page doesn't open | Run `make up`. If that fails, look at the logs (below) |
| “GEMINI_API_KEY is not set”, or “Gemini rejected the API key” | Check `GEMINI_API_KEY` in `.env`, then run `make up` |
| “Gemini's limit on questions per day was reached” | Wait until midnight Pacific Time, or turn on billing for the key |
| “Can't reach Ollama” | Open the Ollama app |
| “The model qwen3.5:4b isn't downloaded” | Run `ollama pull qwen3.5:4b` |
| “Voyage rejected the API key” | Check `VOYAGE_API_KEY` in `.env`, then run `make up` |
| “Voyage only allows a few searches a minute” | Nothing, it goes on by itself. Adding a payment method at Voyage raises the limit |
| “This would go over what one person can use in a day” | Wait until midnight UTC, or raise `DAILY_SPEND_LIMIT_USD`, of which this is half |
| “This would go over your spending limit” | Wait until midnight UTC, or raise `DAILY_SPEND_LIMIT_USD` |
| “Indexing was interrupted too many times” | The document probably needs more memory. Raise `WORKER_MEMORY`, and Docker Desktop's own limit if needed, then choose **Try again** |
| “No text found in this file” | The file is empty, or its pages are pictures that couldn't be read |
| An answer is wrong or missing | Open **How was this answered?** and follow the hint above the passages |

### Look at the logs

```bash
make logs
```

To see only what belongs to one answer, add its ID, which is the last part of the address of its “How was this answered?” page:

```bash
make logs ID=...
```

Logs never contain your keys, questions or document text.

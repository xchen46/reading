# Reading Log

A markdown-first reading log for academic papers, with a tiny built-in web viewer.
Vibe coded with Claude.

Each paper is one `.md` file with YAML frontmatter at the top. You can read and edit them in any text editor (VS Code, Obsidian, vim, etc.), keep them in git, grep over them — and also browse, search, and filter them through a local web UI.

## Folder layout

```
reading-log/
├── READ ME FIRST.html                     # ← first-time setup guide (opens in browser)
├── OLLAMA SETUP.html                      # ← optional: AI summaries via local LLM
├── start.command                          # ← double-click to launch (macOS)
├── install-autostart.command              # ← optional: server runs automatically on login
├── uninstall-autostart.command            # ← optional: undo the above
├── Reading Log.webloc                     # ← double-click to open in browser
├── papers/
│   ├── _template.md                       # copy this to start a new entry (hidden in UI)
│   ├── 2017-attention-is-all-you-need.md
│   └── 2020-scaling-laws.md
├── index.html                             # web viewer (vanilla JS, no build step)
├── server.py                              # tiny Python stdlib server
└── README.md
```

## Running the viewer

The easy way (macOS): **double-click `start.command`** in Finder. A Terminal window opens, the server starts, and your browser opens to the reading log. To stop it, close that Terminal window (or press Ctrl-C inside it).

Once the server is running, you can also double-click **`Reading Log.webloc`** to jump straight to the log in your browser without going through Finder.

### Make access even faster

A few ways to skip Finder entirely:

- **Pin to your Dock:** drag `start.command` into the right side of the Dock (next to Downloads). One click launches the log.
- **Bookmark in your browser:** load `http://127.0.0.1:8000` once, then ⌘D to bookmark it.
- **Drag the .webloc into your Dock too:** same effect, but only works if the server is already running.
- **Auto-start on login** *(recommended for daily use)*: double-click `install-autostart.command` once. From then on, the server starts automatically every time you log in to your Mac. You never need to run `start.command` again — just click the bookmark whenever you want the log. To undo this, double-click `uninstall-autostart.command`.

## Reading on your phone

The launcher (and the auto-start setup) bind the server to your local network, so you can open the log on your phone or tablet while on the same Wi-Fi.

When the server starts, look for the line that says **"Phone / tablet on the same Wi-Fi: http://192.168.x.x:8000"** — that's the URL to enter in your phone's browser. Bookmark it on your phone for instant access.

Notes:

- Both devices must be on the **same Wi-Fi network**.
- Your Mac must be **awake** when you load the page from your phone (the auto-start setup keeps the server running, but your Mac itself has to be on).
- Anyone else on your Wi-Fi (housemates, office colleagues) can also reach the URL while it's running. The log isn't password-protected — keep that in mind on public networks like coffee shops.
- The UI auto-collapses to a hamburger menu and bigger tap targets on small screens.

### Manual mode (the fallback)

If for any reason double-clicking doesn't work, open a Terminal, `cd` into this folder, and run:

```bash
python3 server.py --open
```

Requires Python 3.8+. No pip install needed — the server uses only the standard library.

The server re-reads the `papers/` directory on every request, so just save a markdown file and refresh — no rebuild step.

### Important: don't open `index.html` directly

If you double-click `index.html` to open it in your browser (a `file://...` URL), the paper list will be empty and you'll see a "Could not reach the server" message. That's expected — browsers block `file://` pages from making `fetch()` calls. Always go through `start.command` or `python3 server.py`.

### Troubleshooting

- The launcher reports `Port 8000 was busy — using 8001 instead` if something else is already on that port. Your browser will open to the right URL automatically.
- If `start.command` doesn't run when double-clicked, right-click it in Finder → Open. macOS may show a "this is from an unknown developer" warning the first time; click Open to confirm.
- If you get `python3: command not found`, install Python 3 from <https://www.python.org/downloads/>.

## Sharing this with someone else

When you send the `reading-log` folder to another Mac, double-clicking `start.command` will be blocked by macOS Gatekeeper. **Nothing's wrong with the file** — Apple just blocks anything that wasn't notarized through their $99/year developer program.

The folder includes a `READ ME FIRST.html` page. Tell the recipient to **double-click that first** (HTML files don't trigger Gatekeeper). It walks them through three launch options, with the most reliable one first:

- **Plan A: Terminal one-liner** — open Terminal, `cd` into the folder (drag the folder onto Terminal to autopaste the path), run `python3 server.py --open --lan`. Works on every macOS version, never blocked by Gatekeeper. This is what to use if the click-based options fail.
- **Plan B: Right-click → Open** — works on macOS Sonoma (14.x) and earlier. Skipped/changed in Sequoia.
- **Plan C: System Settings → Privacy & Security → Open Anyway** — required on macOS Sequoia (15.x), where Apple removed the right-click shortcut.

Each is documented step-by-step in `READ ME FIRST.html`.

### What to send

Zip the entire `reading-log` folder (right-click → Compress in Finder). The recipient unzips it, opens `READ ME FIRST.html`, then follows steps 1–3 above.

Avoid AirDropping or zipping with third-party tools (some strip the executable bit from `start.command`). If that happens, the recipient can fix it in Terminal:

```bash
chmod +x /path/to/reading-log/start.command
```

### What about Windows / Linux users?

`.command` is macOS-only. For Windows or Linux, they'll need to open a terminal, `cd` into the `reading-log` folder, and run:

```bash
python3 server.py --open
```

Everything else (the markdown files, the web UI, the server) is cross-platform.

## Adding a new paper

You have three ways:

**Quick-add by URL (fastest).** Click **+ New paper**, paste an arXiv link or DOI into the "Quick add" field at the top, and click *Fetch*. The server queries arXiv or Crossref and auto-fills title, authors, year, venue, DOI, and a short summary. Review, then click *Add paper*. From paste to saved in about 10 seconds.

Recognized formats:

- `https://arxiv.org/abs/2203.15556` (with or without version suffix)
- `https://arxiv.org/pdf/2203.15556`
- `10.1038/nature14539` (raw DOI)
- `https://doi.org/10.1038/nature14539`

**Through the web UI (manual).** Click **+ New paper** and fill in the form fields yourself. Only title is required.

**By hand.** Copy `papers/_template.md` to `papers/<year>-<short-slug>.md`, fill in the YAML frontmatter at the top, write your notes in the body, and refresh the browser. Use this when you want full control or you're importing from another system.

Files starting with `_` (like `_template.md`) are hidden from the UI.

## Editing and deleting

Open a paper and use the buttons in the top-right of the title:

- **Edit** opens the same form, pre-filled. The body shows up as a markdown textarea so any sections you wrote by hand (`## Key findings`, etc.) are preserved.
- **Delete** removes the markdown file from disk after a confirmation. If you regret it, check your Mac's Trash.

## AI summaries (optional, free, local)

The log can use a local LLM to turn a paper's abstract or your notes into a one-sentence summary. It's powered by [Ollama](https://ollama.com), which runs models directly on your Mac — no API keys, no internet, no cost. Off by default.

**For setup**, double-click `OLLAMA SETUP.html` in the folder — it walks you through install, model download, and turning it on in the reading log, with troubleshooting at the bottom. The short version follows.

### One-time setup

1. Install Ollama: `brew install ollama` *or* download the installer from <https://ollama.com>.
2. Start it (the menu-bar app will launch a local server at `localhost:11434`).
3. Pull a small model. The default the reading log uses is `llama3.2:3b` (~2 GB, fast, decent):
   ```bash
   ollama pull llama3.2:3b
   ```
   If you'd rather use something else, try `gemma2:2b`, `qwen2.5:3b`, `phi3.5:3.8b`, or anything from <https://ollama.com/library>.
4. In the reading log, click **Settings** at the bottom of the sidebar, tick **Enable AI summaries**, and (optionally) change the model name.

### Using it

- **In the quick-add modal**: after you paste an arXiv link and click *Fetch*, the abstract is automatically summarized into one sentence and dropped into the TL;DR field. (A "✨" button is still there if you want to retry.)
- **In any paper view**: a "✨ Summarize my notes" button generates a one-line `## TL;DR (AI)` section from whatever you've written in your notes.
- **Deep summary (from a PDF)**: attach a PDF to a paper (see "PDF attachments" below), then click "✨ Deep summary (from PDF)". The server reads the PDF, sends the text to Ollama, and inserts a `## Deep summary (AI)` section (~150 words) covering problem, approach, results, and significance.

For deep summaries you'll also need `pypdf`:

```bash
pip3 install pypdf
# (on newer macOS you may need: pip3 install --break-system-packages pypdf)
```

If `pypdf` isn't installed, the deep-summary button will show a clear install hint instead of failing silently.

## PDF attachments

Each paper can have a PDF attached. Open any paper and you'll see a PDF area below the notes:

- **Upload a PDF**: click "Upload a PDF" or just drag a `.pdf` file onto the area. Max 100 MB. The file is saved as `papers/<slug>.pdf` alongside the markdown file.
- **View inline**: once attached, click "Show PDF" to render it inside the page (uses your browser's native PDF viewer). Click "Open in new tab" if you want a full-screen view.
- **Replace**: upload a new file to swap it.
- **Remove**: deletes the PDF file (the markdown notes are kept intact).

PDFs aren't required, but having them attached:

- lets you read the paper inside the log instead of hunting for the file
- enables AI deep summaries
- means everything about a paper lives in one folder (markdown + pdf), easy to back up or sync

### Toggling it off

Open **Settings** in the sidebar and untick the box. The AI buttons disappear everywhere; nothing else changes. No data ever leaves your Mac either way.

### Troubleshooting

- *"Could not reach Ollama on localhost:11434"* — Ollama isn't running. Launch the Ollama app (it lives in your menu bar) or run `ollama serve` in Terminal.
- *"model not found"* — pull the model first: `ollama pull <name>`.
- Slow on the first summary? That's expected — Ollama loads the model into RAM the first time. Subsequent summaries are much faster.

## Frontmatter fields

| Field        | Type        | Notes                                                  |
|--------------|-------------|--------------------------------------------------------|
| `title`      | string      | The paper's title                                      |
| `authors`    | list        | One `- "Name"` per line                                |
| `year`       | int         | Publication year                                       |
| `venue`      | string      | Journal / conference / "arXiv"                         |
| `doi`        | string      | DOI, no URL prefix (e.g. `10.48550/arXiv.1706.03762`)  |
| `url`        | string      | Link to the paper                                      |
| `pdf`        | string      | Local path or URL to PDF (optional)                    |
| `tags`       | list        | Short tags for filtering                               |
| `status`     | enum        | `to-read`, `skimmed`, `read`, or `deep-read`           |
| `rating`     | int 0–5     | 0 = unrated                                            |
| `date_added` | YYYY-MM-DD  | When you added it to the log                           |
| `date_read`  | YYYY-MM-DD  | When you finished it (leave blank for to-read)         |

Only `title` is strictly required; everything else degrades gracefully if missing.

## What the UI gives you

- Full-text search across title, authors, tags, venue, year
- Filter by status and tag
- Sort by recently read, recently added, year, rating, or title
- Click a paper to render its full markdown notes, with frontmatter shown in a header bar
- Tag badges, star ratings, and status pills color-coded for fast scanning

## Customizing

- **Add fields**: just put them in the frontmatter. They won't break anything; they'll just be ignored by the UI until you wire them in.
- **Change the styling**: edit the `<style>` block at the top of `index.html`.
- **Add new fields to the sidebar/header**: edit the `render()` and `openPaper()` functions in `index.html` and `load_all_papers()` in `server.py`.
- **Bigger projects**: the YAML parser in `server.py` is intentionally minimal. If you need richer YAML (nested maps, multi-line strings), `pip install pyyaml` and replace `parse_frontmatter` with a call to `yaml.safe_load`.

## Deploying it for real

The included server is for local use. To put it on the web:

- **Easiest**: convert to a static site. Write a small script that pre-renders all papers to JSON + HTML, then host the result on GitHub Pages / Netlify / Cloudflare Pages.
- **Self-hosted**: drop `server.py` behind nginx with a reverse proxy, or wrap it in a process manager (systemd, pm2, supervisor). Add basic auth at the proxy layer.
- **Behind Tailscale / on a Raspberry Pi**: works as-is, just bind to `0.0.0.0` with `--host 0.0.0.0`.

## Tips for using the log day-to-day

- Keep the template small enough that logging a paper takes under 5 minutes. Otherwise you'll stop doing it.
- Capture quotes with page numbers *as you read*, not after.
- Use a small, stable set of tags. Resist adding new ones unless you'll reuse them at least 3 times.
- Re-skim the log once a month — that's when it stops being a graveyard and starts being a thinking tool.

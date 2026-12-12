# BitChord Local Music Add-on

Play your own music files in the [BitChord](https://bitchord.kushagrasingh.in) app by
running a small server on your computer. No uploads, no transcoding — BitChord streams
your original files (MP3, FLAC, and more) directly from your machine.

- 🔍 Search your library from inside BitChord
- 🎵 Original-quality streaming, including lossless FLAC metadata
- 🖼️ Album artwork from your files' embedded covers
- 🏠 Your music never leaves your own network — you host it yourself

> ⚠️ **Read this first — security:** this server has **no password**.
> Anyone who can reach it can browse and play your music. Keep it on your
> home network or private Tailscale network only. **Never** expose it to the
> public internet, port-forward it, or use Tailscale Funnel for it.

## Quickstart (Windows)

You need: a Windows PC that stays on while you listen, your music files,
Python (free, from [python.org](https://www.python.org/downloads/)), and the
BitChord app on your phone.

### 1. Get this project

1. On the [project page](https://github.com/sabinaya-404/bitchord-local-server), click the green **Code** button → **Download ZIP**.
2. Right-click the ZIP → **Extract All**, and remember where the folder went (e.g. `Documents\bitchord-local-server`).

*(Have Git? `git clone https://github.com/sabinaya-404/bitchord-local-server.git` does the same thing.)*

### 2. Install Python (once)

Run the installer from python.org and **tick "Add python.exe to PATH"** on the
first screen — forgetting this is the most common beginner mistake. Then open a
fresh terminal (search "PowerShell" in the Start menu) and check:

```powershell
python --version
```

You should see something like `Python 3.15.x`.

### 3. Set things up (once)

In the terminal, go into the project folder — type `cd ` then drag the
project folder onto the terminal window and press Enter — then run these
three lines, one at a time:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
Copy-Item config.example.json config.json
```

### 4. Tell the server where your music is

Run `notepad config.json`. You'll see something like this — change the music
folder to **your** folder (use forward slashes `/`, they work fine):

```json
{
  "music_dirs": ["C:/Users/YourName/Music"],
  "host": "127.0.0.1",
  "port": 8765,
  "base_url": "http://127.0.0.1:8765"
}
```

Save with `Ctrl+S` and close Notepad. Don't commit this file anywhere — it's
your local config and is already git-ignored.

### 5. Run the server

Double-click **`start.bat`** in the project folder (or run this in the terminal):

```powershell
.\.venv\Scripts\python.exe -m src.server
```

Success looks like this (your number will differ):

```
Indexed 123 tracks.
Local Music server: http://127.0.0.1:8765
```

**Keep this terminal window open** while you listen. Closing it stops the server.

### 6. Check it works

In your browser on the PC, open <http://127.0.0.1:8765/manifest.json>.
You should see a small block of JSON with `"Local Music"` in it. If you see
that, the server is alive. 🎉

## Listening on your phone

BitChord connects to the address in `base_url`, so your phone must be able to
open that address. Pick one option:

- **Same Wi-Fi (simplest):** in `config.json` set `"host": "0.0.0.0"` and
  `"base_url": "http://YOUR-PC-IP:8765"`, where YOUR-PC-IP is this PC's home
  network address (type `ipconfig` in a terminal; look for the `192.168.…`
  address). Restart the server, open `http://YOUR-PC-IP:8765/manifest.json`
  in your phone's browser to confirm it loads, then add the server in
  BitChord under **Settings → Sources → Add an addon** using that same
  `manifest.json` URL. Home Wi-Fi only — anyone on your network can reach it.
- **Away from home (recommended):** install [Tailscale](https://tailscale.com)
  on the PC and phone, sign in to the same account, then use
  [Tailscale Serve](https://tailscale.com/docs/features/tailscale-serve) to expose
  the server over private HTTPS. Keep `"host": "127.0.0.1"` and set `base_url`
  to *your own* Serve address, e.g. `https://your-pc.your-tailnet.ts.net`.
  This is how the developer uses it.

Then search in BitChord as usual — your tracks show up alongside other sources.

### Make it hands-free (optional)

So you don't have to think about any of this each time:

- **Tailscale stays signed in.** On the PC it runs as a Windows service and
  connects at boot by itself. On Android, leave the Tailscale toggle on
  (enable "connect on start"/always-on if your version offers it) — you only
  sign in once, and the addon URL in BitChord never changes.
- **Server starts with Windows (Windows):** press `Win+R`, type
  `shell:startup`, press Enter. In the folder that opens, create a shortcut
  to this project's `start.bat` (right-click the file → *Show more options* →
  *Create shortcut*, then copy the shortcut into the Startup folder). The
  server window will appear at every login; just leave it open.

After this one-time setup, your routine is: turn on the PC, open BitChord, play.

## Troubleshooting

| Problem | What to do |
|---|---|
| `python` is not recognized | Re-run the Python installer and tick **"Add python.exe to PATH"**, then open a *new* terminal. |
| `Indexed 0 tracks` | Your `music_dirs` path is wrong, or that drive/folder is disconnected. Fix the path in `config.json`, restart. Warnings above it (`Music directory not found…`) tell you which folder is missing. |
| Warnings like `Skipping empty music file …` | Harmless if a few: those files are empty or corrupt (no audio in them) and are skipped so playback isn't interrupted. Re-download/delete them if you want them back. |
| Phone can't connect | Open the `base_url` address **in the phone's browser**. If it doesn't load there, BitChord won't reach it either — check same Wi-Fi/ Tailscale, and that you allowed Python through the Windows Firewall prompt. |
| Search finds nothing in BitChord | Check the server terminal shows `Indexed N tracks` with N > 0, and try a full song title (search matches whole words, e.g. `love me` not `lov`). |
| PowerShell blocks script activation | You don't need activation — the Quickstart uses `.\.venv\Scripts\python.exe` directly, which sidesteps execution policy entirely. |

## Configuration reference

`config.json` (created from `config.example.json`, git-ignored):

| Setting | Default | Meaning |
|---|---|---|
| `music_dirs` | `["~/Music"]` | Folders scanned recursively for music. You can list several. |
| `host` | `127.0.0.1` | Network interface the server listens on. `0.0.0.0` = reachable from your home network. |
| `port` | `8765` | Port the server listens on. |
| `base_url` | `http://127.0.0.1:8765` | Address advertised to BitChord. Must be an address your phone can open. |
| `refresh_interval_minutes` | `0` (off) | If above 0, the library rescans automatically every N minutes (new files appear without restarting). Manual refresh anytime: `POST /refresh`. |

Supported formats: MP3, FLAC, M4A, AAC, OGG, OPUS, WAV, WMA, AIFF, AIF.
Files are streamed as-is (no transcoding); FLAC reports `LOSSLESS`, other
formats report `HIGH`.

## Linux / macOS quickstart

```bash
python3 -m venv .venv
./.venv/bin/python -m pip install -r requirements.txt
cp config.example.json config.json   # then edit music_dirs in your editor
./.venv/bin/python -m src.server
```

## For developers

Run the tests from the project root:

```powershell
.\.venv\Scripts\python.exe -m unittest
```

(On Windows without admin privileges, 6 symlink tests skip themselves.)

Endpoints: `GET /manifest.json`, `GET /search?q=…`, `GET /stream/{id}`,
`GET /artwork/{id}`, `GET|HEAD /audio/{id}` (byte-range support),
`POST /refresh` (rescan library).

Verified manually with BitChord on Android over Tailscale: manifest, search,
stream metadata, and FLAC/MP3 playback including ranged requests.

More detail: [Architecture](docs/ARCHITECTURE.md) ·
[Implementation log](docs/IMPLEMENTATION.md) · [References](docs/REFERENCES.md)

## Security notes

No authentication, by design for private use. Keep access on a trusted
private network (home LAN you control, or Tailscale), never the public
internet. Don't commit `config.json`, IP addresses, music paths, or
credentials.

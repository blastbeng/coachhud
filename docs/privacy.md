# Privacy

CoachHUD has no telemetry, no analytics, no account and no crash reporting. Everything it keeps
stays on your machine, except the request you explicitly make to the provider you configured.

## What leaves your machine, and when

| Destination | What is sent | When |
| --- | --- | --- |
| The selected LLM provider | Your question, the screenshot of the attached window, the context blocks you enabled | Every ask |
| The configured search backend (SearXNG or a keyed engine) | The search query text only — never the screenshot | Only when search is on for that request |
| The provider's speech endpoint, when `delivery.tts_backend = "openai"` | The spoken text of the answer — never the screenshot | Every answer the voice reads, and every sample you audition |
| A Chroma server you configured | Memory text you chose to store, when the Chroma backend is selected | Only with the Chroma backend |
| MCP servers you enabled | The tool name and arguments the model asked for | Only when the tool policy allows the call |

The voice is local with `delivery.tts_backend = "system"` — the operating system's own
speech engine — and only the `openai` engine sends the answer text out; that trade-off is the
one [Voice and speech](tts/index.md) recommends against for privacy.

No other destination is contacted. The app does not phone home, does not check for updates and
does not report a crash. `--doctor --live` contacts a provider or backend only when you ask it to,
and `SKIP` means it contacted nothing.

## What is stored locally

| Data | Windows | Linux |
| --- | --- | --- |
| Configuration | `%APPDATA%\coachhud\config.toml` | `~/.config/coachhud/config.toml` |
| Memory database | `%LOCALAPPDATA%\coachhud\memory.db` | `~/.local/share/coachhud/memory.db` |
| Request and MCP logs (JSONL) | `%LOCALAPPDATA%\coachhud\logs\` | `~/.local/share/coachhud/logs/` |
| History and exports | `%LOCALAPPDATA%\coachhud\` | `~/.local/share/coachhud/` |

- **API keys go to the OS keyring** (Windows Credential Manager, Secret Service on Linux). A
  plaintext key in the local config is possible only if you opt in, and it is warned about.
- **Screenshots are never written to disk** unless you start the app with `--debug-capture`. In
  normal operation a frame exists in memory for the duration of the request.
- **You can mask parts of the frame.** `capture.redaction` paints over rectangles (a chat
  overlay, a webcam, a name tag) before the preview, the change detector and the request see the
  frame, so the masked pixels are all that exist in memory and all the model can receive. Draw
  them with the mouse on the *Capture* page: drag a rectangle over the last frame and it is
  listed and stored as fractions of the window, so it survives a resize. `--doctor` prints how
  many regions are active and how many configured entries were ignored.
- **Memory stores text only**, never images and never raw frames. Content is deduplicated by hash
  and passes through redaction before it is inserted.
- **Logs are redacted at runtime** before a line is written: API-key patterns, e-mail addresses,
  private IPs, internal hostnames and absolute user paths are removed. The answer history gets the
  same pass, because an answer quotes what the screen showed and a HUD, a chat line or a web
  snippet can carry one of those values.

## Redaction

The same redaction runs before memory writes, log writes and every answer appended to the history:
provider key patterns (including a
HuggingFace `HF_TOKEN`, which the model downloader reads from the environment), e-mail addresses,
private IPv4/IPv6 ranges, internal hostnames, absolute home paths (including `/root`) and the value
of any assignment whose name says it is a secret (`api_key=…`, `"auth_token": "…"`). Redaction is a
safety net, not a guarantee that free text you type contains no sensitive detail — do not put
secrets in a question or in a memory entry.

## Memory controls

The **Memory** tab shows the master switch, per-collection toggles, the size indicator, a search
and edit view, delete and delete-all, and JSON export/import. `forget` removes entries; deleting
the database file resets the store. Memory never leaves the machine as stored data: it becomes
prompt text only when it is recalled into a request, and only to the provider you selected.

## Sharing and backups

Configuration, memory exports and history exports are plain files. They can contain questions,
answers and remembered text — redacted, but still your words and your games — so treat them like a
save file: share only what you mean to share.
An exported config never includes a key stored in the keyring; a plaintext key, if you opted in,
is in the file and is your responsibility.

## Third parties

Provider, search backend, Chroma server and MCP servers are services or programs you choose. Their
privacy terms apply to what is sent to them. CoachHUD does not proxy, log or retain a copy of
those requests beyond the redacted local log described above.

## Fair play

Privacy and fair play are linked: the app reads only your own screen and clipboard text you copied
yourself, on explicit request. There is no background monitoring, no packet capture and no game
process inspection. See [Fair play](fair-play.md).

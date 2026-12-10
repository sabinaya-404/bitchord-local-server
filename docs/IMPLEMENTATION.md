# Implementation Log

## Environment and initialization

- Development environment: Windows 11.
- Python version used during development: 3.15.0.
- Virtual environment: `.venv`.
- Git repository initialized.
- Server uses Python's standard-library HTTP server.
- Music metadata extraction uses TinyTag.
- Dependencies are listed in `requirements.txt`.

## Implemented features

- Configurable music directories and local library scanning.
- BitChord manifest endpoint at `/manifest.json`.
- Search endpoint at `/search?q=...`.
- Original audio delivery at `/audio/{id}` without transcoding.
- HTTP byte-range support for audio responses (RFC 9110).
- Stream metadata endpoint at `/stream/{id}`.
- Quality-aware stream metadata (returns actual file quality: LOSSLESS for FLAC, HIGH for other formats).
- Configurable server host, port, and advertised base URL through `config.json`.
- Example configuration provided in `config.example.json`.
- Local configuration excluded from Git.
- Album artwork extraction and caching (`/artwork/{id}` endpoint).
- Bounded in-memory artwork cache (200 entries, FIFO eviction) with generation-based invalidation on refresh.
- Library refresh endpoint (`POST /refresh`) with refresh lock to serialize concurrent scans.
- Atomic track index replacement on refresh (readers never see partial state).
- Filesystem symlink protection: path-boundary checks prevent directory traversal and symlink-based escape from configured music directories.
- Track IDs are deterministic SHA-256 hashes of resolved absolute paths.
- Security headers: `Server` header suppressed; standard response headers preserved.

## Relevant implementation commits

- `5513c68 feat: add configurable music directories`
- `fbd95be feat: add BitChord search endpoint`
- `86349b0 feat: index local music for search`
- `2c5ecee feat: serve original audio files`
- `bb2acd8 feat: support HTTP range requests`
- `8cb732b feat: collect audio stream metadata`
- `4cebf74 feat: add quality-aware streaming metadata`
- `7f20383 feat: make server address configurable`
- `2020737 feat: add album artwork support for BitChord add-on`
- `0762b3e feat: add manual library refresh endpoint`
- `8b9743e feat: add refresh lock to serialize concurrent refresh operations`
- `80d5c6e feat: add filesystem symlink protection and outside-folder prevention`
- `7294ac6 feat: add bounded artwork caching`
- `2b68543 perf: add dictionary index for track lookups`
- `96a236a feat: improve search matching with normalized whole-word tokens`
- `838f707 feat: add explicit search response allowlist`
- `bc5d92c fix: add MIME mappings for supported audio formats`
- `d50821f docs: synchronize maintenance documentation`
- `6138373 style: remove redundant Python comments`
- `2b68543 perf: add dictionary index for track lookups`
- `7294ac6 feat: add bounded artwork caching`

## Manual verification

- Server starts and listens on the configured port.
- `/manifest.json` returns HTTP 200 and the expected manifest.
- `/search?q=a` returns track data from the Android phone.
- `/stream/082929907b57a457` returns FLAC stream metadata with LOSSLESS quality.
- `/audio/082929907b57a457` delivers playable FLAC audio in the phone's browser.
- Tailscale Serve provides HTTPS access to the local Python server.
- BitChord Android search and playback have been successfully tested using the configured add-on.

These are manual checks, not automated test results.

## Maintenance audit follow-up

### Phase 3: Python and dependency compatibility verification (COMPLETED)

- **Python 3.15.0**: Verified working with the project. The server starts correctly, all imports succeed, and the full test suite passes.
- **TinyTag 2.3.2**: Latest version as of verification. Compatible with Python 3.15.0. No breaking changes or deprecation warnings observed during test runs.

### Phase 4: CI implementation (COMPLETED)

- Added GitHub Actions workflow (`.github/workflows/ci.yml`) that runs the unittest suite on Ubuntu latest with Python 3.15.
- Workflow triggers on push and pull requests to master branch.
- Installs dependencies from `requirements.txt` and runs `python -m unittest`.

## Current limitations

- Stream metadata returns the file's actual quality (LOSSLESS for FLAC, HIGH for everything else) regardless of requested quality; other requested qualities no longer return 404.
- Search quality and Atmos parameters have not been verified against the actual client.
- Client-side seeking behavior has not been fully verified.
- Wider audio-format compatibility has not been fully verified.
- The server has no user authentication and is intended for private access.
- Symlink protection tests are skipped on Windows without admin privileges.

## Next steps

1. Verify seeking and HTTP Range behavior through the actual BitChord client.
2. Add automated tests for configuration handling (route and range-request tests already exist).
3. Test broader audio-format compatibility.
4. Review compatibility and security before considering wider deployment.

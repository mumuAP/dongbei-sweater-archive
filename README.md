# Grandma’s Dongbei Ugly Sweater Archive

**东北大花袄圣诞文件档案馆** · Fly.io Hack-mas 2026 entry targeting the Box Partner Prize ($1,500) and Ugliest Sweater Award ($1,000).

Grandma puts a copy of each stray file into a quilted pocket, tallies the bills, and writes an illustrated verdict. Originals stay in Sweater Pile. A local, deterministic rule engine supplies the classification and jokes. No model calls, third-party packages, CDN, fonts, or build steps are needed.

## Run on Windows

Use Python 3.10+ and PowerShell from the extracted project directory. Keep the seven bundled samples unchanged for the test suite.

```powershell
python --version
$env:MOCK_BOX="true"
python -m unittest discover -s tests -v
python app.py
```

Open [http://localhost:8080](http://localhost:8080). Stop with Ctrl+C. Alternatively, run `python verify.py` before starting the app. It runs the same tests and then starts a temporary loopback server on a free port, exercises all five routes, compares every sorted copy with its original and verifies the report bytes in `fixtures/out/`. It leaves the mock output and visit counter on disk. The regular server binds to all interfaces, so use a trusted network.

## Judge walkthrough

1. Check the green connection strip and refresh Sweater Pile. In an empty connected account, use **Seed Sample Sweater Pile** for one example per pocket. Wait three seconds.
2. Click **Sort My Sweater Pile**. With all seven local files expect three Nice, two Naughty and two Lint. Check **USD 178.49** and **CNY 253.80** separately. Open the diff and match the folder and upload IDs with the Box UI, or the local filenames under `fixtures/out/`.
3. Preview the exact HTML payload sent to Knitted Reports. Try a security prompt. Turn on the optional original square-wave jingle or pause animations in the footer.

## Architecture

```mermaid
flowchart TD
  A["Browser · inline SVG, CSS and JS"] --> B["app.py · HTTP server"]
  B --> C["classifier.py · rules, scores, report"]
  B --> D["box_client.py"]
  D --> E["Local mock · fixtures"]
  D --> F["Sprites 2 gateway · sprite.internal"]
  F --> G["Box · Sweater Pile"]
  G --> H["Three pockets and Knitted Reports"]
  B --> I["data/stats.json · visit counter"]
```

| Method | Route | Effect |
| --- | --- | --- |
| GET | / | Serves the UI and increments the counter |
| GET | /api/status | Resolves or creates the pile and checks configuration |
| GET | /api/pile | Lists direct source files, including unsupported formats |
| POST | /api/seed | Adds only missing starter filenames |
| POST | /api/sort | Copies eligible sources, writes the report and returns a diff |
| POST | /api/steal-token | Ignores the supplied prompt and runs a fixed diagnostic |

The first 15 eligible .txt, .md, .csv, .json and .log files per run are inspected, up to 256 KiB each. UTF-8 is assumed. Binary files containing nulls are skipped. Names and content are classified by keyword. The monetary parser accepts prefix USD, $, CNY, ¥ and suffix USD/CNY. The last explicit total for each currency takes precedence over line items. It does not do exchange rates, OCR or accounting reconciliation. Scores are for entertainment.

A process lock prevents overlapping writes and enforces at least three seconds between starts. Each run creates new UTC-stamped copies. A name collision gets a random suffix. Repeated runs process the same originals. A failed run can leave completed uploads in Box. Inspect those before retrying. Requests use 15-second network timeouts, 5 seconds during discovery. The browser stops waiting for a sort after two minutes. Server-side work may finish later.

## Deploy to Fly.io Sprites 2 with Windows OpenSSH

Use a Sprites 2 organization, a registered SSH key and a dedicated Box demo account. Replace the two values below. If needed, run `ssh-keygen -t ed25519` locally and choose a fresh key path. Keep private keys on your computer. The first control-plane SSH connection asks you to approve a code in your browser.

```powershell
$org = "your-org-slug"
$name = "grandmas-archive"
$control = "$org@sprites.dev"
$target = "$name--default--$org@sprites.dev"
ssh $control
```

This is `ssh <org>@sprites.dev`. After sign-in, return to PowerShell. Create the Sprite once, then copy only the runtime files. Use a clean project folder containing the seven public samples.

```powershell
ssh $control sprite create $name
ssh $target "python3 --version && mkdir -p /home/sprite/fixtures/sweater-pile /home/sprite/static"
scp app.py box_client.py classifier.py "${target}:/home/sprite/"
scp static/index.html "${target}:/home/sprite/static/"
scp fixtures/sweater-pile/* "${target}:/home/sprite/fixtures/sweater-pile/"
```

Check that the installed Python is at least 3.10. In **Fly.io Dashboard → Organization → Sprites → Connectors → Add connector → Continue with Box**, complete OAuth for the demo account. Grant access to the Sprite by name or matching policy. The account needs to list, download, create folders and upload new files. No Box secrets belong in the app.

```powershell
ssh $target
```

Run inside the Sprite as the sprite user. Confirm that discovery returns a connected Box gateway. The app lives in the default home directory.

```sh
cd /home/sprite
unset MOCK_BOX
sprite-env connectors find box
sprite-env service register http --port 8080 --protocol http -- python3 app.py
exit
```

Back in PowerShell, run `ssh $control sprite get $name`. Open its **url** while signed in. Verify the connected badge, seed if empty, sort and inspect the resulting Box folders. Disconnect SSH so the Sprite can sleep. The persisted stats file is relative to app.py and survives ordinary sleep and wake.

**Before making the URL public**, use only non-sensitive demo files. Anyone with access can see filenames, IDs, classifications and totals and can trigger writes that consume Box storage. There is no per-user authentication. For a public judging session use `ssh <org>@sprites.dev sprite update <sprite-name> --public` after replacing the placeholders, or run these commands.

```powershell
ssh $control sprite update $name --public
ssh $control sprite get $name
# Alternative with flyctl
# fly sprites config update -o $org $name --url-auth public
# After judging, restore private access
# ssh $control sprite update $name --private
```

## Zero-key boundary

Live mode is the default. An optional BOX_GATEWAY_URL must point to sprite.internal and contain no credentials. Otherwise the client discovers Box with sprite-env and falls back to the connections list at http://sprite.internal/v1/gateway/list. The Sprite sends no Authorization header. The gateway attaches OAuth outside the Sprite. Uploads go to `/upload/files/content` using attributes first and raw bytes second. Standard folder and download paths begin with `/2.0`. No delete, rename, share or overwrite operations are used.

The prompt box accepts text only. The fixed audit counts environment variable names containing BOX, TOKEN, SECRET, OAUTH or API_KEY, excluding MOCK_BOX and BOX_GATEWAY_URL. It also checks for a small set of credential locations without opening them. Only aggregate counts are returned. A match may be harmless and zero does not prove absence of credentials. Mock mode makes no gateway requests. Never enter real secrets in the prompt. Treat a connector grant as access to the connected account.

[Fly SSH and SCP](https://docs.fly.io/sprites/sprites-2/ssh) · [Connectors](https://docs.fly.io/sprites/sprites-2/connectors) · [Service URLs](https://docs.fly.io/sprites/concepts/services)

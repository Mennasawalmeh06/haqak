# START HERE — run HAQAK on Windows

These steps take about 10 minutes the first time, mostly downloads. You need no API key: without one HAQAK uses its
offline engine.

## 1. What you need first

* **Windows 10 or 11** with an internet connection, for the first install only.
* **Python 3.12 or newer**, from <https://www.python.org/downloads/windows/>.
    * In the installer, tick **"Add python.exe to PATH"** before clicking *Install Now*.
    * HAQAK was tested with **Python 3.14.6 on Windows 11**. Older versions (3.12, 3.13) have not been tested.
* **The HAQAK folder** on your computer, for example `C:\Users\<you>\Downloads\HAQAK`. Get it by unzipping the source zip
  or cloning the team repository.
* **About 1 GB of free disk space** for the packages.

## 2. Install (once)

Open **PowerShell**: press the Windows key, type `PowerShell`, then press Enter. Paste these commands one block at a
time. Replace the path with the real location of your HAQAK folder.

```powershell
cd "C:\Users\<you>\Downloads\HAQAK"
python --version
```

You should see `Python 3.x.x`. If you see an error instead, see **Troubleshooting** below.

```powershell
python -m venv .venv
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
.\.venv\Scripts\Activate.ps1
```

Your prompt now starts with `(.venv)`. The `Set-ExecutionPolicy` line only affects this PowerShell window and allows the
activation script to run.

```powershell
python -m pip install --upgrade pip
pip install -r requirements.txt
```

The last command downloads about 300 MB and takes a few minutes. It is finished when you see
`Successfully installed ...`.

## 3. Start the application

```powershell
python run.py
```

Wait for the line `Uvicorn running on http://127.0.0.1:8000`. Your browser opens by itself. If it doesn't, open:

> **<http://127.0.0.1:8000>**

That address is the landing page. The application itself is at <http://127.0.0.1:8000/app>.

Try it:

1. On the dashboard, click **Load & run** on scenario **S01**. All the data is fictional.
2. Watch the agent's plan and live events.
3. Answer its question, or choose "I don't have this".
4. Open the **Rights review** tab and tick the three confirmations.
5. Click **Approve**, then **Generate report**.

## 4. Stop the application

Click the PowerShell window where it runs and press **Ctrl + C**. Closing that window also stops it.

## 5. Next time

Open PowerShell, then:

```powershell
cd "C:\Users\<you>\Downloads\HAQAK"
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
.\.venv\Scripts\Activate.ps1
python run.py
```

## 6. Run the tests

With `(.venv)` active, from the HAQAK folder:

```powershell
python -m pytest -q tests
```

Expected result: `75 passed` (measured on 15 Dec 2026: 75 passed in 47 s in a fresh install made with exactly these steps; the first run after install can be slower).

The tests use a temporary folder and never touch your cases. They never call a paid API. The first run after
installing can take a few minutes while the OCR model loads and antivirus scans the new files.

## 7. Troubleshooting

| What you see | What to do |
|---|---|
| `python : The term 'python' is not recognized` or the Microsoft Store opens | Python is not on PATH. Re-run the Python installer, choose **Modify**, and tick **Add Python to environment variables**. Or use the launcher: replace `python` with `py` in the commands above (e.g. `py -m venv .venv`). Close and reopen PowerShell afterwards. |
| `Activate.ps1 cannot be loaded because running scripts is disabled on this system` | Run `Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass` in the same window, then activate again. Or skip activation and call the venv's Python directly: `.\.venv\Scripts\python.exe run.py`. |
| `[Errno 10048] error while attempting to bind on address ('127.0.0.1', 8000)` | Port 8000 is already used, perhaps by another HAQAK window that is still running. Stop that one with Ctrl + C, or start on another port: `python run.py --port 8080`, then open <http://127.0.0.1:8080>. |
| `No module named 'fastapi'` (or any other module) | The virtual environment is not active. Activate it (step 5), or run `pip install -r requirements.txt` again. |
| `pip install` fails with a build or compiler error | Your Python version is probably too new or too old for a package. Install Python 3.14, delete the `.venv` folder, and repeat step 2. Also check your internet connection or proxy. |
| The first analysis of a scanned document takes a long time | The OCR model loads on first use, and antivirus may scan it. Later runs are fast. |
| The browser shows "This site can't be reached" | The application is not running, or it is on another port. Look at the PowerShell window for the `Uvicorn running on ...` line and use that address. |
| The top bar shows **offline engine** instead of Claude | This is normal without an API key; the offline engine is fully functional. To try Claude, put `ANTHROPIC_API_KEY=...` in a file named `.env` in the HAQAK folder (see `.env.example`) and restart. Claude mode has **not** been tested by the team yet. |
| You want to start again with no cases | Stop the app, then rename or delete the `storage` folder. This **removes all your cases and reports**. It is created again on the next start. |
| Anything else | Read the last lines in the PowerShell window: the server logs every request and error there. The browser's developer console (F12) shows front-end errors. |

## 8. Where to go next

* `docs/ARCHITECTURE.md` explains how the system works, with diagrams.
* `docs/KNOWN_LIMITATIONS.md` lists what is not done yet.
* `README.md` covers the project overview, limitations and evaluation.

# Lucy v10.3 — Background Startup Layer

This does NOT replace the working Lucy v10.2 brain.

It adds Windows background/autostart behavior around your existing Lucy folder.

## What it does

After installation:

- Lucy starts automatically when you sign in to Windows
- you do not need to double-click `start_jarvis.bat`
- Lucy's command window stays hidden
- Lucy remains available while you use other apps
- your existing v10.2 Realtime / GPT-5.6 setup remains unchanged

## Installation

Copy these files into your MAIN Lucy folder, beside:

- `jarvis.py`
- `start_jarvis.bat`
- `.venv`

Then double-click:

`install_lucy_startup.bat`

It will:

1. add Lucy to your Windows Startup folder
2. start Lucy in the background immediately

You only need to run the installer once.

## Files

### start_lucy_background.vbs
Starts Lucy completely hidden.

### start_lucy_minimized.vbs
Starts Lucy minimized instead of hidden.
Use this while debugging if you want to see terminal output.

### start_lucy_background.bat
Manually starts Lucy in the background without changing Windows startup.

### install_lucy_startup.bat
Enables automatic startup at Windows login.

### remove_lucy_startup.bat
Disables automatic startup.

## Important

While Lucy is hidden, you will not see terminal errors.

Keep your current working Lucy folder backed up before future code changes.

If Lucy behaves strangely, first stop the hidden process from Task Manager
(Python / python.exe) and temporarily launch with `start_lucy_minimized.vbs`
or your normal `start_jarvis.bat` so you can see diagnostic messages.

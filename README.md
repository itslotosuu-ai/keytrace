# KeyTrace

A small Windows keyboard diagnostic tool for checking whether Windows sees press and release events for the left and right Shift, Ctrl, and Alt keys.

## Requirements

- Windows 10 or Windows 11
- Python 3.10+ (64-bit recommended)
- No third-party Python packages

## Run

1. Install Python from https://www.python.org/downloads/ if it is not installed.
2. Save or clone this repository.
3. Open Command Prompt in the project folder.
4. Run:

```powershell
python keytrace.py
```

## How to test

1. Start monitoring.
2. Press and release each of the six modifier keys once. Confirm the log shows a DOWN followed by an UP.
3. Keep KeyTrace open while reproducing the issue in a game.
4. When the problem occurs, return to KeyTrace and press/release the affected keys.
5. Export the CSV log and compare which events appeared.

## Interpreting results

- DOWN: Windows reported that the key is pressed.
- UP: Windows reported that the key is released.
- LONG HOLD: the key has appeared continuously pressed for at least three seconds. This is only a reminder; it is not proof of a stuck key.
- If DOWN appears but UP does not, Windows' reported key state remained pressed during the observation. This alone cannot identify whether the cause is the keyboard, USB path, driver, or software.
- If neither event appears, Windows did not report that key state to this polling tool during the test.

## Limitations

KeyTrace polls the Windows asynchronous key state. It does not read raw electrical signals from the keyboard and cannot conclusively identify a hardware fault. For comparison, test the keyboard on another computer and test another keyboard on the affected computer.

KeyTrace does not send keystrokes, change system settings, or run in the background after the window is closed.

# ram-tracker

A small window that shows what takes up your RAM, with one button to free it.

![The window, with RAM over time on the left and every app on the right](docs/screenshot.png)

(The numbers in the picture are made up.)

- **See it:** RAM over the last 10 minutes, with a coloured layer for each big app, and a list of every app.
- **Free it:** one button closes the background apps you ticked, and trims the idle ones.
- **Light:** about 1% of one CPU core or less, and 20 MB of RAM.
- **No other packages.** Only Python 3.11 or newer, with tkinter, which the normal installer includes.

For Windows 10 and 11. It looks like [training-tracker](https://github.com/Anshuman-Singh-14/training-tracker).

## Use it

1. Install [Python](https://www.python.org/downloads/) if you don't have it.
2. Download **ram-tracker.zip** from the
   [latest release](https://github.com/Anshuman-Singh-14/ram-tracker/releases/latest) and extract it.
3. Double-click **ram-tracker.pyw**.

Starting it again brings the open window to the front.

## What the button does

- **Closes the ticked apps**, if they have no window open and aren't busy. An app closed this way can't
  save anything first, except Steam, which is asked to stop. At first, Steam, WhatsApp, Ollama, Discord,
  Spotify, Teams and Epic Games are ticked. The line under the total says what it would close now.
- **Trims idle apps.** They keep running, but can be slow for a moment when you use them again. They also
  take some of the RAM back, and the window shows how much is left of what you gained.

It never closes an app with a window open, Windows itself, or the apps in `NEVER_CLOSE` in `ram.py`.

## What the grey rows are

| Row | Meaning |
|---|---|
| Shared files and graphics | Program files that several apps use, and RAM used by the graphics chip |
| Windows kernel and drivers | The core of Windows |
| Compressed memory | What Windows squeezed because apps weren't using it |
| Windows | The other parts of Windows that run in the background |

File cache isn't counted, because Windows gives it back at once when an app needs it.

`python ram.py` prints the same list as text.

## Licence

MIT

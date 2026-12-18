# Transcriber

Transcriber turns audio and video recordings into timestamped text using the
Whisper large-v3 speech-recognition model. Processing happens on your computer:
recordings are not sent to a transcription service.

It has two ways to work:

- A local web app for uploading, reviewing, editing, and downloading transcripts.
- A command-line tool that writes transcript files next to your recording.

For a step-by-step visual walkthrough, see the [setup and usage guide](guide.html).

## What you need

- Windows, macOS, or Linux.
- Python 3.10 or newer. The project uses Python 3.10 syntax; it has been run
  with Python 3.14.3.
- An internet connection for installing Python packages and downloading the
  model. After setup, transcription itself can run offline.
- Several gigabytes of free disk space. The large-v3 model download is about
  3 GB. CPU transcription can take a while; speed depends on your computer.

The app runs the model on the CPU using int8. No GPU is required.

## 1. Clone the project

Install Python from [python.org](https://www.python.org/downloads/) if needed.
On Windows, enable the option to add Python to PATH during installation.

Open PowerShell (Windows) or a terminal (macOS/Linux), then run:

```shell
git clone https://github.com/jpashami/transcriber.git
cd transcriber
```

## 2. Create an environment and install dependencies

Using a virtual environment keeps this app's Python packages separate from
other projects. Run these commands from the cloned `transcriber` folder.

### Windows (PowerShell)

```powershell
py -3 -m venv venv
.\venv\Scripts\python.exe -m pip install --upgrade pip
.\venv\Scripts\python.exe -m pip install faster-whisper imageio-ffmpeg
```

If `py -3` selects Python older than 3.10, install a newer Python and use its
version explicitly, for example `py -3.14 -m venv venv`.

### macOS or Linux

```shell
python3 -m venv venv
source venv/bin/activate
python -m pip install --upgrade pip
python -m pip install faster-whisper imageio-ffmpeg
```

## 3. Download the speech model

The model is not included in this GitHub repository because it is several
gigabytes. Download it once into a folder named `model` at the project root.
The model repository is
[`Systran/faster-whisper-large-v3`](https://huggingface.co/Systran/faster-whisper-large-v3).

### Windows (PowerShell)

```powershell
.\venv\Scripts\python.exe -c "from huggingface_hub import snapshot_download; snapshot_download(repo_id='Systran/faster-whisper-large-v3', local_dir='model')"
```

### macOS or Linux

With the virtual environment activated:

```shell
python -c "from huggingface_hub import snapshot_download; snapshot_download(repo_id='Systran/faster-whisper-large-v3', local_dir='model')"
```

Wait for the download to finish. The app expects `model/model.bin` and the
other model files in that same folder. If a download is interrupted, run the
same command again to complete it.

## 4. Start transcribing

### Visual app

On Windows, double-click `Open Transcriber.cmd`.

On macOS or Linux, run this from the project folder:

```shell
python app.py
```

The app opens in your browser at <http://127.0.0.1:8765>. If it does not open
automatically, enter that address yourself. Keep the terminal or black command
window open while using the app; closing it stops the local server.

Drop or select a recording, choose a language or leave it on automatic
detection, and start transcription. You can listen to the result, edit
transcript lines, and copy or download the text. The optional English
translation is approximate and may contain errors.

The app saves uploaded recordings, transcript data, and playable audio in
`library/` on this computer. Delete recordings from the app when you no longer
need them. The app listens only on this computer (`127.0.0.1`); other devices
cannot connect to it.

### Command line

On Windows, use `transcribe.cmd`. For example:

```powershell
.\transcribe.cmd "C:\Users\you\Downloads\meeting.mp4"
.\transcribe.cmd "C:\Users\you\Downloads\voice.ogg" --lang fa
.\transcribe.cmd "C:\Users\you\Downloads\voice.ogg" --lang fa --english --words "Names, technical terms"
```

On macOS or Linux, activate the virtual environment and run:

```shell
python transcribe.py "/path/to/meeting.mp4"
python transcribe.py "/path/to/voice.ogg" --lang fa
python transcribe.py "/path/to/voice.ogg" --lang fa --english --words "Names, technical terms"
```

Options:

- `--lang CODE`: set the recording language, such as `fa`, `en`, `ar`, or `fr`.
  Leave it out to let the model detect the language.
- `--english`: also create an approximate English translation when the
  recording is not already in English.
- `--words "..."`: provide names or terms that may help recognition.

The command-line tool supports common audio and video files, including OGG,
MP3, M4A, WAV, and MP4. It writes timestamped text files next to the input:
`recording.<language>.txt` and, when requested, `recording.en.txt`.
Uncertain lines are marked `[unclear]`.

## Tests

The tests use a stub in place of the speech model, so they do not require a
model download or transcribe real audio.

Windows:

```powershell
.\venv\Scripts\python.exe -m unittest tests.test_app
```

macOS or Linux (with the environment activated):

```shell
python -m unittest tests.test_app
```

## Files and privacy

- `app.py`, `transcribe.py`, `ui/`, and the command files are the application.
- `library/` contains recordings and transcripts created by the visual app.
- `model/` contains the downloaded speech model.
- `venv/` contains installed Python packages.

The `library/`, `model/`, and `venv/` folders are ignored by Git and are not
included when you clone the repository. Keep recordings and transcripts
private, and do not commit them. The model is downloaded from Hugging Face;
review its model card and license before using or redistributing it.

## Troubleshooting

- **`Speech model not found`**: complete the model download and confirm
  `model/model.bin` exists inside the cloned project folder.
- **`ModuleNotFoundError`**: install the dependencies in the virtual
  environment by repeating step 2. On Windows, use the commands with
  `.\venv\Scripts\python.exe`.
- **A recording cannot be read**: check that the file plays normally and that
  it is a supported audio or video format. Paths containing spaces must be
  enclosed in quotes.
- **The app page does not load**: make sure the app's terminal window is still
  open, then try <http://127.0.0.1:8765> in your browser.

## License

The application source code in this repository is licensed under the
[MIT License](LICENSE). The separately downloaded model is not included here
and has its own upstream licensing information:

- The [Systran faster-whisper-large-v3 model card](https://huggingface.co/Systran/faster-whisper-large-v3)
  marks its converted checkpoint as MIT and says it was converted from the
  original OpenAI Whisper large-v3 model.
- The [original OpenAI Whisper large-v3 model card](https://huggingface.co/openai/whisper-large-v3)
  marks that model as Apache-2.0. The [OpenAI Whisper software license](https://github.com/openai/whisper/blob/main/LICENSE)
  is MIT.

These are separate assets and licenses; this repository's `LICENSE` applies
to its application source, not the downloaded model weights. Review the
upstream model information and license terms for the model version you use,
especially before redistributing model files.

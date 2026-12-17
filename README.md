# Transcriber

Turns recordings into timed text on this computer. Nothing is uploaded.

- **App:** double-click `Open Transcriber.cmd`. Keep the black window open; close it to stop.
- **Command:** `transcribe.cmd "C:\path\recording.ogg" --lang fa --english --words "names, terms"`
- **Tests:** `venv\Scripts\python -m unittest tests.test_app`

`library/` holds private recordings and transcripts. `model/` and `venv/` are large downloads. Never commit these three.

This project is licensed under the [MIT License](LICENSE).

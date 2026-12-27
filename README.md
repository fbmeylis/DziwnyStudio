# Dziwny Studio

Makes Polish Shorts for the channel [Dziwny Jest świat](https://www.youtube.com/@dziwnyjestswiat) from ready ideas and publishes them through Buffer. The same code runs on a Mac and as an Android app.

- `studio/`: the studio itself (Python, Pillow, FFmpeg)
- `android/`: the Android app around it. Download the newest APK under [Releases](https://github.com/fbmeylis/DziwnyStudio/releases/latest)
- `ideas/feed.json`: the ideas that the studio offers. New ones are added with `ideas/add.py`
- `tests/`: uses the app on a virtual phone, with stand-ins for ElevenLabs, Pixabay and Buffer

There are no keys in this repository. Everybody enters their own in the app's settings, and releases are signed with a private key. The app contains FFmpeg and x264, which are under the GPL.

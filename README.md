# Dziwny Studio

Makes Polish Shorts for the channel [Dziwny Jest świat](https://www.youtube.com/@dziwnyjestswiat) from ready ideas and publishes them through Buffer. The same code runs on a Mac and as an Android app.

- `studio/`: the studio itself (Python, Pillow, FFmpeg)
- `android/`: the Android app around it. Every push is built and tested, and the unsigned APK lands on the branch `unsigned`
- `ideas/feed.json`: the ideas that the studio offers. New ones are added with `ideas/add.py`
- `tests/`: uses the app on a virtual phone, with stand-ins for ElevenLabs, Pixabay and Buffer

There are no keys in this repository. Everybody enters their own in the app's settings, and the finished APK is signed with a private key that is not here. The app contains FFmpeg and x264, which are under the GPL.

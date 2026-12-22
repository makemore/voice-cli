"""voice-cli: make voices, and make speech for video with a timeline of where each sentence falls.

    from voice_cli import Client, Speaker, narrate, write_wav

    speaker = Speaker(Client())                      # VOICE_KEY from the environment
    pcm, timeline = narrate(speaker, "Hello. This is the film.", voice="flisk-narrator")
    write_wav("narration.wav", pcm, speaker.rate)
    timeline["sentences"][0]                         # {"index": 1, "text": "Hello.", "start": 0.0, "end": 0.61, ...}
"""

from .build import Speaker, narrate, read_clips, subtitles, write_wav
from .client import Client, VoiceError

__all__ = ["Client", "Speaker", "VoiceError", "narrate", "read_clips", "subtitles", "write_wav"]
__version__ = "0.1.0"

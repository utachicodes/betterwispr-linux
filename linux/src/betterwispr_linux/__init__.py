"""BetterWispr for Linux: local dictation with offline Whisper.

The deterministic text core (cleaner, numbers, commands, vocabulary, localized numbers,
pipeline) is ported from upstream's BetterWisprCore. Platform
services (recorder, providers, clipboard/paste, daemon) are Linux-native
implementations behind the same contracts. See docs/linux-port.md.
"""

__version__ = "0.1.0"

import { createFileRoute } from "@tanstack/react-router";
import { pageHead } from "@/lib/seo";

export const Route = createFileRoute("/privacy")({
  head: () =>
    pageHead(
      "Privacy | BetterWispr for Linux",
      "How BetterWispr for Linux handles speech, local transcripts, model downloads and website visits.",
      "/privacy",
    ),
  component: () => (
    <article className="legal-page">
      <p className="eyebrow">Your data</p>
      <h1>Privacy</h1>
      <p>
        BetterWispr for Linux transcribes with on-device models by default.
        It has no account and never falls back to cloud transcription. Audio
        or text leaves your machine only through an endpoint you select.
      </p>
      <h2>Speech and model downloads</h2>
      <p>
        Microphone audio is processed by your selected local speech engine.
        Models download only when you run the explicit download command
        (<code>betterwispr-linux download-model</code>); loading an installed
        model never touches the network. The optional faster-whisper engine
        loads cached models only, under the same rule.
      </p>
      <p>
        You can select an OpenAI-compatible API endpoint in settings. That
        provider then receives your recordings for transcription, under its
        own privacy practices, and only because you selected it. The API key
        is read from the environment variable named in settings; it is never
        stored in the settings file, and never sent anywhere but your chosen
        endpoint.
      </p>
      <h2>History and recordings</h2>
      <p>
        Settings and vocabulary live in your XDG config directory; optional
        dictation history is one JSONL file in your XDG data directory (mode
        0600), holding both the raw and the corrected text. History is on by
        default and can be turned off or cleared at any time
        (<code>betterwispr-linux history --clear</code>). This local data is
        not encrypted by the app.
      </p>
      <p>
        Temporary dictation recordings are written to a private folder
        (mode 0700) and removed after completion, failure or cancellation. A
        crash can interrupt that cleanup; failed recordings are not kept for
        retry on Linux.
      </p>
      <h2>Clipboard, paste and permissions</h2>
      <p>
        Delivery is clipboard-first: the text is copied so nothing is lost,
        and synthetic Ctrl+V is sent only where your session supports it
        (X11, or the tools your compositor allows). On most Wayland sessions
        nothing is typed for you; you paste yourself. The destination app
        handles the inserted text under its own privacy practices.
        Microphone access is provided by your sound server. The optional
        evdev hold-to-talk mode reads one key from /dev/input and needs the
        input group, which can read all keystrokes; it is off by default.
      </p>
      <h2>This website</h2>
      <p>
        The website does not request microphone access or upload speech.
        Hosting providers process network requests to serve the site.
        Following an install or source link takes you to GitHub and its
        privacy practices.
      </p>
      <h2>About this fork</h2>
      <p>
        BetterWispr for Linux is a fork of the upstream open-source
        BetterWispr project by Kartik Labhshetwar and contributors. Questions
        about the Linux build belong on the fork’s GitHub issues; the
        upstream author can be reached at{" "}
        <a href="https://x.com/code_kartik">Kartik Labhshetwar</a>.
      </p>
    </article>
  ),
});

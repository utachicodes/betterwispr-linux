import { ArrowRightIcon, CheckIcon, CoffeeIcon } from "@phosphor-icons/react";
import { Link, createFileRoute } from "@tanstack/react-router";
import { useEffect, useRef } from "react";
import DownloadCTA, { ClosingCTA } from "@/components/download-cta";
import { BUY_ME_A_COFFEE_URL, LINUX_README_URL } from "@/lib/links";
import { pageHead } from "@/lib/seo";

export const Route = createFileRoute("/")({
  component: HomeComponent,
  head: () =>
    pageHead(
      "BetterWispr for Linux: local dictation",
      "Press a shortcut, speak, and BetterWispr for Linux delivers clean text clipboard-first, pasted into the app you were typing in where your session allows it. On-device whisper.cpp speech models, the same cleanup and vocabulary rules as upstream. Free and open source, with no account required.",
      "/",
    ),
});

const FAQS = [
  [
    "Is BetterWispr for Linux free?",
    "Yes. It is free and open source under Apache 2.0, with no dictation subscription, account or API key requirement. Model files use storage on your machine.",
  ],
  [
    "What does it need?",
    "Python 3.9 or newer, one audio recorder (parecord, pw-record, arecord or ffmpeg), a clipboard tool (wl-copy, xclip or xsel), and a speech engine: whisper.cpp plus a model you download once, or the optional faster-whisper package. `betterwispr-linux doctor` checks all of this and says what to install.",
  ],
  [
    "How do I dictate?",
    "Bind a desktop shortcut to `betterwispr-linux toggle` in your desktop settings (GNOME, KDE, Sway, Hyprland all work). Press it once, speak, press it again. The daemon transcribes on-device, cleans the text, and delivers it started from where you were typing. No daemon running yet? `toggle` starts one for you.",
  ],
  [
    "Does it paste into my app?",
    "The text always lands on your clipboard first, so nothing is lost. Synthetic Ctrl+V is sent only where your session allows it: X11, wlroots compositors, or ydotool with /dev/uinput access. On GNOME/KDE Wayland the compositor does not allow apps to send keystrokes, so delivery is clipboard-only there and you press Ctrl+V yourself. Focus is never stolen, and on X11 the active window is re-checked before any paste.",
  ],
  [
    "Does it work without internet?",
    "Yes, once a local model is installed. Models download only through the explicit `download-model` command, and loading an installed model never touches the network. An OpenAI-compatible API endpoint is available if you select it in settings, with the key read from an environment variable; it is never used as a fallback.",
  ],
  [
    "Does it rewrite everything I say?",
    "Only as much as you choose. The default Light cleanup removes English filler words, repeats and false starts, and resolves corrections that repeat a word. Choose None to keep every word but the trim. Voice commands (comma, new line, scratch that), spoken numbers as digits and your vocabulary replacements then apply, in that fixed order. History keeps the raw transcript next to the final text.",
  ],
  [
    "Is my voice uploaded?",
    "Not by default. The default engine is whisper.cpp running on your machine. Recordings are temporary files, deleted after each dictation. Only if you set the API engine do recordings go to your chosen endpoint, and its key is read from the environment, never stored in settings.",
  ],
  [
    "What is not there yet?",
    "This is an alpha build. The text core is ported from upstream and covered by tests and Ubuntu CI, but recording from a real microphone on Linux hardware is not verified yet. There is no graphical app yet: it is a daemon, a CLI and a shortcut. Meetings, calendar and formatting modes are not ported.",
  ],
];

const FEATURES: Array<[string, string]> = [
  [
    "On-device by default",
    "whisper.cpp transcribes on your machine with a local ggml model. The optional faster-whisper engine loads cached models only. Nothing downloads except through the explicit download command, and there is no cloud fallback.",
  ],
  [
    "Cleanup that respects your words",
    "Light cleanup drops English fillers, stutters and false starts, and resolves self-corrections that repeat a word. None keeps every word but the trim. The raw transcript always stays next to the final text in history.",
  ],
  [
    "Voice commands and numbers",
    "Say comma, question mark or new paragraph as you talk. Say scratch that to delete the last sentence. Spoken numbers become digits in the same pass, from small counts to lakh and crore amounts.",
  ],
  [
    "Your words, your spelling",
    "Vocabulary entries fix mishearings once and for all, including entries taught as spoken commands, so a misheard word becomes punctuation before commands run. Entries live in one JSON file you own.",
  ],
  [
    "Clipboard-first, focus respected",
    "Text reaches your clipboard first, then a synthetic Ctrl+V only where your session supports it. If the focused window changed, or paste is not allowed, the clipboard copy is your recovery. Focus is never stolen.",
  ],
  [
    "History you control",
    "Dictations are saved locally as raw and final text in one file with strict permissions. Turn history off in settings, or clear it with one command. Nothing here is uploaded.",
  ],
];

function HomeComponent() {
  return (
    <>
      <section
        className="home-hero relative isolate overflow-hidden bg-[#00159d] text-white"
        aria-labelledby="hero-title"
      >
        <div className="page-shell relative z-10 pt-10 pb-10 text-center sm:pt-14 sm:pb-14 lg:flex lg:min-h-[640px] lg:items-center lg:py-20 lg:text-left">
          <div className="mx-auto max-w-xl lg:mx-0 lg:w-1/2">
            <p className="eyebrow text-white/75">
              Open source dictation for Linux
            </p>
            <h1
              id="hero-title"
              className="mt-5 text-[clamp(2.125rem,10vw,3.5rem)] leading-[1.08] tracking-tight lg:mt-6 lg:text-6xl xl:text-7xl"
            >
              Speak it messy.
              <br />
              Send it clean.
            </h1>
            <p className="mx-auto mt-5 max-w-md text-base leading-relaxed text-white/85 sm:text-lg lg:mx-0 lg:mt-6">
              Press your shortcut, talk, press it again. BetterWispr drops
              the ums and false starts, spells names your way and writes
              numbers as digits. Speech stays on your machine.
            </p>
            <div className="mt-6 lg:mt-8">
              <DownloadCTA />
            </div>
            <p className="mt-3 text-xs leading-relaxed text-white/75 sm:text-sm lg:mt-4">
              Free · Linux · Python 3.9+
              <span className="block sm:inline">
                <span className="hidden sm:inline"> · </span>
                Alpha build, run from source
              </span>
            </p>
            <ul
              className="mt-6 flex flex-wrap justify-center gap-x-4 gap-y-2 text-xs text-white/85 sm:text-sm lg:mt-8 lg:justify-start lg:gap-x-6"
              aria-label="Product essentials"
            >
              {[
                "No account",
                "On-device speech models",
                "Clipboard-first delivery",
              ].map((text) => (
                <li key={text} className="flex items-center gap-2">
                  <CheckIcon className="size-4" />
                  {text}
                </li>
              ))}
            </ul>
          </div>
          <div className="mx-auto mt-10 w-full max-w-xl lg:mx-0 lg:mt-0 lg:w-1/2 lg:pl-14">
            <pre
              aria-label="Terminal example of installing and using BetterWispr for Linux"
              className="overflow-x-auto rounded-2xl bg-zinc-950/90 p-5 text-left font-mono text-sm leading-relaxed text-zinc-100 shadow-2xl"
            >
              <span className="text-zinc-500">{`$ linux/scripts/install.sh`}</span>
              {"\n"}
              <span className="text-zinc-500">{`$ betterwispr-linux download-model base`}</span>
              {"\n"}
              <span className="text-zinc-500">{`$ betterwispr-linux doctor`}</span>
              {"\n"}
              <span className="text-emerald-400">ready.</span>
              {"\n"}
              <span className="text-zinc-500">{`# bind a shortcut to: betterwispr-linux toggle`}</span>
              {"\n"}
              <span className="text-zinc-100">then press, speak, press. </span>
              <span className="text-emerald-400">Delivered: copied.</span>
            </pre>
          </div>
        </div>
      </section>

      <section className="page-shell py-12 sm:py-20">
        <img
          src="/assets/linux-dictation.svg"
          alt="How Linux dictation works: shortcut toggle, record, on-device whisper.cpp, text cleanup, then paste or clipboard"
          width={1200}
          height={340}
          loading="lazy"
          className="w-full rounded-xl border border-zinc-200"
        />
      </section>

      <section aria-labelledby="features" className="page-shell pb-24">
        <h2
          id="features"
          className="mx-auto max-w-[680px] text-center text-3xl tracking-tight text-zinc-900"
        >
          Speak in any app. Clipboard first, paste where allowed.
        </h2>
        <div className="mt-12 grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
          {FEATURES.map(([title, body]) => (
            <article
              key={title}
              className="rounded-2xl border border-zinc-200 bg-white p-6"
            >
              <h3 className="text-base font-medium text-zinc-900">{title}</h3>
              <p className="mt-2 text-sm text-pretty text-zinc-600">{body}</p>
            </article>
          ))}
        </div>
      </section>

      <section
        id="how-it-works"
        className="page-shell pb-24"
        aria-labelledby="how-title"
      >
        <div className="grid gap-8 border-t border-zinc-200 pt-12 md:grid-cols-[1fr_2fr]">
          <div>
            <p className="eyebrow">From thought to text</p>
            <h2 id="how-title" className="mt-4 text-3xl tracking-tight">
              One shortcut.
              <br />
              Your everyday apps.
            </h2>
          </div>
          <ol className="grid gap-8 sm:grid-cols-3">
            {[
              [
                "Set up once",
                "Run the installer, check your recorder and engine with doctor, download a model when you choose to, and bind your desktop shortcut to the toggle command.",
              ],
              [
                "Press and speak",
                "Put the cursor where you want the text. Press your shortcut once and say what you want to write.",
              ],
              [
                "Press again, delivered",
                "Press once more to finish. Clean text lands on your clipboard and, where your session allows it, is pasted into the app you were using.",
              ],
            ].map(([title, body], index) => (
              <li key={title}>
                <span className="font-mono text-sm text-zinc-400">
                  0{index + 1}
                </span>
                <h3 className="mt-4 text-base font-semibold">{title}</h3>
                <p className="mt-3 text-sm text-zinc-600">{body}</p>
              </li>
            ))}
          </ol>
        </div>
      </section>

      <section
        id="linux"
        className="page-shell pb-24"
        aria-labelledby="linux-title"
      >
        <div className="grid gap-8 border-t border-zinc-200 pt-12 md:grid-cols-[1fr_2fr]">
          <div>
            <p className="eyebrow">Install</p>
            <h2 id="linux-title" className="mt-4 text-3xl tracking-tight">
              From source, in minutes.
            </h2>
            <p className="mt-4 text-base text-zinc-600">
              There is no release file to download yet. The installer copies
              the app into your data directory and puts one command on your
              path; no network needed for that step. The model download is a
              separate command you run when you are ready.
            </p>
            <a
              href={LINUX_README_URL}
              target="_blank"
              rel="noopener noreferrer"
              className="mt-6 inline-flex min-h-11 items-center gap-2 text-sm font-semibold hover:text-zinc-600"
            >
              Read the Linux README
              <ArrowRightIcon />
            </a>
          </div>
          <pre className="overflow-x-auto rounded-xl bg-zinc-950 p-5 font-mono text-sm leading-relaxed text-zinc-100">
            <span className="text-zinc-500">{`# from a checkout of the fork`}</span>
            {"\nlinux/scripts/install.sh\nbetterwispr-linux download-model base\nbetterwispr-linux doctor\nbetterwispr-linux setup\n"}
            <span className="text-zinc-500">
              {"# then bind a desktop shortcut to:"}
            </span>
            {"\nbetterwispr-linux toggle"}
          </pre>
        </div>
      </section>

      <section className="bg-paper py-20" aria-labelledby="local-title">
        <div className="page-shell grid items-start gap-12 md:grid-cols-2">
          <div>
            <p className="eyebrow">Local by design</p>
            <Tagline />
          </div>
          <div>
            <p className="mt-6 max-w-lg text-base text-zinc-600">
              Models run on your machine. Downloads happen when you choose to
              run them. Your speech doesn’t need a round trip to a
              transcription server, and no engine silently falls back to one.
            </p>
            <Link
              to="/privacy"
              className="mt-6 inline-flex items-center gap-2 text-sm font-semibold hover:text-zinc-600"
            >
              How your data is handled
              <ArrowRightIcon />
            </Link>
          </div>
        </div>
      </section>

      <section className="page-shell py-24" aria-labelledby="faq-title">
        <div className="grid gap-8 md:grid-cols-[1fr_2fr]">
          <div>
            <p className="eyebrow">Before you install</p>
            <h2 id="faq-title" className="mt-4 text-3xl tracking-tight">
              A few good questions.
            </h2>
          </div>
          <div className="border-t border-zinc-200">
            {FAQS.map(([question, answer]) => (
              <details
                key={question}
                className="group border-b border-zinc-200 py-6"
              >
                <summary className="cursor-pointer text-base font-medium marker:text-zinc-400 hover:text-zinc-600">
                  {question}
                </summary>
                <p className="mt-4 text-base text-zinc-600">{answer}</p>
              </details>
            ))}
          </div>
        </div>
      </section>

      <section
        id="support"
        className="page-shell pb-24"
        aria-labelledby="support-title"
      >
        <div className="grid gap-8 border-t border-zinc-200 pt-12 md:grid-cols-[1fr_2fr]">
          <div>
            <p className="eyebrow">Support the project</p>
            <h2 id="support-title" className="mt-4 text-3xl tracking-tight">
              Free to use.
              <br />
              Fueled by coffee.
            </h2>
          </div>
          <div>
            <p className="max-w-lg text-base text-zinc-600">
              BetterWispr has no subscription and no account. The Linux build
              is a fork of the upstream project; if it saves you some typing,
              you can support the original author with a donation of any
              amount.
            </p>
            <a
              href={BUY_ME_A_COFFEE_URL}
              className="mt-6 inline-flex min-h-11 items-center gap-2 rounded-lg bg-[#ffdd00] px-3 py-2 text-base font-semibold text-zinc-900 transition-all duration-700 ease-fluid hover:bg-[#ffe54d] active:scale-[0.98]"
            >
              <CoffeeIcon weight="fill" className="size-5" aria-hidden="true" />
              Buy me a coffee
            </a>
          </div>
        </div>
      </section>
      <ClosingCTA />
    </>
  );
}

function Tagline() {
  const ref = useRef<HTMLHeadingElement>(null);
  useEffect(() => {
    if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;
    const words = ref.current?.querySelectorAll("span");
    const observer = new IntersectionObserver(
      (entries) => {
        if (!entries.some((entry) => entry.isIntersecting)) return;
        words?.forEach((word, index) => {
          word.style.transitionDelay = `${index * 90}ms`;
          word.style.opacity = "1";
        });
        observer.disconnect();
      },
      { threshold: 0.6 },
    );
    words?.forEach((word) => {
      word.style.opacity = "0.3";
    });
    if (ref.current) observer.observe(ref.current);
    return () => observer.disconnect();
  }, []);
  return (
    <h2
      id="local-title"
      ref={ref}
      className="mt-6 max-w-[680px] text-4xl tracking-tight sm:text-5xl"
    >
      {"Your words stay ".split(" ").map((word, index) => (
        <span
          key={index}
          className="transition-opacity duration-700 ease-fluid"
        >
          {word}{" "}
        </span>
      ))}
      <br />
      {"on your machine.".split(" ").map((word, index) => (
        <span
          key={index}
          className="transition-opacity duration-700 ease-fluid"
        >
          {word}{" "}
        </span>
      ))}
    </h2>
  );
}

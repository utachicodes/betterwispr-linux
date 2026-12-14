import { track } from "@databuddy/sdk";
import { ArrowUpRightIcon, TerminalIcon } from "@phosphor-icons/react";

import { FORK_GITHUB_URL, LINUX_README_URL } from "@/lib/links";

const INSTALL_COMMANDS = `linux/scripts/install.sh
betterwispr-linux download-model base
betterwispr-linux doctor
betterwispr-linux setup`;

export default function DownloadCTA({
  compact = false,
}: {
  compact?: boolean;
}) {
  if (compact) {
    return (
      <a
        href={LINUX_README_URL}
        target="_blank"
        rel="noopener noreferrer"
        onClick={() => track("download_started")}
        className="download-cta inline-flex min-h-11 items-center gap-2 rounded-lg bg-ink px-3 py-2 text-sm font-semibold text-white transition-all duration-700 ease-fluid hover:bg-zinc-700 active:scale-[0.98]"
      >
        <TerminalIcon className="size-4" aria-hidden="true" />
        Install on Linux
      </a>
    );
  }
  return (
    <div className="inline-flex flex-col items-center gap-3 lg:items-start">
      <a
        href={LINUX_README_URL}
        target="_blank"
        rel="noopener noreferrer"
        onClick={() => track("download_started")}
        className="download-cta text-base"
      >
        <TerminalIcon className="size-5" aria-hidden="true" />
        Install on Linux
      </a>
      <a
        href={FORK_GITHUB_URL}
        target="_blank"
        rel="noopener noreferrer"
        className="inline-flex items-center gap-1 text-sm text-white/85 underline underline-offset-4 hover:text-white"
      >
        Source on GitHub
        <ArrowUpRightIcon className="size-3.5" aria-hidden="true" />
      </a>
    </div>
  );
}

export function ClosingCTA() {
  return (
    <section
      className="bg-paper px-6 py-20 text-center"
      aria-labelledby="start-title"
    >
      <p className="eyebrow">Your next thought, in your own words</p>
      <h2
        id="start-title"
        className="mx-auto mt-4 max-w-[680px] text-4xl tracking-tight sm:text-5xl"
      >
        Give your keyboard a break.
      </h2>
      <p className="mx-auto mt-6 max-w-xl text-lg text-zinc-600">
        Local speech models on Linux. The apps you already use. A shortcut
        that toggles, text that lands clean.
      </p>
      <pre className="mx-auto mt-10 max-w-xl overflow-x-auto rounded-xl bg-zinc-950 p-5 text-left font-mono text-sm leading-relaxed text-zinc-100">
        <span className="text-zinc-500">{`# from a checkout of the fork`}</span>
        {"\n"}
        {INSTALL_COMMANDS}
      </pre>
      <div className="mt-10 flex justify-center">
        <DownloadCTA />
      </div>
      <p className="mt-4 text-sm text-zinc-600">
        Free and open source · Linux · No account · Speech stays on your
        machine by default
      </p>
    </section>
  );
}

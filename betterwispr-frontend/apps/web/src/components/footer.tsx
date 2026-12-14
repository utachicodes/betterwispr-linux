import { Link } from "@tanstack/react-router";
import type { ReactNode } from "react";
import BrandMark from "@/components/brand-mark";
import { FORK_GITHUB_URL, LINUX_README_URL } from "@/lib/links";

const LINK =
  "text-sm text-zinc-600 transition-colors duration-700 ease-fluid hover:text-zinc-900";

export default function Footer() {
  return (
    <footer className="border-t border-zinc-200">
      <div className="page-shell grid gap-12 py-16 sm:grid-cols-2 lg:grid-cols-[1.5fr_1fr_1fr_1fr]">
        <div className="max-w-xs">
          <Link
            to="/"
            className="flex w-max items-center gap-2 rounded-lg text-sm font-semibold"
          >
            <BrandMark className="size-8" />
            BetterWispr
          </Link>
          <p className="mt-4 text-sm text-zinc-600">
            A quieter way to get your thoughts down. Local dictation for
            Linux.
          </p>
          <p className="mt-6 text-xs text-zinc-500">
            © {new Date().getFullYear()} BetterWispr.
            <br />
            Linux fork of the upstream project by{" "}
            <a
              href="https://x.com/code_kartik"
              className="underline underline-offset-2 hover:text-zinc-900"
            >
              Kartik Labhshetwar
            </a>
            .
          </p>
        </div>
        <FooterColumn title="Product">
          <a
            href={LINUX_README_URL}
            target="_blank"
            rel="noopener noreferrer"
            className={LINK}
          >
            Install on Linux
          </a>
          <Link to="/" hash="how-it-works" className={LINK}>
            How it works
          </Link>
          <Link to="/changelog" className={LINK}>
            Changelog
          </Link>
          <a
            href={FORK_GITHUB_URL}
            target="_blank"
            rel="noopener noreferrer"
            className={LINK}
          >
            GitHub (fork)
          </a>
        </FooterColumn>
        <FooterColumn title="Blog">
          <Link to="/blog" className={LINK}>
            All posts
          </Link>
        </FooterColumn>
        <FooterColumn title="About">
          <Link to="/privacy" className={LINK}>
            Privacy
          </Link>
          <Link to="/terms" className={LINK}>
            Software terms
          </Link>
          <a
            href={`${FORK_GITHUB_URL}/issues`}
            target="_blank"
            rel="noopener noreferrer"
            className={LINK}
          >
            Report an issue
          </a>
        </FooterColumn>
      </div>
    </footer>
  );
}

function FooterColumn({
  title,
  children,
}: {
  title: string;
  children: ReactNode;
}) {
  return (
    <div className="flex flex-col gap-3">
      <p className="eyebrow mb-1">{title}</p>
      {children}
    </div>
  );
}

import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { createServer } from "vite";

const origin = "https://betterwispr.com";
const vite = await createServer({
  server: { middlewareMode: true },
  appType: "custom",
});
try {
  const { articles } = await vite.ssrLoadModule("/src/lib/blog.ts");
  const { comparisons } = await vite.ssrLoadModule("/src/lib/comparisons.ts");
  const sitemap = await readFile("dist/sitemap.xml", "utf8");
  const paths = [
    ...sitemap.matchAll(/<loc>https:\/\/betterwispr.com([^<]*)<\/loc>/g),
  ].map((match) => match[1]);
  assert.deepEqual(
    [...paths].sort(),
    [
      "/",
      "/blog",
      ...articles.map((item) => `/blog/${item.slug}`),
      ...comparisons.map((item) => `/blog/${item.slug}`),
      "/changelog",
      "/privacy",
      "/terms",
    ].sort(),
    "Sitemap lists the homepage, blog index, every article and comparison, and the information pages",
  );
  assert.equal(new Set(paths).size, paths.length, "Every blog slug is unique");
  const titles = new Set();
  for (const path of paths) {
    const html = await readFile(
      path === "/" ? "dist/index.html" : `dist${path}.html`,
      "utf8",
    );
    const head = html.slice(0, html.indexOf("</head>"));
    const title = head.match(/<title>(.*?)<\/title>/)?.[1];
    assert.ok(title && !titles.has(title), `${path}: unique static title`);
    titles.add(title);
    assert.equal(
      (html.match(/<h1\b/g) ?? []).length,
      1,
      `${path}: one rendered heading`,
    );
    assert.ok(
      head.includes(`rel="canonical" href="${origin}${path}"`),
      `${path}: canonical URL`,
    );
    assert.ok(
      head.includes(
        'property="og:image" content="https://betterwispr.com/og-image.png"',
      ),
      `${path}: static OG image`,
    );
    assert.ok(
      head.includes('name="twitter:card" content="summary_large_image"'),
      `${path}: large social card`,
    );
    assert.ok(
      html.includes(
        'href="https://github.com/utachicodes/betterwispr-linux/blob/main/linux/README.md"',
      ) && /class="download-cta\b/.test(html),
      `${path}: header Linux install link`,
    );
    assert.ok(
      !html.includes("Download for Apple Silicon") &&
        !html.includes("BetterWispr-arm64.dmg"),
      `${path}: no macOS download offered`,
    );
    for (const [, href] of html.matchAll(/href="(\/[^"#]*)/g)) {
      assert.ok(
        paths.includes(href) ||
          href.startsWith("/assets/") ||
          href === "/favicon.svg",
        `${path}: unknown internal link ${href}`,
      );
    }
    const article = articles.find((item) => path === `/blog/${item.slug}`);
    if (article) {
      assert.ok(
        html.toLowerCase().includes(`<time datetime="${article.date}"`) &&
          html.includes("By the BetterWispr team") &&
          /<h2\b/.test(html.slice(html.indexOf("By the BetterWispr team"))),
        `${path}: prerendered article content`,
      );
    }
    if (comparisons.some((item) => path === `/blog/${item.slug}`)) {
      assert.ok(
        html.includes("<table") && html.includes("Sources and scope"),
        `${path}: prerendered comparison content`,
      );
    }
  }
  assert.ok(
    (await readFile("dist/404.html", "utf8")).includes("Nothing was said here"),
    "Branded 404",
  );
  assert.match(
    await readFile("dist/_redirects", "utf8"),
    /^\/compare\/\* \/blog\/:splat 301$/m,
    "Old comparison URLs redirect to the blog",
  );
  const png = await readFile("dist/og-image.png");
  assert.equal(png.subarray(1, 4).toString(), "PNG");
  assert.equal(png.readUInt32BE(16), 1730);
  assert.equal(png.readUInt32BE(20), 909);

  const { countInstallerDownloads } = await vite.ssrLoadModule(
    "/src/components/download-count.tsx",
  );
  assert.equal(
    countInstallerDownloads([
      {
        assets: [
          { name: "appcast.xml", download_count: 500 },
          { name: "BetterWispr-arm64.dmg", download_count: 700 },
          { name: "BetterWispr-x86_64.dmg", download_count: 60 },
        ],
      },
      { assets: [{ name: "BetterWispr-arm64.dmg", download_count: 5 }] },
      { assets: [] },
    ]),
    765,
    "Download count sums DMGs across releases and skips update checks",
  );
  assert.throws(
    () =>
      countInstallerDownloads([
        { assets: [{ name: "BetterWispr-arm64.dmg", download_count: "9" }] },
      ]),
    "Download count rejects a malformed count",
  );

  const { GitHubStars } = await vite.ssrLoadModule(
    "/src/components/github-stars.tsx",
  );
  for (const [count, compact, full, locales] of [
    [0, "0", "0 stars", "en-US"],
    [1, "1", "1 star", "en-US"],
    [1200, "1.2k", "1,200 stars", "en-US"],
    [2050, "2.1k", "2,050 stars", "en-US"],
    [1200000, "1.2m", "1,200,000 stars", "en-US"],
    [2050, "2,1\u00a0mil", "2050 stars", "es-ES"],
  ]) {
    const html = renderToStaticMarkup(
      createElement(GitHubStars, {
        repo: "opennookorg/betterwispr",
        stargazersCount: count,
        locales,
      }),
    );
    assert.ok(
      html.includes(`>${compact}</span>`),
      `${count}: compact ${locales} count`,
    );
    assert.ok(
      html.includes(
        `aria-label="Star opennookorg/betterwispr on GitHub (${full})"`,
      ),
      `${count}: accessible full count`,
    );
    assert.ok(
      html.includes('href="https://github.com/opennookorg/betterwispr"'),
    );
    assert.ok(
      html.includes('target="_blank"') && html.includes('rel="noopener"'),
    );
    assert.ok(
      html.includes('role="link"'),
      "The GitHub action keeps link semantics",
    );
  }
  const { default: StarOnGithub } = await vite.ssrLoadModule(
    "/src/components/star-on-github.tsx",
  );
  const fallback = renderToStaticMarkup(
    createElement(StarOnGithub, { compact: true }),
  );
  const loaded = renderToStaticMarkup(
    createElement(GitHubStars, {
      repo: "opennookorg/betterwispr",
      stargazersCount: 12,
    }),
  );
  const mark = (markup) => markup.match(/<svg[\s\S]*?<\/svg>/)?.[0];
  assert.ok(
    mark(fallback) && mark(fallback) === mark(loaded),
    "Loading shows the same GitHub mark as the loaded count",
  );
  assert.ok(
    fallback.includes('aria-label="Star opennookorg/betterwispr on GitHub"'),
    "Loading keeps a usable GitHub link without a fabricated count",
  );
  const homepage = await readFile("dist/index.html", "utf8");
  assert.ok(
    homepage.includes('id="linux"') &&
      homepage.includes("/assets/linux-dictation.svg") &&
      homepage.includes(
        'href="https://github.com/utachicodes/betterwispr-linux/blob/main/linux/README.md"',
      ),
    "The homepage presents the Linux build with its diagram and install link",
  );
  assert.ok(
    !homepage.includes("hero-statue.png") &&
      !homepage.includes('id="testimonials"') &&
      !homepage.includes("\u2300"),
    "The homepage carries no macOS hero art, testimonials or shortcut copy",
  );
  const closing = homepage.match(/<section\b[^>]*aria-labelledby="start-title"[^>]*>([\s\S]*?)<\/section>/)?.[1] ?? "";
  assert.ok(
    closing.includes(
      'href="https://github.com/utachicodes/betterwispr-linux/blob/main/linux/README.md"',
    ) && closing.includes("betterwispr-linux download-model base"),
    "The closing CTA leads to the Linux install instructions",
  );
  const menuButton = homepage.match(
    /<button\b[^>]*aria-controls="navigation-links"[^>]*>/,
  )?.[0];
  assert.ok(
    menuButton?.includes('aria-expanded="false"') &&
      menuButton.includes('aria-label="Open menu"'),
    "The mobile navigation starts collapsed with a named toggle",
  );
  const hero = homepage.match(
    /<section\b[^>]*aria-labelledby="hero-title"[^>]*>([\s\S]*?)<\/section>/,
  )?.[1];
  assert.ok(hero, "The homepage renders its hero");
  assert.deepEqual(
    [...hero.matchAll(/<a\b[^>]*href="([^"]+)"/g)].map((match) => match[1]),
    [
      "https://github.com/utachicodes/betterwispr-linux/blob/main/linux/README.md",
      "https://github.com/utachicodes/betterwispr-linux",
    ],
    "The hero offers the Linux install instructions and the fork source",
  );
  console.log(
    `Passed: ${paths.length} static pages, metadata, internal links, CTAs, ${articles.length + comparisons.length} blog posts, redirects, 404, OG image, GitHub stars and download count.`,
  );
} finally {
  await vite.close();
}

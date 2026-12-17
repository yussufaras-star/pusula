// Düzen kontrolü: her sekmeyi örnek veriyle açar, taşma varsa hata verir.
// Masaüstünde (1280+) hiçbir tablo ya da kart yana kaydırma istememeli; telefonda sayfa yana kaymamalı.
// Bilerek kaydırılan bir öğe için: data-scroll-ok özniteliği.
//   npm --prefix web run layout-check            (Chrome/Chromium yolu: CHROME_PATH)
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

import { chromium } from "playwright-core";
import { createServer } from "vite";

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const DESKTOP = [1280, 1440, 1920];
const PHONE = [390];

// Sekmeler yetki tanımından: yeni sekme eklenince kendiliğinden teste girer.
const perms = fs.readFileSync(path.join(root, "src/perms.ts"), "utf8");
const routes = [...new Set([...perms.matchAll(/route:\s*"([^"]+)"/g)].map((m) => m[1]).concat(["destek", "kullanicilar"]))];

function chromePath() {
  const found = [
    process.env.CHROME_PATH,
    "/usr/bin/google-chrome",
    "/usr/bin/chromium",
    "/usr/bin/chromium-browser",
    "C:/Program Files/Google/Chrome/Application/chrome.exe",
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
  ].find((p) => p && fs.existsSync(p));
  if (!found) throw new Error("Chrome bulunamadı; CHROME_PATH ver.");
  return found;
}

/** Sayfada taşan öğeler (tarayıcıda çalışır). */
function findOverflow(desktop) {
  const vw = document.documentElement.clientWidth;
  const label = (el) => {
    let s = el.tagName.toLowerCase();
    if (typeof el.className === "string" && el.className.trim()) s += "." + el.className.trim().split(/\s+/).slice(0, 3).join(".");
    const card = el.closest(".card, section");
    const title = card?.querySelector("h2, h3")?.textContent?.trim().slice(0, 50);
    return title ? `${s} «${title}»` : s;
  };
  const clipped = (el) => {
    for (let p = el.parentElement; p && p !== document.body; p = p.parentElement)
      if (/(auto|scroll|hidden|clip)/.test(getComputedStyle(p).overflowX)) return true;
    return false;
  };
  const problems = [];
  const doc = document.documentElement.scrollWidth - vw;
  if (doc > 1) problems.push(`sayfa ${doc}px yana kayıyor`);
  for (const el of document.querySelectorAll("body *")) {
    if (el.closest("svg") && el.tagName.toLowerCase() !== "svg") continue;
    if (el.closest("[data-scroll-ok]")) continue;
    const cs = getComputedStyle(el);
    if (cs.display === "none" || cs.visibility === "hidden") continue;
    const r = el.getBoundingClientRect();
    if (!r.width) continue;
    if (desktop && /(auto|scroll)/.test(cs.overflowX) && el.scrollWidth > el.clientWidth + 1)
      problems.push(`${label(el)} yana kaydırma istiyor (${el.scrollWidth} > ${el.clientWidth})`);
    else if (r.right > vw + 1 && !clipped(el)) problems.push(`${label(el)} ekrandan taşıyor (sağ kenar ${Math.round(r.right)} > ${vw})`);
  }
  // Aynı kökten gelen alt öğeleri tekrar sayma.
  return [...new Set(problems)].slice(0, 6);
}

const server = await createServer({ root, mode: "mock", logLevel: "error", server: { port: 0, strictPort: false } });
await server.listen();
const base = server.resolvedUrls.local[0];
const browser = await chromium.launch({ executablePath: chromePath() });
let failures = 0;
try {
  for (const width of [...DESKTOP, ...PHONE]) {
    const desktop = DESKTOP.includes(width);
    const page = await browser.newPage({ viewport: { width, height: 900 } });
    page.on("pageerror", (e) => {
      failures++;
      console.log(`✗ ${width}px sayfa hatası: ${e.message}`);
    });
    for (const route of routes) {
      await page.goto(`${base}#/${route}`);
      await page.waitForLoadState("networkidle");
      await page.waitForTimeout(400);
      const problems = await page.evaluate(findOverflow, desktop);
      for (const p of problems) console.log(`✗ ${width}px #/${route}: ${p}`);
      failures += problems.length;
    }
    await page.close();
  }
} finally {
  await browser.close();
  await server.close();
}
if (failures) {
  console.log(`\n${failures} düzen sorunu. Tablo sütunlarını sadeleştir, uzun metin hücresine "wrap" ver.`);
  process.exit(1);
}
console.log(`Düzen temiz: ${routes.length} sekme × ${DESKTOP.length + PHONE.length} genişlik.`);

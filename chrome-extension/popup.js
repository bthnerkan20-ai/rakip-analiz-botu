const DEFAULT_APP_URL = "https://marjmetrik.streamlit.app";
const EXT_VERSION = "1.0.0";

const statusEl = document.getElementById("status-text");
const countEl = document.getElementById("count-badge");
const summaryEl = document.getElementById("price-summary");
const previewEl = document.getElementById("preview-list");
const appUrlInput = document.getElementById("app-url");
const btnExport = document.getElementById("btn-export");
const btnCopy = document.getElementById("btn-copy");
const btnVerify = document.getElementById("btn-verify");
const feedbackEl = document.getElementById("feedback");

let scrapedPayload = null;

function showFeedback(text, kind = "ok") {
  feedbackEl.textContent = text;
  feedbackEl.className = `feedback ${kind}`;
}

function getTargetBaseUrl() {
  const raw = (appUrlInput.value || DEFAULT_APP_URL).trim();
  return raw.replace(/\/+$/, "") || DEFAULT_APP_URL;
}

function bytesToBase64Url(bytes) {
  let binary = "";
  const chunkSize = 0x8000;
  for (let i = 0; i < bytes.length; i += chunkSize) {
    binary += String.fromCharCode(...bytes.subarray(i, i + chunkSize));
  }
  return btoa(binary).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/g, "");
}

async function encodePayload(payloadObj) {
  const jsonStr = JSON.stringify(payloadObj);
  const rawBytes = new TextEncoder().encode(jsonStr);
  if (typeof CompressionStream !== "undefined") {
    try {
      const cs = new CompressionStream("gzip");
      const writer = cs.writable.getWriter();
      writer.write(rawBytes);
      writer.close();
      const compressed = new Uint8Array(await new Response(cs.readable).arrayBuffer());
      return { fmt: "gz", encoded: bytesToBase64Url(compressed), jsonStr };
    } catch (_) {
      // Fallback to plain base64url
    }
  }
  return { fmt: "b64", encoded: bytesToBase64Url(rawBytes), jsonStr };
}

function renderScrapedResult(res) {
  previewEl.innerHTML = "";
  if (!res || !res.ok || !res.platform) {
    statusEl.textContent = "Desteklenmeyen Sayfa";
    countEl.textContent = "0 ürün";
    summaryEl.textContent = (res && res.error) || "Trendyol, Hepsiburada, N11 veya Amazon TR arama/ürün sayfası açın.";
    btnExport.disabled = true;
    btnCopy.disabled = true;
    return;
  }

  scrapedPayload = res;
  const items = Array.isArray(res.items) ? res.items : [];
  const kwPart = res.keyword ? ` · ${res.keyword}` : "";
  statusEl.textContent = `${res.platform}${kwPart}`;
  countEl.textContent = `${items.length} ürün`;

  if (items.length === 0) {
    summaryEl.textContent = "Bu sayfada fiyatlı ürün kartı bulunamadı. Sayfayı kaydırıp tekrar açın.";
    btnExport.disabled = true;
    btnCopy.disabled = true;
    return;
  }

  const prices = items.map((x) => Number(x.price)).filter((n) => Number.isFinite(n) && n > 0).sort((a, b) => a - b);
  const minP = prices.length ? prices[0] : null;
  const medP = prices.length ? prices[Math.floor(prices.length / 2)] : null;
  summaryEl.textContent = prices.length
    ? `Min: ${minP.toFixed(2)} TL · Medyan: ${medP.toFixed(2)} TL`
    : `${items.length} ürün yakalandı.`;

  items.slice(0, 5).forEach((item) => {
    const row = document.createElement("div");
    row.className = "item";

    const title = document.createElement("div");
    title.className = "item-name";
    title.textContent = item.name || "Ürün";

    const meta = document.createElement("div");
    meta.className = "item-meta";

    const left = document.createElement("span");
    left.textContent = item.seller ? item.seller.slice(0, 26) : item.platform;

    const right = document.createElement("span");
    right.className = "price";
    right.textContent = item.price ? `${Number(item.price).toFixed(2)} TL` : "-";

    meta.appendChild(left);
    meta.appendChild(right);
    row.appendChild(title);
    row.appendChild(meta);
    previewEl.appendChild(row);
  });

  btnExport.disabled = false;
  btnCopy.disabled = false;
}

async function queryActiveTab() {
  const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
  if (!tab || !tab.id) {
    renderScrapedResult(null);
    return;
  }

  try {
    const res = await chrome.tabs.sendMessage(tab.id, { action: "SCRAPE_PAGE" });
    renderScrapedResult(res);
  } catch (_) {
    try {
      await chrome.scripting.executeScript({
        target: { tabId: tab.id },
        files: ["content.js"],
      });
      const resRetry = await chrome.tabs.sendMessage(tab.id, { action: "SCRAPE_PAGE" });
      renderScrapedResult(resRetry);
    } catch (err) {
      renderScrapedResult({
        ok: false,
        error: "Sayfa okunamadı (desteklenen bir pazaryeri sekmesinde olduğunuzdan emin olun).",
      });
    }
  }
}

chrome.storage.local.get(["appUrl"], (data) => {
  if (data && data.appUrl) {
    appUrlInput.value = data.appUrl;
  }
  queryActiveTab();
});

appUrlInput.addEventListener("change", () => {
  chrome.storage.local.set({ appUrl: getTargetBaseUrl() });
});

btnCopy.addEventListener("click", async () => {
  if (!scrapedPayload || !scrapedPayload.items || !scrapedPayload.items.length) return;
  try {
    await navigator.clipboard.writeText(JSON.stringify(scrapedPayload, null, 2));
    showFeedback(`${scrapedPayload.items.length} ürün JSON olarak panoya kopyalandı.`);
  } catch (err) {
    showFeedback("Pano izni reddedildi; doğrudan aktarım butonunu kullanın.", "warn");
  }
});

btnExport.addEventListener("click", async () => {
  if (!scrapedPayload || !scrapedPayload.items || !scrapedPayload.items.length) return;
  const baseUrl = getTargetBaseUrl();
  chrome.storage.local.set({ appUrl: baseUrl });

  const fullJson = JSON.stringify(scrapedPayload);
  try {
    await navigator.clipboard.writeText(fullJson);
  } catch (_) {}

  const compactPayload = {
    version: EXT_VERSION,
    platform: scrapedPayload.platform,
    keyword: scrapedPayload.keyword || "",
    scraped_at: scrapedPayload.scraped_at || new Date().toISOString(),
    items: scrapedPayload.items.slice(0, 40).map((it) => ({
      platform: it.platform,
      rank: it.rank,
      name: String(it.name || "").slice(0, 140),
      brand: String(it.brand || "").slice(0, 40),
      seller: String(it.seller || "").slice(0, 50),
      price: it.price,
      original_price: it.original_price,
      rating: it.rating,
      review_count: it.review_count,
      url: it.url,
      image_url: it.image_url || "",
      is_sponsored: Boolean(it.is_sponsored),
    })),
  };

  const { fmt, encoded } = await encodePayload(compactPayload);
  if (encoded.length <= 6000) {
    const targetUrl = `${baseUrl}/?ext_import=1&ext_v=${EXT_VERSION}&ext_fmt=${fmt}&ext_payload=${encoded}`;
    await chrome.tabs.create({ url: targetUrl });
    showFeedback(`${compactPayload.items.length} ürün sıkıştırılarak MarjMetrik sekmesine aktarıldı.`);
  } else {
    const targetUrl = `${baseUrl}/?ext_import=clipboard&ext_v=${EXT_VERSION}`;
    await chrome.tabs.create({ url: targetUrl });
    showFeedback("Veri panoya kopyalandı; açılan MarjMetrik sekmesinde yapıştırıp tek tıkla aktarın.", "warn");
  }
});

btnVerify.addEventListener("click", async () => {
  const baseUrl = getTargetBaseUrl();
  chrome.storage.local.set({ appUrl: baseUrl });
  await chrome.tabs.create({ url: `${baseUrl}/?ext_v=${EXT_VERSION}` });
  showFeedback("MarjMetrik paneli doğrulama parametresiyle açıldı.");
});

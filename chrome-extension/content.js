(() => {
  const EXT_VERSION = "1.0.0";

  function isAppHost(host) {
    const h = (host || "").toLowerCase();
    return (
      h === "marjmetrik.streamlit.app" ||
      h.endsWith(".streamlit.app") ||
      h === "localhost" ||
      h === "127.0.0.1"
    );
  }

  function setupAppHandshake() {
    if (!isAppHost(location.hostname)) return;

    try {
      document.documentElement.setAttribute("data-marjmetrik-ext", EXT_VERSION);
      window.__MARJMETRIK_EXT__ = { version: EXT_VERSION, active: true };
    } catch (_) {
      // ignore DOM errors
    }

    window.addEventListener("message", (event) => {
      if (event && event.data && event.data.type === "MARJMETRIK_EXT_PING") {
        window.postMessage(
          { type: "MARJMETRIK_EXT_PONG", version: EXT_VERSION },
          "*"
        );
      }
    });

    const params = new URLSearchParams(location.search);
    if (params.has("ext_v") || params.has("ext_import")) {
      try {
        sessionStorage.setItem("mm_ext_synced", "1");
      } catch (_) {}
      return;
    }

    const isMarjMetrikHost =
      location.hostname.toLowerCase() === "marjmetrik.streamlit.app" ||
      (document.title || "").includes("MarjMetrik");

    if (!isMarjMetrikHost) return;

    try {
      if (sessionStorage.getItem("mm_ext_synced") === "1") return;
    } catch (_) {}

    const checkAndSyncGate = () => {
      const text = (document.body && document.body.innerText) || "";
      if (text.includes("Zorunlu Kurulum")) {
        try {
          sessionStorage.setItem("mm_ext_synced", "1");
        } catch (_) {}
        const nextUrl = new URL(location.href);
        nextUrl.searchParams.set("ext_v", EXT_VERSION);
        location.replace(nextUrl.toString());
        return true;
      }
      return false;
    };

    if (checkAndSyncGate()) return;

    let observer = null;
    try {
      observer = new MutationObserver(() => {
        if (checkAndSyncGate() && observer) {
          observer.disconnect();
        }
      });
      if (document.body) {
        observer.observe(document.body, { childList: true, subtree: true });
      }
      setTimeout(() => {
        if (observer) observer.disconnect();
      }, 8000);
    } catch (_) {}
  }

  function parseTrPrice(raw) {
    if (raw === null || raw === undefined) return null;
    if (typeof raw === "number") return Number.isFinite(raw) && raw > 0 ? raw : null;
    let s = String(raw).replace(/[^\d.,]/g, "").trim();
    if (!s) return null;
    if (s.includes(",") && s.includes(".")) {
      if (s.lastIndexOf(",") > s.lastIndexOf(".")) {
        s = s.replace(/\./g, "").replace(",", ".");
      } else {
        s = s.replace(/,/g, "");
      }
    } else if (s.includes(",")) {
      s = s.replace(",", ".");
    }
    const val = parseFloat(s);
    return Number.isFinite(val) && val > 0 ? Math.round(val * 100) / 100 : null;
  }

  function parseIntCount(raw) {
    if (raw === null || raw === undefined) return 0;
    if (typeof raw === "number") return Number.isFinite(raw) && raw >= 0 ? Math.round(raw) : 0;
    const text = String(raw).trim();
    const low = text.toLowerCase();
    const kMatch = low.match(/(\d+(?:[.,]\d+)?)\s*(?:b|bin|k)\b/);
    if (kMatch) {
      const base = parseFloat(kMatch[1].replace(",", "."));
      if (Number.isFinite(base)) return Math.round(base * 1000);
    }
    const digits = text.replace(/[^\d]/g, "");
    if (!digits) return 0;
    const n = parseInt(digits, 10);
    return Number.isFinite(n) && n >= 0 ? n : 0;
  }

  function parseRating(raw) {
    if (raw === null || raw === undefined) return null;
    if (typeof raw === "number") {
      return Number.isFinite(raw) && raw >= 0 && raw <= 5 ? Math.round(raw * 100) / 100 : null;
    }
    const m = String(raw).replace(",", ".").match(/([0-5](?:\.\d{1,2})?)/);
    if (!m) return null;
    const val = parseFloat(m[1]);
    return Number.isFinite(val) && val >= 0 && val <= 5 ? Math.round(val * 100) / 100 : null;
  }

  function detectPlatform(host) {
    const h = (host || "").toLowerCase();
    if (h.includes("trendyol")) return "Trendyol";
    if (h.includes("hepsiburada")) return "Hepsiburada";
    if (h.includes("n11.com")) return "N11";
    if (h.includes("amazon.") || h.includes("amzn.")) return "Amazon TR";
    return null;
  }

  function detectKeyword() {
    const params = new URLSearchParams(location.search);
    for (const key of ["q", "k", "query", "search", "field-keywords"]) {
      const val = (params.get(key) || "").trim();
      if (val) return val;
    }
    const title = (document.title || "").split(/\||-|:/)[0].trim();
    return title.slice(0, 80);
  }

  function absUrl(href) {
    if (!href) return "";
    try {
      return new URL(href, location.origin).toString();
    } catch (_) {
      return String(href);
    }
  }

  function textOf(root, selectors) {
    for (const sel of selectors) {
      const el = root.querySelector(sel);
      if (el && el.textContent && el.textContent.trim()) {
        return el.textContent.trim().replace(/\s+/g, " ");
      }
    }
    return "";
  }

  function extractJsonLdProducts(platform) {
    const out = [];
    const scripts = document.querySelectorAll('script[type="application/ld+json"]');
    for (const s of scripts) {
      let data = null;
      try {
        data = JSON.parse(s.textContent || "");
      } catch (_) {
        continue;
      }
      const nodes = Array.isArray(data) ? data : [data];
      for (const node of nodes) {
        if (!node || typeof node !== "object") continue;
        if (node["@type"] === "ItemList" && Array.isArray(node.itemListElement)) {
          for (const elem of node.itemListElement) {
            const prod = elem && typeof elem === "object" ? (elem.item || elem) : null;
            if (prod && typeof prod === "object") {
              const parsed = jsonLdNodeToItem(prod, platform);
              if (parsed) out.push(parsed);
            }
          }
        } else if (node["@type"] === "Product") {
          const parsed = jsonLdNodeToItem(node, platform);
          if (parsed) out.push(parsed);
        }
      }
    }
    return out;
  }

  function jsonLdNodeToItem(node, platform) {
    const name = String(node.name || "").trim();
    if (!name) return null;
    let offers = node.offers || {};
    if (Array.isArray(offers)) offers = offers[0] || {};
    const price = parseTrPrice(offers.price || offers.lowPrice);
    const origPrice = parseTrPrice(offers.highPrice);
    const sellerObj = offers.seller || {};
    const brandObj = node.brand || {};
    const seller = typeof sellerObj === "object" ? String(sellerObj.name || "").trim() : String(sellerObj || "").trim();
    const brand = typeof brandObj === "object" ? String(brandObj.name || "").trim() : String(brandObj || "").trim();
    const agg = node.aggregateRating || {};
    const rating = parseRating(agg.ratingValue);
    const reviewCount = parseIntCount(agg.reviewCount || agg.ratingCount);
    const url = absUrl(node.url || offers.url || location.href);
    const img = Array.isArray(node.image) ? (node.image[0] || "") : (node.image || "");
    if (!price && !url) return null;
    return {
      platform,
      name,
      brand,
      seller,
      price,
      original_price: origPrice && price && origPrice > price ? origPrice : null,
      rating,
      review_count: reviewCount,
      url,
      image_url: typeof img === "string" ? absUrl(img) : "",
      is_sponsored: false,
    };
  }

  function scrapeTrendyol() {
    const items = [];
    const cards = document.querySelectorAll(
      '.p-card-wrppr, [data-testid="product-card"], div.product-card'
    );
    cards.forEach((card) => {
      const linkEl = card.querySelector('a[href*="-p-"], a');
      const url = absUrl(linkEl ? linkEl.getAttribute("href") : "");
      const brand = textOf(card, [".prdct-desc-cntnr-ttl", '[data-testid="product-brand"]']);
      const title = textOf(card, [
        ".prdct-desc-cntnr-name",
        ".product-desc-sub-text",
        '[data-testid="product-name"]',
        "h3",
      ]);
      const name = [brand, title].filter(Boolean).join(" ").trim() || (linkEl ? (linkEl.getAttribute("title") || "").trim() : "");
      if (!name || !url) return;

      const price = parseTrPrice(
        textOf(card, [
          ".prc-box-dscntd",
          ".price-item.discounted",
          '[data-testid="price-current-price"]',
          ".prc-box-sllng",
          '[class*="price"]',
        ])
      );
      if (!price) return;

      const origRaw = parseTrPrice(
        textOf(card, [".prc-box-orgnl", ".price-item.original", '[class*="old-price"]'])
      );
      const original_price = origRaw && origRaw > price ? origRaw : null;
      const rating = parseRating(textOf(card, [".rating-score", '[data-testid="rating-score"]']));
      const review_count = parseIntCount(textOf(card, [".ratingCount", '[data-testid="review-count"]']));
      const seller = textOf(card, [".merchant-name", '[data-testid="merchant-name"]']);
      const imgEl = card.querySelector("img");
      const image_url = imgEl ? absUrl(imgEl.getAttribute("src") || imgEl.getAttribute("data-src") || "") : "";
      const is_sponsored = Boolean(
        card.querySelector(".sponsored-badge, [data-testid='sponsored-badge']") ||
          (card.textContent || "").toLowerCase().includes("sponsorlu")
      );

      items.push({
        platform: "Trendyol",
        name,
        brand,
        seller,
        price,
        original_price,
        rating,
        review_count,
        url,
        image_url,
        is_sponsored,
      });
    });

    if (items.length > 0) return items;

    const ld = extractJsonLdProducts("Trendyol");
    if (ld.length > 0) return ld;

    // Single product DOM fallback
    const singleName = textOf(document, ["h1.pr-new-br", "h1"]);
    const singlePrice = parseTrPrice(textOf(document, [".prc-dsc", ".prc-slg", '[data-testid="price-current-price"]']));
    if (singleName && singlePrice) {
      const origRaw = parseTrPrice(textOf(document, [".prc-org"]));
      items.push({
        platform: "Trendyol",
        name: singleName,
        brand: textOf(document, ["h1.pr-new-br a", ".product-brand-name-with-link"]),
        seller: textOf(document, [".merchant-text", "a.merchant-text"]),
        price: singlePrice,
        original_price: origRaw && origRaw > singlePrice ? origRaw : null,
        rating: parseRating(textOf(document, [".rating-line-count", ".pr-rnr-sm-p span"])),
        review_count: parseIntCount(textOf(document, [".total-review-count", ".rnr-com-tx"])),
        url: location.href,
        image_url: "",
        is_sponsored: false,
      });
    }
    return items;
  }

  function scrapeHepsiburada() {
    const items = [];
    const cards = document.querySelectorAll(
      'li[id^="i"], [data-test-id="product-card-item"], article[class*="productCard"]'
    );
    cards.forEach((card) => {
      const linkEl = card.querySelector('a[href*="-p-"], a[href*="-pm-"], a');
      const url = absUrl(linkEl ? linkEl.getAttribute("href") : "");
      const name =
        textOf(card, ['[data-test-id="product-card-name"]', "h3", "h2"]) ||
        (linkEl ? (linkEl.getAttribute("title") || "").trim() : "");
      if (!name || !url) return;

      const price = parseTrPrice(
        textOf(card, [
          '[data-test-id="price-current-price"]',
          '[data-test-id="final-price-1"]',
          '[class*="price"]',
        ])
      );
      if (!price) return;

      const origRaw = parseTrPrice(
        textOf(card, ['[data-test-id="price-prev-price"]', '[data-test-id="prev-price"]', "del"])
      );
      const original_price = origRaw && origRaw > price ? origRaw : null;
      const rating = parseRating(textOf(card, ['[data-test-id="review-score"]', '[class*="rating"]']));
      const review_count = parseIntCount(textOf(card, ['[data-test-id="review-count"]']));
      const seller = textOf(card, ['[data-test-id="merchant-name"]', '[class*="merchant"]']);
      const imgEl = card.querySelector("img");
      const image_url = imgEl ? absUrl(imgEl.getAttribute("src") || imgEl.getAttribute("data-src") || "") : "";
      const is_sponsored = (card.textContent || "").toLowerCase().includes("sponsorlu");

      items.push({
        platform: "Hepsiburada",
        name,
        brand: "",
        seller,
        price,
        original_price,
        rating,
        review_count,
        url,
        image_url,
        is_sponsored,
      });
    });

    if (items.length > 0) return items;

    const ld = extractJsonLdProducts("Hepsiburada");
    if (ld.length > 0) return ld;

    const singleName = textOf(document, ['h1[data-test-id="title"]', "h1"]);
    const singlePrice = parseTrPrice(
      textOf(document, ['[data-test-id="price-current-price"]', '[data-bind*="markupText"]', 'span[id="offering-price"]'])
    );
    if (singleName && singlePrice) {
      const origRaw = parseTrPrice(textOf(document, ['[data-test-id="price-prev-price"]', "del"]));
      items.push({
        platform: "Hepsiburada",
        name: singleName,
        brand: textOf(document, [".brand-name", 'a[data-test-id="brand-name"]']),
        seller: textOf(document, ['[data-test-id="merchant-name"]', ".seller a"]),
        price: singlePrice,
        original_price: origRaw && origRaw > singlePrice ? origRaw : null,
        rating: parseRating(textOf(document, ['[data-test-id="rating-score"]', ".rating-star"])),
        review_count: parseIntCount(textOf(document, ["#comments-container", '[data-test-id="review-count"]'])),
        url: location.href,
        image_url: "",
        is_sponsored: false,
      });
    }
    return items;
  }

  function scrapeN11() {
    const items = [];
    const cards = document.querySelectorAll(
      "li.column, div.pro, article.product-item, .columnContent"
    );
    cards.forEach((card) => {
      const linkEl = card.querySelector("a.plink, a[href*='/urun/'], a");
      const url = absUrl(linkEl ? linkEl.getAttribute("href") : "");
      const name =
        textOf(card, ["h3.productName", ".productName", "h3", "h2"]) ||
        (linkEl ? (linkEl.getAttribute("title") || "").trim() : "");
      if (!name || !url) return;

      const price = parseTrPrice(
        textOf(card, [".newPrice ins", ".priceContainer ins", '[class*="newPrice"]', "ins"])
      );
      if (!price) return;

      const origRaw = parseTrPrice(textOf(card, [".oldPrice del", "del"]));
      const original_price = origRaw && origRaw > price ? origRaw : null;
      const rating = parseRating(textOf(card, [".ratingText", ".ratingCont .rating"]));
      const review_count = parseIntCount(textOf(card, [".ratingText", ".reviewNum"]));
      const seller = textOf(card, [".sallerName", ".sellerName", ".unf-p-seller-name"]);
      const imgEl = card.querySelector("img");
      const image_url = imgEl ? absUrl(imgEl.getAttribute("data-src") || imgEl.getAttribute("data-original") || imgEl.getAttribute("src") || "") : "";
      const is_sponsored = (card.textContent || "").toLowerCase().includes("sponsorlu");

      items.push({
        platform: "N11",
        name,
        brand: "",
        seller,
        price,
        original_price,
        rating,
        review_count,
        url,
        image_url,
        is_sponsored,
      });
    });

    if (items.length > 0) return items;

    const ld = extractJsonLdProducts("N11");
    if (ld.length > 0) return ld;

    const singleName = textOf(document, ["h1.proName", "h1"]);
    const singlePrice = parseTrPrice(textOf(document, [".newPrice ins", ".unf-p-summary-price"]));
    if (singleName && singlePrice) {
      const origRaw = parseTrPrice(textOf(document, [".oldPrice del", "del"]));
      items.push({
        platform: "N11",
        name: singleName,
        brand: "",
        seller: textOf(document, [".unf-p-seller-name", ".sallerName", "a[title*='Mağaza']"]),
        price: singlePrice,
        original_price: origRaw && origRaw > singlePrice ? origRaw : null,
        rating: parseRating(textOf(document, [".ratingScore", ".unf-p-rate-score"])),
        review_count: parseIntCount(textOf(document, [".reviewCount", ".unf-p-review-count"])),
        url: location.href,
        image_url: "",
        is_sponsored: false,
      });
    }
    return items;
  }

  function scrapeAmazonTr() {
    const items = [];
    const cards = document.querySelectorAll('[data-component-type="s-search-result"]');
    cards.forEach((card) => {
      const asin = (card.getAttribute("data-asin") || "").trim();
      const name = textOf(card, ["h2 span", "h2 a span", "h2"]);
      const linkEl = card.querySelector("h2 a, a.a-link-normal[href*='/dp/']");
      const href = linkEl ? linkEl.getAttribute("href") : "";
      const url = asin && asin.length === 10 ? `https://www.amazon.com.tr/dp/${asin}` : absUrl(href);
      if (!name || !url) return;

      const price = parseTrPrice(textOf(card, [".a-price .a-offscreen", ".a-price-whole"]));
      if (!price) return;

      const origRaw = parseTrPrice(textOf(card, [".a-price.a-text-price .a-offscreen"]));
      const original_price = origRaw && origRaw > price ? origRaw : null;
      const rating = parseRating(textOf(card, ["span.a-icon-alt"]));
      const review_count = parseIntCount(
        textOf(card, ["span.a-size-base.s-underline-text", 'a[href*="#customerReviews"] span'])
      );
      const imgEl = card.querySelector("img.s-image");
      const image_url = imgEl ? absUrl(imgEl.getAttribute("src") || "") : "";
      const is_sponsored = Boolean(
        card.querySelector(".puis-sponsored-label-text") ||
          (card.textContent || "").toLowerCase().includes("sponsorlu")
      );

      items.push({
        platform: "Amazon TR",
        name,
        brand: "",
        seller: "Amazon.com.tr",
        price,
        original_price,
        rating,
        review_count,
        url,
        image_url,
        is_sponsored,
      });
    });

    if (items.length > 0) return items;

    const singleName = textOf(document, ["#productTitle", "h1"]);
    const singlePrice = parseTrPrice(
      textOf(document, [
        "#corePriceDisplay_desktop_feature_div .a-price .a-offscreen",
        "#corePrice_feature_div .a-price .a-offscreen",
        "#priceblock_ourprice",
        "#priceblock_dealprice",
        ".a-price .a-offscreen",
      ])
    );
    if (singleName && singlePrice) {
      const origRaw = parseTrPrice(
        textOf(document, ["#corePriceDisplay_desktop_feature_div .a-text-price .a-offscreen"])
      );
      items.push({
        platform: "Amazon TR",
        name: singleName,
        brand: textOf(document, ["#bylineInfo"]),
        seller: textOf(document, ["#sellerProfileTriggerId", "#merchant-info a"]) || "Amazon.com.tr",
        price: singlePrice,
        original_price: origRaw && origRaw > singlePrice ? origRaw : null,
        rating: parseRating(textOf(document, ["#acrPopover span.a-icon-alt", "span.a-icon-alt"])),
        review_count: parseIntCount(textOf(document, ["#acrCustomerReviewText"])),
        url: location.href,
        image_url: "",
        is_sponsored: false,
      });
    }
    return items;
  }

  function scrapeCurrentPage() {
    const platform = detectPlatform(location.hostname);
    if (!platform) {
      return {
        ok: false,
        version: EXT_VERSION,
        platform: null,
        keyword: "",
        source_url: location.href,
        scraped_at: new Date().toISOString(),
        items: [],
        error: "Desteklenmeyen site. Trendyol, Hepsiburada, N11 veya Amazon TR sayfası açın.",
      };
    }

    let rawItems = [];
    if (platform === "Trendyol") rawItems = scrapeTrendyol();
    else if (platform === "Hepsiburada") rawItems = scrapeHepsiburada();
    else if (platform === "N11") rawItems = scrapeN11();
    else if (platform === "Amazon TR") rawItems = scrapeAmazonTr();

    const seen = new Set();
    const cleanItems = [];
    for (let i = 0; i < rawItems.length; i += 1) {
      const it = rawItems[i];
      if (!it || !it.name || !it.url || !it.price) continue;
      const key = it.url.split("?")[0].replace(/\/+$/, "");
      if (seen.has(key)) continue;
      seen.add(key);
      cleanItems.push({
        ...it,
        rank: cleanItems.length + 1,
      });
      if (cleanItems.length >= 60) break;
    }

    return {
      ok: true,
      version: EXT_VERSION,
      platform,
      keyword: detectKeyword(),
      source_url: location.href,
      scraped_at: new Date().toISOString(),
      items: cleanItems,
    };
  }

  function bytesToBase64Url(bytes) {
    let binary = "";
    const chunkSize = 0x8000;
    for (let i = 0; i < bytes.length; i += chunkSize) {
      binary += String.fromCharCode(...bytes.subarray(i, i + chunkSize));
    }
    return btoa(binary).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/g, "");
  }

  async function encodePayloadForTransfer(payloadObj) {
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

  function showAutoSyncToast(message, isError = false) {
    try {
      let el = document.getElementById("mm-autosync-toast");
      if (!el) {
        el = document.createElement("div");
        el.id = "mm-autosync-toast";
        el.style.cssText = [
          "position:fixed",
          "top:16px",
          "right:16px",
          "z-index:2147483647",
          "background:#0B1110",
          "color:#F9FAFB",
          "padding:10px 14px",
          "border-radius:10px",
          "font-family:-apple-system,BlinkMacSystemFont,Segoe UI,Roboto,sans-serif",
          "font-size:13px",
          "font-weight:600",
          "box-shadow:0 10px 28px rgba(0,0,0,0.45)",
          "max-width:340px",
        ].join(";");
        (document.body || document.documentElement).appendChild(el);
      }
      el.style.border = isError
        ? "1px solid rgba(245, 158, 11, 0.7)"
        : "1px solid rgba(16, 185, 129, 0.75)";
      el.textContent = message;
    } catch (_) {}
  }

  function getStoredAppUrl() {
    const fallbackUrl = "https://marjmetrik.streamlit.app";
    return new Promise((resolve) => {
      try {
        if (typeof chrome !== "undefined" && chrome.storage && chrome.storage.local) {
          chrome.storage.local.get(["appUrl"], (data) => {
            const raw = data && data.appUrl ? String(data.appUrl).trim() : "";
            resolve((raw || fallbackUrl).replace(/\/+$/, ""));
          });
          return;
        }
      } catch (_) {}
      resolve(fallbackUrl);
    });
  }

  function runAutoSyncIfRequested() {
    const params = new URLSearchParams(location.search);
    if (params.get("mm_autosync") !== "1") return;
    if (!detectPlatform(location.hostname)) return;

    showAutoSyncToast("MarjMetrik: Ürünler otomatik taranıyor...");

    const executeScrapeAndSend = async () => {
      let res = scrapeCurrentPage();
      if (!res || !res.items || res.items.length === 0) {
        await new Promise((r) => setTimeout(r, 1000));
        res = scrapeCurrentPage();
      }

      if (!res || !res.ok || !res.items || res.items.length === 0) {
        showAutoSyncToast(
          "MarjMetrik: Sayfada ürün kartı bulunamadı veya doğrulama gerekiyor.",
          true
        );
        return;
      }

      const cleanKeyword = (res.keyword || "")
        .replace(/mm_autosync=1/gi, "")
        .trim();

      const compactPayload = {
        version: EXT_VERSION,
        platform: res.platform,
        keyword: cleanKeyword,
        scraped_at: res.scraped_at || new Date().toISOString(),
        items: res.items.slice(0, 40).map((it) => ({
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

      try {
        await navigator.clipboard.writeText(JSON.stringify(res));
      } catch (_) {}

      const baseUrl = await getStoredAppUrl();
      const { fmt, encoded } = await encodePayloadForTransfer(compactPayload);
      const targetUrl =
        encoded.length <= 6000
          ? `${baseUrl}/?ext_import=1&ext_v=${EXT_VERSION}&ext_fmt=${fmt}&ext_payload=${encoded}`
          : `${baseUrl}/?ext_import=clipboard&ext_v=${EXT_VERSION}`;

      showAutoSyncToast(
        `MarjMetrik: ${compactPayload.items.length} ürün aktarıldı, panele dönülüyor...`
      );

      let handedOff = false;
      try {
        if (typeof chrome !== "undefined" && chrome.runtime && chrome.runtime.sendMessage) {
          await new Promise((resolve) => {
            chrome.runtime.sendMessage(
              { action: "AUTOSYNC_COMPLETE", url: targetUrl },
              (ack) => {
                if (!chrome.runtime.lastError && ack && ack.ok) {
                  handedOff = true;
                }
                resolve();
              }
            );
          });
        }
      } catch (_) {}

      if (!handedOff) {
        const win = window.open(targetUrl, "_blank");
        if (win) {
          window.close();
        } else {
          window.location.href = targetUrl;
        }
      }
    };

    const scheduleAfterLoad = () => {
      setTimeout(() => {
        void executeScrapeAndSend();
      }, 1500);
    };

    if (document.readyState === "complete") {
      scheduleAfterLoad();
    } else {
      window.addEventListener("load", scheduleAfterLoad, { once: true });
    }
  }

  setupAppHandshake();
  runAutoSyncIfRequested();

  if (typeof chrome !== "undefined" && chrome.runtime && chrome.runtime.onMessage) {
    chrome.runtime.onMessage.addListener((msg, _sender, sendResponse) => {
      if (msg && msg.action === "SCRAPE_PAGE") {
        try {
          sendResponse(scrapeCurrentPage());
        } catch (err) {
          sendResponse({
            ok: false,
            version: EXT_VERSION,
            platform: detectPlatform(location.hostname),
            items: [],
            error: String(err && err.message ? err.message : err),
          });
        }
        return true;
      }
      return false;
    });
  }
})();

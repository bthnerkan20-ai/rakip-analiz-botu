chrome.runtime.onMessage.addListener((msg, sender, sendResponse) => {
  if (msg && msg.action === "AUTOSYNC_COMPLETE" && msg.url) {
    chrome.tabs.create({ url: msg.url, active: true }, () => {
      if (sender && sender.tab && sender.tab.id) {
        chrome.tabs.remove(sender.tab.id, () => {
          void chrome.runtime.lastError;
        });
      }
      sendResponse({ ok: true });
    });
    return true;
  }
  return false;
});

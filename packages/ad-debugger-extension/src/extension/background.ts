// Service worker: opens the side panel for the tab whose toolbar icon was clicked. That click is also what
// grants activeTab, so the extension can read that one tab and no other.

chrome.runtime.onInstalled.addListener(() => {
  // Keep the click on us (to get activeTab) instead of letting Chrome open a global panel.
  void chrome.sidePanel.setPanelBehavior({ openPanelOnActionClick: false }).catch(() => undefined);
});

chrome.action.onClicked.addListener((tab) => {
  if (tab.id === undefined) return;
  // No awaiting before open(): it must run inside the user gesture.
  void chrome.sidePanel.setOptions({ tabId: tab.id, path: `panel.html?tab=${tab.id}`, enabled: true });
  void chrome.sidePanel.open({ tabId: tab.id }).catch(() => undefined);
});

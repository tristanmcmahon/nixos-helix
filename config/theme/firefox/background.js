/* global browser */
"use strict";
let connection;
let retry;
let queue = Promise.resolve();

function connect() {
  if (connection) return;
  clearTimeout(retry);
  try {
    const port = browser.runtime.connectNative("org.helix.firefox_theme");
    connection = port;
    port.onMessage.addListener(theme => {
      queue = queue.then(async () => {
        if (connection === port && theme && theme.colors) {
          await browser.theme.update(theme);
        }
      }).catch(error => console.error("Helix theme update failed", error));
    });
    port.onDisconnect.addListener(() => {
      if (connection !== port) return;
      connection = null;
      retry = setTimeout(connect, 5000);
    });
  } catch (error) {
    console.error("Helix theme host unavailable", error);
    retry = setTimeout(connect, 5000);
  }
}
connect();

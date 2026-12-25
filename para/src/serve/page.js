// `para serve` puts this script into the pages it sends, never into a file
// of the site. It reloads the page after a build that wrote something, and
// shows a failed build's message in a strip until one succeeds.
(() => {
  const build = document.currentScript.dataset.build;
  let events, strip;

  const show = (error) => {
    strip?.remove();
    strip = undefined;
    if (!error) return;
    strip = document.createElement("pre");
    strip.id = "para-serve-error";
    strip.setAttribute("role", "alert");
    strip.tabIndex = 0;
    strip.textContent = "The last build failed. What it could not make is as it was.\n" + error;
    strip.style.cssText =
      "position:fixed;inset:auto 0 0 0;z-index:2147483647;margin:0;padding:.75rem 1rem;" +
      "max-height:40vh;overflow:auto;white-space:pre-wrap;overflow-wrap:anywhere;" +
      "font:14px/1.4 ui-monospace,monospace;text-align:start;" +
      "color:#fff;background:#8b0000;border-top:2px solid #fff";
    document.body.append(strip);
  };

  // open only while the page is seen: a browser gives a site six
  // connections, and each tab would hold one. The first message is the
  // state now, so nothing is missed in between.
  const listen = () => {
    events?.close();
    events = undefined;
    if (document.hidden) return;
    events = new EventSource("/.para/events");
    events.onmessage = (e) => {
      const [now, ...error] = e.data.split("\n");
      if (now === build) return show(error.join("\n"));
      events.close();
      location.reload();
    };
  };
  document.addEventListener("visibilitychange", listen);
  addEventListener("pageshow", (e) => e.persisted && listen());
  addEventListener("pagehide", () => events?.close());
  listen();
})();

// The notifications bell (on Settings): every button with class "as-notif-btn"
// turns this device's notifications on or off. One subscription per device
// covers every app (core/push.py).
(function () {
  const buttons = Array.from(document.querySelectorAll(".as-notif-btn"));
  if (!buttons.length) return;

  // Same gate base.html uses before registering the service worker at all -
  // there's nothing to subscribe to on localhost or without SW/Push support.
  const isLocal = ["localhost", "127.0.0.1"].includes(location.hostname);
  if (isLocal || !("serviceWorker" in navigator) || !("PushManager" in window) || !("Notification" in window)) {
    return;
  }

  function urlBase64ToUint8Array(base64String) {
    const padding = "=".repeat((4 - (base64String.length % 4)) % 4);
    const base64 = (base64String + padding).replace(/-/g, "+").replace(/_/g, "/");
    const raw = atob(base64);
    const output = new Uint8Array(raw.length);
    for (let i = 0; i < raw.length; i++) output[i] = raw.charCodeAt(i);
    return output;
  }

  function setState(subscribed) {
    buttons.forEach((btn) => {
      btn.textContent = subscribed ? "🔔" : "🔕";
      btn.title = subscribed ? "Notifications are on for this device - tap to turn them off" : "Turn on notifications for this device";
      btn.setAttribute("aria-label", btn.title);
      btn.dataset.subscribed = subscribed ? "1" : "0";
    });
  }

  function refreshState() {
    navigator.serviceWorker.ready
      .then((reg) => reg.pushManager.getSubscription())
      .then((sub) => {
        setState(!!sub);
        buttons.forEach((btn) => { btn.hidden = false; });
      })
      .catch(() => {});
  }

  function subscribe() {
    navigator.serviceWorker.ready
      .then((reg) =>
        fetch("/push/vapid-public-key")
          .then((r) => r.json())
          .then(({ key }) =>
            reg.pushManager.subscribe({
              userVisibleOnly: true,
              applicationServerKey: urlBase64ToUint8Array(key),
            })
          )
      )
      .then((sub) =>
        fetch("/push/subscribe", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(sub.toJSON()),
        })
      )
      .then(() => setState(true))
      .catch((err) => {
        console.error("push subscribe failed", err);
        alert("Couldn't turn on notifications: " + (err && err.message ? err.message : err));
      });
  }

  function unsubscribe() {
    navigator.serviceWorker.ready
      .then((reg) => reg.pushManager.getSubscription())
      .then((sub) => {
        if (!sub) return;
        const endpoint = sub.endpoint;
        return sub
          .unsubscribe()
          .then(() =>
            fetch("/push/unsubscribe", {
              method: "POST",
              headers: { "Content-Type": "application/json" },
              body: JSON.stringify({ endpoint }),
            })
          );
      })
      .then(() => setState(false))
      .catch((err) => console.error("push unsubscribe failed", err));
  }

  buttons.forEach((btn) => btn.addEventListener("click", () => {
    if (btn.dataset.subscribed === "1") {
      unsubscribe();
      return;
    }
    if (Notification.permission === "denied") {
      alert("Notifications are blocked for this app in your browser/OS settings.");
      return;
    }
    Notification.requestPermission().then((perm) => {
      if (perm === "granted") subscribe();
    });
  }));

  refreshState();
})();

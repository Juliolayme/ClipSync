/* Looks for a QR code with the camera, in browsers that can read one themselves. Nothing leaves the page. */
(function () {
  "use strict";
  const EVERY_MS = 200;
  let stream = null;
  let turn = 0; // Goes up with every start and stop, so that an old one notices that it is over.

  async function isAvailable() {
    try {
      return Boolean(navigator.mediaDevices?.getUserMedia) && typeof window.BarcodeDetector === "function"
        && (await window.BarcodeDetector.getSupportedFormats()).includes("qr_code");
    } catch (error) {
      return false;
    }
  }

  function stop(video) {
    turn++;
    for (const track of stream?.getTracks() ?? []) track.stop();
    stream = null;
    video.srcObject = null;
  }

  /** onCode gets what each code says. Throws when the camera cannot be opened. */
  async function start(video, onCode) {
    stop(video);
    const own = turn;
    const opened = await navigator.mediaDevices.getUserMedia({ video: { facingMode: "environment" }, audio: false });
    if (own !== turn) { // Stopped while the browser was still asking.
      for (const track of opened.getTracks()) track.stop();
      return false;
    }
    stream = opened;
    video.srcObject = opened;
    await video.play();
    const detector = new window.BarcodeDetector({ formats: ["qr_code"] });
    (async () => {
      while (own === turn) {
        try {
          const [code] = await detector.detect(video);
          if (code && own === turn) onCode(code.rawValue);
        } catch (error) {
          // No picture yet.
        }
        await new Promise((resolve) => setTimeout(resolve, EVERY_MS));
      }
    })();
    return true;
  }

  window.ClipCascadeShareScan = { isAvailable, start, stop };
})();

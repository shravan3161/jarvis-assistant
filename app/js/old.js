// Not a module, so that every browser can read it, however old. The app itself needs one of 2023 or later, such as Safari
// 16.4. An older one stops at the first line that it doesn't know, and would show "Starting" for ever. So would every
// browser when the connection drops while the app is loading for the first time: then this loads the page again.
(function () {
  function isNewEnough() {
    try {
      new RegExp("(?<!a)b");
      return CSS.supports("height", "1dvh") && CSS.supports("container-type", "inline-size")
        && CSS.supports("color", "color-mix(in oklab, red, blue)") && "timeout" in AbortSignal
        && "findLastIndex" in Array.prototype && "structuredClone" in window;
    } catch (error) {
      return false;
    }
  }

  function tell(state, hint) {
    document.getElementById("state").textContent = state;
    document.getElementById("hint").textContent = hint;
  }

  // The times at which the page has loaded itself again, so that it doesn't do that for ever
  function mayTryAgain() {
    try {
      var tries = JSON.parse(sessionStorage.getItem("loaded again") || "[]").filter(function (time) { return Date.now() - time < 60000; });
      if (tries.length >= 2) return false;
      sessionStorage.setItem("loaded again", JSON.stringify(tries.concat(Date.now())));
      return true;
    } catch (error) {
      return false;
    }
  }

  var hasFailed = false;
  function notLoaded() {
    if (hasFailed) return;
    hasFailed = true;
    if (navigator.onLine !== false && mayTryAgain()) {
      setTimeout(function () { location.reload(); }, 1500);
      return;
    }
    tell("Not fully loaded", "The connection was lost. Touch the orb to try again.");
    document.getElementById("ring").addEventListener("click", function () { location.reload(); });
    window.addEventListener("online", function () { location.reload(); });
  }

  if (!isNewEnough()) {
    tell("This browser is too old", "Update this device or its browser, then open Jarvis again.");
    return;
  }
  // It is enough that one of the files is missing: then none of them runs.
  window.addEventListener("error", function (event) {
    if (event.target && event.target.tagName === "SCRIPT") notLoaded();
  }, true);
  var style = document.querySelector("link[rel=stylesheet]");
  if (style && !style.sheet) notLoaded();
})();

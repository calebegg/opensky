const test = require("node:test");
const assert = require("node:assert/strict");
const Module = require("node:module");
const { EventEmitter } = require("node:events");

function makeImage(width, height, changed = []) {
  return {
    getSize: () => ({ width, height }),
    isEmpty: () => width === 0 || height === 0,
    crop({ x, y, width: w, height: h }) {
      const sub = changed.filter(
        ([px, py]) => px >= x && px < x + w && py >= y && py < y + h,
      );
      return makeImage(
        w,
        h,
        sub.map(([px, py]) => [px - x, py - y]),
      );
    },
    toBitmap() {
      const buf = Buffer.alloc(width * height * 4);
      for (const [px, py] of changed) {
        const idx = (py * width + px) * 4;
        if (idx >= 0 && idx + 2 < buf.length) buf[idx] = 200;
      }
      return buf;
    },
  };
}

function loadReview(t) {
  const originalLoad = Module._load;
  const reviewPath = require.resolve("../app/controls/review");
  delete require.cache[reviewPath];
  Module._load = function (request, parent, isMain) {
    if (request === "electron") {
      return {
        BrowserWindow: class {},
        ipcMain: new EventEmitter(),
        globalShortcut: { register: () => true, unregister() {} },
        screen: {
          getPrimaryDisplay: () => ({
            workArea: { x: 0, y: 0, width: 1440, height: 960 },
          }),
        },
        nativeImage: {
          createFromDataURL(url) {
            const { width, height, changed } = JSON.parse(
              url.slice("data:image/test,".length),
            );
            return makeImage(width, height, changed);
          },
        },
      };
    }
    return originalLoad.call(this, request, parent, isMain);
  };
  t.after(() => {
    delete require.cache[reviewPath];
    Module._load = originalLoad;
  });
  return require("../app/controls/review");
}

function encode(width, height, changed = []) {
  return "data:image/test," + JSON.stringify({ width, height, changed });
}

test("patchMatches ignores Opensky bar rectangle changes without allowing occluded clicks", (t) => {
  const { patchMatches } = loadReview(t);
  const base = encode(1440, 960, []);

  // Simulate an expanded 360x90 command bar at top-center (32,400 px > 2% of 1440x960)
  // changing text or disappearing between a background frame and pre-input check.
  const barChanged = [];
  for (let y = 12; y < 102; y++) {
    for (let x = 540; x < 900; x++) barChanged.push([x, y]);
  }
  const withBar = encode(1440, 960, barChanged);
  const barIgnore = [
    { x0: 534 / 1440, y0: 6 / 960, x1: 906 / 1440, y1: 108 / 960 },
  ];

  // Without ignore, bar pixels fail patchMatches; with barIgnore, type and distant click pass.
  assert.equal(patchMatches(base, withBar, { action: "type" }), false);
  assert.equal(
    patchMatches(base, withBar, { action: "type" }, { ignore: barIgnore }),
    true,
  );
  assert.equal(
    patchMatches(
      base,
      withBar,
      { action: "click", x: 500, y: 150 },
      { ignore: barIgnore },
    ),
    true,
  );

  // If the bar itself covers >50% of the click target crop, reject instead of clicking blindly.
  assert.equal(
    patchMatches(
      base,
      withBar,
      { action: "click", x: (720 / 1440) * 1000, y: (55 / 960) * 1000 },
      { ignore: barIgnore },
    ),
    false,
  );
});

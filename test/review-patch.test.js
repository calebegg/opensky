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

test("patchMatches allows modest whole-screen motion on type while rejecting large changes and click shifts", (t) => {
  const { patchMatches } = loadReview(t);
  const base = encode(1440, 960, []);

  // 500 changed pixels across a 1440x960 frame (~0.036% < 2%, > old 320px cap).
  const minor = [];
  for (let i = 0; i < 500; i++)
    minor.push([100 + (i % 50), 100 + Math.floor(i / 50)]);
  assert.equal(
    patchMatches(base, encode(1440, 960, minor), { action: "type" }),
    true,
  );

  // 30,000 changed pixels (> 2% of 1440x960) must fail.
  const major = [];
  for (let i = 0; i < 30000; i++)
    major.push([200 + (i % 200), 200 + Math.floor(i / 200)]);
  assert.equal(
    patchMatches(base, encode(1440, 960, major), { action: "type" }),
    false,
  );

  // 150 changed pixels inside a 240x108 click crop around center (720, 480) must still fail (> 78).
  const clickShift = [];
  for (let i = 0; i < 150; i++)
    clickShift.push([710 + (i % 15), 475 + Math.floor(i / 15)]);
  assert.equal(
    patchMatches(base, encode(1440, 960, clickShift), {
      action: "click",
      x: 500,
      y: 500,
    }),
    false,
  );
});

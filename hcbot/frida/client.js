// SPDX-License-Identifier: AGPL-3.0-or-later
// Frida gadget script: what the bot client itself does about the server's own states
// (build 25810808, image base 0x140000000). It reads memory only and calls no game function.
//
// Facts (sweep C text and the research findings 2026-12-06-client-take-over-check.md):
//   FUN_141026150 returns the game settings object; FUN_144870090 (place correction) and
//     FUN_144859cf0 read the correction limits from it at the LIMIT_FIELDS offsets. Observed.
//   FUN_144870090 applies each place correction with
//     FUN_142a230b0(client + 0xae0, float offset[4], name): name "ApplyCorrection" for the pull
//     of this step (a blended part of the gap, or the rest of the gap past the full-correction
//     distance) or "ApplyCorrectionSlowDownEnd" (the slow-down path). Observed.
//   FUN_14486e790 adds 1 to client +0x40c at each take-over (the client copies the server state
//     and replays its newer inputs). Observed. The field width (32 bits) is Inferred.
//   FUN_144859cf0 counts failed physical corrections at client +0x16d8 and snaps to the
//     server place at FailedCorrectionsBeforeSnap. Observed.
//   FUN_14486d870 is the local step (client in rcx); +0x1622 is the step counter. Observed.
//
// Lines (each starts with the pid; "?" = not readable):
//   LIMITS   utc_ms settings and the eight limits: at the first read and at each change.
//   PULL     utc_ms counter kind (apply = ApplyCorrection, slow_down_end =
//            ApplyCorrectionSlowDownEnd)
//            offset (the pull of this call, m) gap (client +0x16a0, server place minus the
//            predicted place, m) blend (+0x16b0).
//   TAKEOVER utc_ms counter takeovers (+0x40c) snap_fails (+0x16d8): at the first local step and
//            each time one of the two changes.

const IMAGE_BASE = ptr('0x140000000');
const GAME_IMAGE = 'NewWorld.exe';
const SETTINGS_GETTER = '0x141026150';
const APPLY_TRANSFORM_OFFSET = '0x142a230b0';
const LOCAL_STEP = '0x14486d870';
const PULL_NAMES = [
  { address: '0x14838bdb0', kind: 'apply' },
  { address: '0x14838bdc0', kind: 'slow_down_end' },
];
const LIMIT_FIELDS = [
  { name: 'threshold', offset: 0x2f0, kind: 'float' },
  { name: 'idle_vertical', offset: 0x2f4, kind: 'float' },
  { name: 'idle_horizontal', offset: 0x2f8, kind: 'float' },
  { name: 'per_missed_state', offset: 0x2fc, kind: 'float' },
  { name: 'max_missed_states', offset: 0x300, kind: 'int' },
  { name: 'full', offset: 0x304, kind: 'float' },
  { name: 'failed_before_snap', offset: 0x308, kind: 'int' },
  { name: 'physical_fraction', offset: 0x30c, kind: 'float' },
];
const CLIENT_STATE = 0xae0;
const CLIENT_TAKEOVERS = 0x40c;
const CLIENT_STEP_COUNTER = 0x1622;
const CLIENT_GAP = 0x16a0;
const CLIENT_GAP_BLEND = 0x16b0;
const CLIENT_SNAP_FAILS = 0x16d8;
const VECTOR_PARTS = 3;
const FLOAT_BYTES = 4;
const FLOAT_DECIMALS = 4;
const UNKNOWN = '?';
const WAIT_POLL_MS = 1000;
/// The time from the first mapping of the image to the hooks, so the image is fully loaded.
const SETTLE_MS = 15000;
const LIMITS_READ_INTERVAL_MS = 5000;

let logFile = null;
let base = null;
let localClient = null;
let lastTakeoverText = null;

const at = (address) => base.add(ptr(address).sub(IMAGE_BASE));

function log(line) {
  console.log(line);
  if (logFile !== null) {
    logFile.write(`${Process.id} ${line}\n`);
    logFile.flush();
  }
}

function readOrUnknown(read) {
  try {
    return read();
  } catch (error) {
    return UNKNOWN;
  }
}

const floatText = (pointer) => readOrUnknown(() => pointer.readFloat().toFixed(FLOAT_DECIMALS));
const vectorText = (pointer) => Array.from({ length: VECTOR_PARTS },
  (_, part) => floatText(pointer.add(part * FLOAT_BYTES))).join(',');
const u16Text = (pointer) => readOrUnknown(() => String(pointer.readU16()));
const s32Text = (pointer) => readOrUnknown(() => String(pointer.readS32()));
const u32Text = (pointer) => readOrUnknown(() => String(pointer.readU32()));

/// The lowest mapping of the game image (the gadget sees it only as a file mapping).
function mappedImageBase() {
  const row = File.readAllText('/proc/self/maps').split('\n').find((line) => line.includes(GAME_IMAGE));
  return row === undefined ? null : ptr(`0x${row.split('-')[0]}`);
}

function watchLimits(settings) {
  let lastText = null;
  const read = () => {
    const text = LIMIT_FIELDS.map((field) => {
      const pointer = settings.add(field.offset);
      return `${field.name}=${field.kind === 'float' ? floatText(pointer) : s32Text(pointer)}`;
    }).join(' ');
    if (text !== lastText) {
      lastText = text;
      log(`LIMITS utc_ms=${Date.now()} settings=${settings} ${text}`);
    }
  };
  read();
  setInterval(read, LIMITS_READ_INTERVAL_MS);
}

/// Hooks the settings getter until it returns the settings object once.
function hookSettingsGetter() {
  let found = false;
  const listener = Interceptor.attach(at(SETTINGS_GETTER), {
    onLeave(settings) {
      if (found || settings.isNull()) return;
      found = true;
      const kept = ptr(settings);
      setTimeout(() => {
        listener.detach();
        watchLimits(kept);
      }, 0);
    },
  });
}

function onLocalStep(client) {
  localClient = client;
  const text = `takeovers=${u32Text(client.add(CLIENT_TAKEOVERS))}`
    + ` snap_fails=${s32Text(client.add(CLIENT_SNAP_FAILS))}`;
  if (text === lastTakeoverText) return;
  lastTakeoverText = text;
  log(`TAKEOVER utc_ms=${Date.now()} counter=${u16Text(client.add(CLIENT_STEP_COUNTER))} ${text}`);
}

function onPull(client, offset, kind) {
  log(`PULL utc_ms=${Date.now()} counter=${u16Text(client.add(CLIENT_STEP_COUNTER))} kind=${kind}`
    + ` offset=${vectorText(offset)} gap=${vectorText(client.add(CLIENT_GAP))}`
    + ` blend=${floatText(client.add(CLIENT_GAP_BLEND))}`);
}

function hookCorrections() {
  const pullNames = PULL_NAMES.map((name) => ({ pointer: at(name.address), kind: name.kind }));
  Interceptor.attach(at(LOCAL_STEP), {
    onEnter() {
      this.client = this.context.rcx;
    },
    onLeave() {
      onLocalStep(this.client);
    },
  });
  Interceptor.attach(at(APPLY_TRANSFORM_OFFSET), {
    onEnter() {
      const name = pullNames.find((candidate) => candidate.pointer.equals(this.context.r8));
      if (name === undefined || localClient === null) return;
      const client = this.context.rcx.sub(CLIENT_STATE);
      if (client.equals(localClient)) onPull(client, this.context.rdx, name.kind);
    },
  });
}

function waitForImage(firstSeenMs) {
  const mapped = mappedImageBase();
  if (mapped === null) {
    setTimeout(() => waitForImage(null), WAIT_POLL_MS);
    return;
  }
  const seenMs = firstSeenMs ?? Date.now();
  if (Date.now() - seenMs < SETTLE_MS) {
    setTimeout(() => waitForImage(seenMs), WAIT_POLL_MS);
    return;
  }
  base = mapped;
  const range = Process.findRangeByAddress(at(LOCAL_STEP));
  if (range === null || !range.protection.includes('x')) {
    setTimeout(() => waitForImage(seenMs), WAIT_POLL_MS);
    return;
  }
  hookSettingsGetter();
  hookCorrections();
}

rpc.exports = {
  init(stage, parameters) {
    logFile = parameters.log ? new File(parameters.log, 'a') : null;
    waitForImage(null);
  },
};

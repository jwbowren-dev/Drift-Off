"use strict";
const fs = require("node:fs");
const path = require("node:path");
const { spawn } = require("node:child_process");
const net = require("node:net");
const crypto = require("node:crypto");

const ACTION = "com.driftoff.timer.start";
const HOUR_ACTION = "com.driftoff.timer.hour";
const recent = new Map();
const flag = (name) => process.argv[process.argv.indexOf(name) + 1];
const port = flag("-port");
const uuid = flag("-pluginUUID");
const registerEvent = flag("-registerEvent");
if (!/^\d{1,5}$/.test(port || "") || !uuid || !registerEvent) process.exit(1);
const socket = net.connect(Number(port), "127.0.0.1");
let buffer = Buffer.alloc(0), ready = false;
function sendFrame(opcode, payload) {
  const body = Buffer.from(payload);
  const header = Buffer.alloc(body.length < 126 ? 6 : 8);
  header[0] = 0x80 | opcode;
  header[1] = (body.length < 126 ? body.length : 126) | 0x80;
  let offset = 2;
  if (body.length >= 126) { header.writeUInt16BE(body.length, 2); offset = 4; }
  const mask = crypto.randomBytes(4);
  mask.copy(header, offset);
  for (let i = 0; i < body.length; i++) body[i] ^= mask[i % 4];
  socket.write(Buffer.concat([header, body]));
}
function sendJson(value) { sendFrame(1, JSON.stringify(value)); }
const send = (event, context) => sendJson({ event, context });
socket.on("connect", () => {
  const key = crypto.randomBytes(16).toString("base64");
  socket.write(`GET / HTTP/1.1\r\nHost: 127.0.0.1:${port}\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Key: ${key}\r\nSec-WebSocket-Version: 13\r\n\r\n`);
});
socket.on("error", () => process.exit(1));
socket.on("data", chunk => {
  buffer = Buffer.concat([buffer, chunk]);
  if (!ready) {
    const end = buffer.indexOf("\r\n\r\n");
    if (end < 0) return;
    if (!buffer.subarray(0, end).toString().startsWith("HTTP/1.1 101")) return socket.destroy();
    buffer = buffer.subarray(end + 4);
    ready = true;
    sendJson({ event: registerEvent, uuid });
  }
  while (buffer.length >= 2) {
    let length = buffer[1] & 127, offset = 2;
    if (length === 126) { if (buffer.length < 4) return; length = buffer.readUInt16BE(2); offset = 4; }
    if (length === 127) return socket.destroy();
    if (buffer.length < offset + length) return;
    const opcode = buffer[0] & 15;
    const payload = buffer.subarray(offset, offset + length);
    buffer = buffer.subarray(offset + length);
    if (opcode === 1) void onMessage(payload.toString());
    else if (opcode === 9) sendFrame(10, payload);
    else if (opcode === 8) return socket.end();
  }
});

function executable(settings) {
  const selected = typeof settings.exePath === "string" ? settings.exePath.trim() : "";
  if (selected) return selected;
  const pointer = path.join(process.env.LOCALAPPDATA || "", "DriftOffTimer", "streamdeck-app-path.txt");
  try {
    const discovered = fs.readFileSync(pointer, "utf8").trim();
    if (discovered) return discovered;
  } catch { /* The standard release path remains available before first launch. */ }
  return "";
}
function compatibleExecutable(exe) {
  try {
    const marker = path.join(process.env.LOCALAPPDATA, "DriftOffTimer", "streamdeck-app-capability.json");
    const capability = JSON.parse(fs.readFileSync(marker, "utf8"));
    if (capability.protocol !== 2 || !/^[0-9a-f]{64}$/.test(capability.sha256)) return false;
    const digest = crypto.createHash("sha256").update(fs.readFileSync(exe)).digest("hex");
    return crypto.timingSafeEqual(Buffer.from(digest, "hex"), Buffer.from(capability.sha256, "hex"));
  } catch { return false; }
}
async function start(settings, action) {
  const minutes = Number(settings.minutes ?? (action === HOUR_ACTION ? 60 : 30));
  if (!Number.isInteger(minutes) || minutes < 1 || minutes > 1440) return false;
  const exe = executable(settings);
  if (!path.isAbsolute(exe) || path.extname(exe).toLowerCase() !== ".exe" || !fs.existsSync(exe) || !process.env.LOCALAPPDATA || !compatibleExecutable(exe)) return false;
  return new Promise(resolve => {
    let settled = false;
    const requestId = crypto.randomBytes(16).toString("hex");
    // Allow the app two seconds to finish and write its acknowledgement.
    const expiresAt = Date.now() + 18000;
    const ack = path.join(process.env.LOCALAPPDATA, "DriftOffTimer", `streamdeck-ack-${requestId}.txt`);
    const finish = ok => {
      if (settled) return;
      settled = true;
      clearInterval(poll);
      clearTimeout(deadline);
      try { fs.rmSync(ack); } catch { /* The app may not have written an acknowledgement. */ }
      resolve(ok);
    };
    let poll, deadline;
    try {
      const child = spawn(exe, ["--stream-deck-start-minutes", String(minutes), "--stream-deck-request-id", requestId, "--stream-deck-deadline-ms", String(expiresAt)], {
        cwd: path.dirname(exe), detached: true, stdio: "ignore", windowsHide: false, shell: false
      });
      child.on("error", () => finish(false));
      child.on("exit", code => { if (code !== 0) finish(false); });
      child.unref();
      poll = setInterval(() => {
        try {
          const answer = fs.readFileSync(ack, "ascii");
          if (answer === "OK") finish(true);
          else if (answer === "NO") finish(false);
        } catch { /* Startup is still in progress. */ }
      }, 100);
      deadline = setTimeout(() => finish(false), 20000);
    } catch { finish(false); }
  });
}
async function onMessage(data) {
  let message;
  try { message = JSON.parse(data); } catch { return; }
  if (message.event !== "keyDown" || ![ACTION, HOUR_ACTION].includes(message.action)) return;
  const now = Date.now();
  if (now - (recent.get(message.context) || 0) < 1500) return;
  recent.set(message.context, now);
  send(await start(message.payload?.settings || {}, message.action) ? "showOk" : "showAlert", message.context);
}

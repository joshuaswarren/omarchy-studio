// Bitwig controller script: a monitored audio track, and the prompt-to-CLAP
// plugin inserted on it on request, through Bitwig's own insertCLAPDevice API.
// The broken BitwigPluginHost command line is not involved.
//
// Install as "~/Bitwig Studio/Controller Scripts/G20HostLoad.control.js" and add
// "omarchy-studio / G20 Host Load" once under Settings > Controllers.
// HL_STATE is polled for "dry" (nothing inserted yet), "wet" (insert the CLAP);
// every step is appended to HL_LOG.
loadAPI(18);
host.setShouldFailOnDeprecatedUse(true);
host.defineController("omarchy-studio", "G20 Host Load", "1.0", "6d1f6e0a-52b2-4c57-9f0c-0a1be1a6c920", "omarchy-studio");

var Files = Java.type("java.nio.file.Files");
var Paths = Java.type("java.nio.file.Paths");
var Append = Java.type("java.nio.file.StandardOpenOption");
var env = Java.type("java.lang.System").getenv();
var logPath = Paths.get(env.get("HL_LOG"));
var statePath = Paths.get(env.get("HL_STATE"));
var application, track, device, last;

function say() {
  var row = [new Date().toISOString().replace(/\.\d+Z/, "Z")].concat(Array.prototype.slice.call(arguments));
  Files.writeString(logPath, row.join("\t") + "\n", Append.CREATE, Append.APPEND);
  host.println(row.join(" "));
}

function init() {
  application = host.createApplication();
  application.hasActiveEngine().markInterested();
  track = host.createCursorTrack("g20", "G20", 0, 0, true);
  [track.name(), track.trackType(), track.arm(), track.monitorMode()].forEach(function (v) { v.markInterested(); });
  device = track.createCursorDevice("g20dev", "G20 device", 0, CursorDeviceFollowMode.LAST_DEVICE);
  [device.exists(), device.name(), device.isEnabled(), device.isPlugin()].forEach(function (v) { v.markInterested(); });
  say("bitwig", host.getHostVersion(), "api=" + host.getHostApiVersion());
  waitForEngine();
}

// The script starts before the audio device does; without an engine the new
// track gets no hardware input and cannot be armed.
function waitForEngine() {
  if (application.hasActiveEngine().get()) {
    host.scheduleTask(setup, 1000);
  } else {
    application.activateEngine();
    host.scheduleTask(waitForEngine, 1000);
  }
}

function setup() {
  application.createAudioTrack(0);
  host.scheduleTask(function () {
    track.selectFirst();
    host.scheduleTask(function () {
      track.arm().set(true);
      track.monitorMode().set("ON");
      host.scheduleTask(function () {
        say("track", track.name().get(), track.trackType().get(), "arm=" + track.arm().get(),
          "monitor=" + track.monitorMode().get(), "engine=" + application.hasActiveEngine().get());
        say("READY");
        poll();
      }, 1000);
    }, 1000);
  }, 1000);
}

function poll() {
  var want = Files.readString(statePath).trim();
  if (want !== last) {
    last = want;
    if (want === "wet") {
      track.endOfDeviceChainInsertionPoint().insertCLAPDevice("org.faust.g20host");
      host.scheduleTask(function () {
        say("inserted", "exists=" + device.exists().get(), device.name().get(),
          "plugin=" + device.isPlugin().get(), "enabled=" + device.isEnabled().get());
        say("STATE", want);
      }, 4000);
    } else {
      say("STATE", want);
    }
  }
  host.scheduleTask(poll, 200);
}

function exit() {
  say("EXIT");
}

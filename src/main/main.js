const { app, BrowserWindow, ipcMain } = require("electron");
const { spawn } = require("child_process");
const fs = require("fs");
const http = require("http");
const path = require("path");

let mainWindow = null;
let telemetryProcess = null;
let ownsTelemetryProcess = false;
let isQuitting = false;

const TELEMETRY_HOST = "127.0.0.1";
const TELEMETRY_PORT = 8765;

function checkTelemetryServer(timeoutMs = 600) {
  return new Promise((resolve) => {
    const request = http.get(
      `http://${TELEMETRY_HOST}:${TELEMETRY_PORT}/health`,
      (response) => {
        response.resume();
        resolve(response.statusCode === 200);
      }
    );

    request.setTimeout(timeoutMs, () => {
      request.destroy();
      resolve(false);
    });
    request.on("error", () => resolve(false));
  });
}

function sleep(ms) {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

function getLocalEnvironmentPath(appRoot) {
  return app.isPackaged
    ? path.join(app.getPath("userData"), ".env")
    : path.join(appRoot, ".env");
}

function loadLocalEnvironment(appRoot) {
  const envPath = getLocalEnvironmentPath(appRoot);

  // Keep secrets in a per-user config file, never in the packaged app.
  // Existing process environment values always take precedence.
  try {
    const contents = fs.readFileSync(envPath, "utf8");
    for (const line of contents.split(/\r?\n/)) {
      const match = line.match(/^\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*?)\s*$/);
      if (!match || Object.prototype.hasOwnProperty.call(process.env, match[1])) continue;
      let value = match[2];
      if ((value.startsWith('"') && value.endsWith('"')) ||
          (value.startsWith("'") && value.endsWith("'"))) {
        value = value.slice(1, -1);
      } else {
        value = value.replace(/\s+#.*$/, "");
      }
      process.env[match[1]] = value;
    }
  } catch (error) {
    if (error.code !== "ENOENT") console.warn("[Visyst] Could not read local configuration:", error.message);
  }
  process.env.VISYST_ENV_FILE = envPath;
  return envPath;
}

async function ensureTelemetryServer() {
  if (await checkTelemetryServer()) {
    console.info("[Visyst] Reusing the existing local telemetry server.");
    return;
  }

  const appRoot = path.resolve(__dirname, "..", "..");
  const envPath = loadLocalEnvironment(appRoot);
  const runtimeDir = app.isPackaged
    ? path.join(process.resourcesPath, "agent", "visyst-agent")
    : path.join(appRoot, "agent", "runtime");
  const pythonExecutable = app.isPackaged
    ? path.join(runtimeDir, "visyst-agent.exe")
    : path.join(runtimeDir, ".venv", "Scripts", "python.exe");
  const serverScript = path.join(runtimeDir, "server.py");

  if (!fs.existsSync(pythonExecutable) || (!app.isPackaged && !fs.existsSync(serverScript))) {
    console.error("[Visyst] Local telemetry runtime is missing. Reinstall Visyst or complete the Python runtime setup.");
    return;
  }

  const args = app.isPackaged
    ? ["--host", TELEMETRY_HOST, "--port", String(TELEMETRY_PORT)]
    : [serverScript, "--host", TELEMETRY_HOST, "--port", String(TELEMETRY_PORT)];
  if (process.env.VISYST_LHM_URL) args.push("--lhm-url", process.env.VISYST_LHM_URL);

  try {
    telemetryProcess = spawn(pythonExecutable, args, {
      cwd: runtimeDir,
      env: { ...process.env, VISYST_ENV_FILE: envPath },
      windowsHide: true,
      stdio: ["ignore", "pipe", "pipe"],
    });
    ownsTelemetryProcess = true;
    telemetryProcess.stdout.on("data", (chunk) => console.info("[Visyst telemetry]", chunk.toString().trimEnd()));
    telemetryProcess.stderr.on("data", (chunk) => console.info("[Visyst telemetry]", chunk.toString().trimEnd()));
    telemetryProcess.on("error", (error) => console.error("[Visyst] Failed to start telemetry runtime:", error));
    telemetryProcess.on("exit", (code, signal) => {
      console.info(`[Visyst] Telemetry runtime exited (code=${code}, signal=${signal}).`);
      telemetryProcess = null;
      ownsTelemetryProcess = false;
    });
    for (let attempt = 0; attempt < 40; attempt += 1) {
      if (await checkTelemetryServer()) {
        console.info("[Visyst] Local telemetry server is ready.");
        return;
      }
      if (isQuitting || !telemetryProcess) return;
      await sleep(250);
    }
    console.error("[Visyst] Telemetry runtime did not become ready within 10 seconds.");
  } catch (error) {
    console.error("[Visyst] Could not launch telemetry runtime:", error);
  }
}

function stopTelemetryServer() {
  if (ownsTelemetryProcess && telemetryProcess && !telemetryProcess.killed) {
    telemetryProcess.kill();
  }
}

function createWindow() {
  mainWindow = new BrowserWindow({
    width: 880,
    height: 360,
    minWidth: 480,
    minHeight: 120,
    resizable: true,
    frame: false,
    transparent: false,
    alwaysOnTop: true,
    backgroundColor: "#ffffff",
    webPreferences: {
      preload: path.join(__dirname, "..", "preload", "preload.js"),
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: true,
    },
  });

  mainWindow.loadFile(path.join(__dirname, "..", "renderer", "index.html"));

  mainWindow.on("closed", () => {
    mainWindow = null;
  });
}

ipcMain.on("visyst:close-window", () => {
  if (mainWindow) mainWindow.close();
});

ipcMain.on("visyst:minimize-window", () => {
  if (mainWindow) mainWindow.minimize();
});

ipcMain.on("visyst:resize-window", (event, contentHeight) => {
  if (!mainWindow) return;
  const [width] = mainWindow.getSize();
  const height = Math.max(1, Math.round(contentHeight));
  mainWindow.setSize(width, height);
});

ipcMain.handle("visyst:save-settings", async (event, settings) => {
  if (!mainWindow || event.sender.id !== mainWindow.webContents.id) {
    throw new Error("Settings can only be saved from the Visyst window.");
  }
  if (!settings || typeof settings !== "object" || Array.isArray(settings)) {
    throw new Error("Invalid settings payload.");
  }

  const values = {};
  const groqApiKey = typeof settings.groqApiKey === "string" ? settings.groqApiKey.trim() : "";
  const lhmUrl = typeof settings.lhmUrl === "string" ? settings.lhmUrl.trim() : "";

  if (groqApiKey) {
    if (groqApiKey.length < 20 || groqApiKey.length > 512 || /[\\r\\n]/.test(groqApiKey)) {
      throw new Error("The Groq API key format looks invalid. Check the key and try again.");
    }
    values.GROQ_API_KEY = groqApiKey;
  }

  if (lhmUrl) {
    let parsed;
    try {
      parsed = new URL(lhmUrl);
    } catch (error) {
      throw new Error("Enter a valid LibreHardwareMonitor JSON URL.");
    }
    if (parsed.protocol !== "http:" || parsed.username || parsed.password || /[\\r\\n]/.test(lhmUrl)) {
      throw new Error("Use an HTTP URL without username or password, for example http://localhost:8085/data.json.");
    }
    values.VISYST_LHM_URL = parsed.toString();
  }

  if (Object.keys(values).length === 0) {
    throw new Error("Enter a Groq API key or LibreHardwareMonitor URL before saving.");
  }

  const appRoot = path.resolve(__dirname, "..", "..");
  const envPath = getLocalEnvironmentPath(appRoot);
  fs.mkdirSync(path.dirname(envPath), { recursive: true });

  let lines = [];
  try {
    lines = fs.readFileSync(envPath, "utf8").split(/\\r?\\n/);
  } catch (error) {
    if (error.code !== "ENOENT") throw error;
  }

  for (const [key, value] of Object.entries(values)) {
    const expression = new RegExp("^\\\\s*(?:export\\\\s+)?" + key + "\\\\s*=");
    const index = lines.findIndex((line) => expression.test(line));
    const replacement = key + "=" + value;
    if (index >= 0) lines[index] = replacement;
    else lines.push(replacement);
  }

  const temporaryPath = envPath + ".tmp";
  fs.writeFileSync(temporaryPath, lines.join("\\n").replace(/\\n+$/, "") + "\\n", {
    encoding: "utf8",
    mode: 0o600,
  });
  fs.renameSync(temporaryPath, envPath);

  // The Python telemetry child reads this file at startup. Relaunching applies
  // Groq and the LHM URL without exposing the key to renderer-side storage.
  setTimeout(() => {
    app.relaunch();
    app.exit(0);
  }, 450);

  return { success: true, restarting: true };
});


app.whenReady().then(() => {
  createWindow();
  void ensureTelemetryServer();
});

app.on("before-quit", () => {
  isQuitting = true;
  stopTelemetryServer();
});

app.on("window-all-closed", () => {
  if (process.platform !== "darwin") app.quit();
});

app.on("activate", () => {
  if (BrowserWindow.getAllWindows().length === 0) createWindow();
});

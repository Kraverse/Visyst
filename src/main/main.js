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

function loadLocalEnvironment(appRoot) {
  const envPath = app.isPackaged
    ? path.join(app.getPath("userData"), ".env")
    : path.join(appRoot, ".env");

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

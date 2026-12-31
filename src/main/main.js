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

async function ensureTelemetryServer() {
  // Reuse a server that the user started manually instead of creating a
  // second process that would collide on port 8765.
  if (await checkTelemetryServer()) {
    console.info("[Visyst] Reusing the existing local telemetry server.");
    return;
  }

  const appRoot = path.resolve(__dirname, "..", "..");
  const runtimeDir = path.join(appRoot, "agent", "runtime");
  const pythonExecutable = path.join(
    runtimeDir,
    ".venv",
    "Scripts",
    "python.exe"
  );
  const serverScript = path.join(runtimeDir, "server.py");

  if (!fs.existsSync(pythonExecutable) || !fs.existsSync(serverScript)) {
    console.error(
      "[Visyst] Local telemetry server was not started. " +
      "Run the Python runtime setup, or start server.py manually."
    );
    return;
  }

  const args = [
    serverScript,
    "--host",
    TELEMETRY_HOST,
    "--port",
    String(TELEMETRY_PORT),
  ];

  // LHM's address can differ between computers and networks. Set this
  // environment variable when starting Visyst; never hardcode a LAN IP.
  if (process.env.VISYST_LHM_URL) {
    args.push("--lhm-url", process.env.VISYST_LHM_URL);
  }

  try {
    telemetryProcess = spawn(pythonExecutable, args, {
      cwd: runtimeDir,
      windowsHide: true,
      stdio: ["ignore", "pipe", "pipe"],
    });
    ownsTelemetryProcess = true;

    telemetryProcess.stdout.on("data", (chunk) => {
      console.info("[Visyst telemetry]", chunk.toString().trimEnd());
    });
    telemetryProcess.stderr.on("data", (chunk) => {
      console.info("[Visyst telemetry]", chunk.toString().trimEnd());
    });
    telemetryProcess.on("error", (error) => {
      console.error("[Visyst] Failed to start telemetry server:", error);
    });
    telemetryProcess.on("exit", (code, signal) => {
      console.info(
        `[Visyst] Telemetry server exited (code=${code}, signal=${signal}).`
      );
      telemetryProcess = null;
      ownsTelemetryProcess = false;
    });

    // Give Uvicorn time to bind the loopback port. The renderer independently
    // retries its WebSocket connection if startup takes longer.
    for (let attempt = 0; attempt < 40; attempt += 1) {
      if (await checkTelemetryServer()) {
        console.info("[Visyst] Local telemetry server is ready.");
        return;
      }
      if (isQuitting || !telemetryProcess) return;
      await sleep(250);
    }

    console.error("[Visyst] Telemetry server did not become ready within 10 seconds.");
  } catch (error) {
    console.error("[Visyst] Could not launch the telemetry server:", error);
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

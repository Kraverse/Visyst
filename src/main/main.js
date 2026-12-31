const { app, BrowserWindow, ipcMain } = require("electron");
const path = require("path");

let mainWindow = null;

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

app.whenReady().then(createWindow);

app.on("window-all-closed", () => {
  if (process.platform !== "darwin") app.quit();
});

app.on("activate", () => {
  if (BrowserWindow.getAllWindows().length === 0) createWindow();
});

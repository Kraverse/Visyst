const { contextBridge, ipcRenderer } = require("electron");

contextBridge.exposeInMainWorld("visyst", {
  closeWindow: () => ipcRenderer.send("visyst:close-window"),
  minimizeWindow: () => ipcRenderer.send("visyst:minimize-window"),
  resizeWindow: (height) => ipcRenderer.send("visyst:resize-window", height),
  saveSettings: (settings) => ipcRenderer.invoke("visyst:save-settings", settings),
});

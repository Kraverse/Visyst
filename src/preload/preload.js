const { contextBridge, ipcRenderer } = require("electron");

contextBridge.exposeInMainWorld("visyst", {
  closeWindow: () => ipcRenderer.send("visyst:close-window"),
  minimizeWindow: () => ipcRenderer.send("visyst:minimize-window"),
});

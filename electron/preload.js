const { contextBridge, ipcRenderer } = require('electron');

contextBridge.exposeInMainWorld('electronAPI', {
  saveFile: (path, content) => ipcRenderer.invoke('save-file', { path, content }),
  readFile: (path) => ipcRenderer.invoke('read-file', path),
  listFiles: (folder) => ipcRenderer.invoke('list-files', folder),
  sendInstruction: (message, folder) => ipcRenderer.invoke('send-instruction', { message, folder }),
  onInstruction: (callback) => ipcRenderer.on('instruction', callback)
});

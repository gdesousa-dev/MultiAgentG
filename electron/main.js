const { app, BrowserWindow, ipcMain } = require('electron');
const { spawn } = require('child_process');
const path = require('path');
const fs = require('fs');

let mainWindow;
let pythonProcess;
let serverProcess;

function createWindow() {
  mainWindow = new BrowserWindow({
    width: 1400,
    height: 900,
    minWidth: 1000,
    minHeight: 600,
    webPreferences: {
      preload: path.join(__dirname, 'preload.js'),
      contextIsolation: true,
      nodeIntegration: false,
      webSecurity: false
    },
    icon: path.join(__dirname, '../assets/icon.png')
  });

  // Cargar la UI
  const uiPath = path.join(__dirname, '../src/multiagentg/ui/static/index.html');
  if (fs.existsSync(uiPath)) {
    mainWindow.loadFile(uiPath);
  } else {
    // Si no existe, crear un servidor local
    startServer().then(() => {
      mainWindow.loadURL('http://127.0.0.1:8082');
    });
  }

  mainWindow.on('closed', () => {
    cleanup();
  });
}

function startServer() {
  return new Promise((resolve, reject) => {
    const repoPath = path.join(__dirname, '..');

    // Iniciar servidor Python
    serverProcess = spawn('python', ['-m', 'uv', 'run', 'mag', 'server'], {
      cwd: repoPath,
      shell: true
    });

    serverProcess.stdout.on('data', (data) => {
      console.log(`Server: ${data}`);
      if (data.includes('Uvicorn running')) {
        resolve();
      }
    });

    serverProcess.stderr.on('data', (data) => {
      console.error(`Server Error: ${data}`);
    });

    // Iniciar agente autónomo
    pythonProcess = spawn('python', [
      'scripts/autonomous_agent_v2.py',
      '--loop',
      '--interval', '120',
      '--test-dir', 'D:\\test-web'
    ], {
      cwd: repoPath,
      shell: true
    });

    pythonProcess.stdout.on('data', (data) => {
      console.log(`Agent: ${data}`);
    });

    pythonProcess.stderr.on('data', (data) => {
      console.error(`Agent Error: ${data}`);
    });

    // Esperar un poco para que el servidor arranque
    setTimeout(() => {
      mainWindow.loadURL('http://127.0.0.1:8082');
      resolve();
    }, 3000);
  });
}

function cleanup() {
  if (pythonProcess) {
    pythonProcess.kill();
  }
  if (serverProcess) {
    serverProcess.kill();
  }
}

app.whenReady().then(() => {
  createWindow();

  app.on('activate', () => {
    if (BrowserWindow.getAllWindows().length === 0) {
      createWindow();
    }
  });
});

app.on('window-all-closed', () => {
  if (process.platform !== 'darwin') {
    app.quit();
  }
});

app.on('before-quit', () => {
  cleanup();
});

// IPC handlers para comunicación con la UI
ipcMain.handle('save-file', async (event, { path, content }) => {
  try {
    fs.writeFileSync(path, content, 'utf-8');
    return { success: true };
  } catch (error) {
    return { success: false, error: error.message };
  }
});

ipcMain.handle('read-file', async (event, path) => {
  try {
    const content = fs.readFileSync(path, 'utf-8');
    return { success: true, content };
  } catch (error) {
    return { success: false, error: error.message };
  }
});

ipcMain.handle('list-files', async (event, folder) => {
  try {
    const files = [];
    const items = fs.readdirSync(folder, { withFileTypes: true });

    for (const item of items) {
      files.push({
        name: item.name,
        path: path.join(folder, item.name),
        type: item.isDirectory() ? 'folder' : 'file'
      });
    }

    return { success: true, files: files.sort((a, b) => {
      if (a.type === b.type) return a.name.localeCompare(b.name);
      return a.type === 'folder' ? -1 : 1;
    })};
  } catch (error) {
    return { success: false, error: error.message };
  }
});

ipcMain.handle('send-instruction', async (event, { message, folder }) => {
  try {
    const instructionsFile = path.join(folder, 'INSTRUCCIONES.md');
    const timestamp = new Date().toISOString();
    const content = `# Instrucción ${timestamp}\n\n${message}\n`;
    fs.writeFileSync(instructionsFile, content, 'utf-8');
    return { success: true };
  } catch (error) {
    return { success: false, error: error.message };
  }
});

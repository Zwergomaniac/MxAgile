// Installed as .github/extensions/mxagile-native/extension.mjs.
// No SDK reader or forwarding process may share the native RPC streams.
import { spawn } from 'node:child_process';
import { dirname, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

export function launchNativeHost(root, entry = resolve(root, '.mxagile/tools/copilot_native_host.py')) {
    const child = spawn('python', ['-E', '-B', entry, '--project-root', root],
        { stdio: ['inherit', 'inherit', 'inherit'], windowsHide: true });
    for (const stream of [process.stdin, process.stdout, process.stderr]) stream.destroy();
    for (const signal of ['SIGTERM', 'SIGINT']) process.on(signal, () => child.kill());
    child.on('error', () => process.exit(2));
    child.on('exit', (code) => process.exit(code ?? 2));
    return child;
}

// A trusted operator extension can import the transport and explicitly launch its
// existing typed scope issuer. Never discover an issuer from tool args or JSON.
if (process.env.EXTENSION_PATH && resolve(process.env.EXTENSION_PATH) === fileURLToPath(import.meta.url)) {
    const root = resolve(dirname(fileURLToPath(import.meta.url)), '../../..');
    launchNativeHost(root);
}

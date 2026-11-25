import fs from 'node:fs';
import path from 'node:path';
import os from 'node:os';
import { createHash } from 'node:crypto';
import { fileURLToPath } from 'node:url';
const root = path.dirname(fileURLToPath(import.meta.url));
export const extensionPath = path.join(root, 'extension');
export function install(profile) {
  const home = os.homedir();
  if (!['darwin', 'linux'].includes(process.platform))
    throw new Error('首版 host 安装器支持 macOS/Linux');
  const chromeDir =
    process.platform === 'darwin'
      ? 'Library/Application Support/Google/Chrome'
      : '.config/google-chrome';
  const dir = path.join(profile || path.join(home, chromeDir), 'NativeMessagingHosts');
  const id = createHash('sha256')
    .update(
      Buffer.from(
        JSON.parse(fs.readFileSync(path.join(extensionPath, 'manifest.json'))).key,
        'base64',
      ),
    )
    .digest('hex')
    .slice(0, 32)
    .replace(/[0-9a-f]/g, (ch) => String.fromCharCode(97 + parseInt(ch, 16)));
  const name = 'org.customskills.api_debug';
  fs.mkdirSync(dir, { recursive: true });
  const launcher = path.resolve(dir, `${name}.sh`);
  const quote = (s) => "'" + s.replaceAll("'", "'\\''") + "'";
  const files = [
    [
      launcher,
      `#!/bin/sh\nexec ${quote(process.execPath)} ${quote(path.join(root, 'host.mjs'))}\n`,
      0o700,
    ],
    [
      path.resolve(dir, `${name}.json`),
      JSON.stringify(
        {
          name,
          description: 'Custom Skills API Debug',
          path: launcher,
          type: 'stdio',
          allowed_origins: [`chrome-extension://${id}/`],
        },
        null,
        2,
      ) + '\n',
      0o600,
    ],
  ];
  for (const [file, data, mode] of files) {
    const tmp = file + `.${process.pid}.tmp`;
    fs.writeFileSync(tmp, data, { mode, flag: 'wx' });
    fs.renameSync(tmp, file);
  }
  console.log(`已注册 host：${dir}\n加载已解压的扩展：${extensionPath}\n扩展 ID：${id}`);
}

import { createConnection } from 'node:net';
import { lstatSync, mkdirSync } from 'node:fs';
import { endianness } from 'node:os';
const dir = `/tmp/custom-skills-api-${process.getuid()}`;
export const socketPath = `${dir}/session.sock`;
export function privateDir() {
  mkdirSync(dir, { recursive: true, mode: 0o700 });
  const stat = lstatSync(dir);
  if (!stat.isDirectory() || stat.uid !== process.getuid() || stat.mode & 0o077)
    throw new Error('IPC 目录权限无效');
}
const little = endianness() === 'LE';
export function send(socket, msg) {
  const data = Buffer.from(JSON.stringify(msg));
  if (data.length > 1000000) throw new Error('消息过长');
  const header = Buffer.alloc(4);
  if (little) header.writeUInt32LE(data.length);
  else header.writeUInt32BE(data.length);
  socket.write(Buffer.concat([header, data]));
}
export function receive(socket, handler) {
  let buffer = Buffer.alloc(0);
  socket.on('data', (chunk) => {
    buffer = Buffer.concat([buffer, chunk]);
    try {
      while (buffer.length >= 4) {
        const length = little ? buffer.readUInt32LE() : buffer.readUInt32BE();
        if (!length || length > 1000000) throw new Error('错误帧长度');
        if (buffer.length < length + 4) break;
        const msg = JSON.parse(buffer.toString('utf8', 4, length + 4));
        buffer = buffer.subarray(length + 4);
        handler(msg);
      }
    } catch {
      socket.destroy();
    }
  });
}
export function connect() {
  privateDir();
  return createConnection(socketPath);
}

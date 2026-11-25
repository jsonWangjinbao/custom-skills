import { connect } from './ipc.mjs';
// Native Messaging and the local socket use identical length-prefixed JSON.
const socket = connect();
process.stdin.pipe(socket).pipe(process.stdout);
process.stdin.on('error', () => socket.destroy());
process.stdout.on('error', () => socket.destroy());
socket.on('error', () => {
  process.exitCode = 1;
});
socket.on('close', () => {
  process.stdin.destroy();
});

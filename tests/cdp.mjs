// Minimal Chrome DevTools Protocol helpers for the local browser QA harness.
// Requires a Chromium-based browser started with remote debugging on CDP_PORT (default 9333).
export const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

export async function newTab(port, url) {
  const endpoint = 'http://127.0.0.1:' + port + '/json/new?' + encodeURIComponent(url);
  const response = await fetch(endpoint, { method: 'PUT' });
  if (!response.ok) throw new Error('Could not open a debugging tab: HTTP ' + response.status);
  const target = await response.json();
  if (!target.webSocketDebuggerUrl) throw new Error('No page websocket returned by browser');
  const ws = new WebSocket(target.webSocketDebuggerUrl);
  await new Promise((resolve, reject) => {
    ws.addEventListener('open', resolve, { once: true });
    ws.addEventListener('error', () => reject(new Error('CDP websocket connection failed')), { once: true });
  });
  let sequence = 0;
  const pending = new Map();
  ws.addEventListener('message', (event) => {
    let message;
    try { message = JSON.parse(event.data); } catch (err) { return; }
    if (message.id === undefined) return;
    const waiting = pending.get(message.id);
    if (!waiting) return;
    pending.delete(message.id);
    if (message.error) waiting.reject(new Error(message.error.message || JSON.stringify(message.error)));
    else waiting.resolve(message.result);
  });
  function send(method, params) {
    return new Promise((resolve, reject) => {
      const id = ++sequence;
      pending.set(id, { resolve, reject });
      ws.send(JSON.stringify({ id, method, params: params || {} }));
    });
  }
  async function evaluate(expression) {
    const reply = await send('Runtime.evaluate', { expression, returnByValue: true, awaitPromise: true });
    if (reply.exceptionDetails) throw new Error('Evaluation failed: ' + (reply.exceptionDetails.exception?.description || reply.exceptionDetails.text));
    return reply.result ? reply.result.value : undefined;
  }
  return { target, ws, send, evaluate, close() { try { ws.close(); } catch (err) { /* already closed */ } } };
}

export async function closeTarget(port, id) {
  try { await fetch('http://127.0.0.1:' + port + '/json/close/' + id); } catch (err) { /* tab may already be gone */ }
}

export async function waitFor(page, expression, timeoutMs = 10000, intervalMs = 150) {
  const deadline = Date.now() + timeoutMs;
  while (Date.now() < deadline) {
    if (await page.evaluate(expression)) return true;
    await sleep(intervalMs);
  }
  throw new Error('Timed out waiting for: ' + expression);
}

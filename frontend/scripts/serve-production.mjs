import { createReadStream, existsSync, statSync } from 'node:fs'
import { createServer, request as httpRequest } from 'node:http'
import { extname, join, normalize, resolve, sep } from 'node:path'
import { fileURLToPath } from 'node:url'

const __dirname = fileURLToPath(new URL('.', import.meta.url))
const frontendRoot = resolve(__dirname, '..')
const distRoot = resolve(process.env.CLAWTLC_FRONTEND_DIST || join(frontendRoot, 'dist'))
const port = Number(process.env.CLAWTLC_FRONTEND_PORT || process.env.PORT || 5011)
const host = process.env.CLAWTLC_FRONTEND_HOST || '0.0.0.0'
const apiTarget = new URL(process.env.CLAWTLC_API_TARGET || 'http://127.0.0.1:5010')
const proxyPrefixes = ['/api/', '/media/', '/perception/', '/results/', '/roadnets/', '/adapter-assets/']

const mimeTypes = {
  '.css': 'text/css; charset=utf-8',
  '.html': 'text/html; charset=utf-8',
  '.js': 'text/javascript; charset=utf-8',
  '.json': 'application/json; charset=utf-8',
  '.map': 'application/json; charset=utf-8',
  '.png': 'image/png',
  '.jpg': 'image/jpeg',
  '.jpeg': 'image/jpeg',
  '.svg': 'image/svg+xml',
  '.webp': 'image/webp',
  '.ico': 'image/x-icon',
}

function isProxyPath(pathname) {
  return proxyPrefixes.some((prefix) => pathname === prefix.slice(0, -1) || pathname.startsWith(prefix))
}

function sendText(response, status, text) {
  if (response.destroyed || response.writableEnded) return
  if (response.headersSent) {
    response.end()
    return
  }
  response.writeHead(status, {
    'Content-Type': 'text/plain; charset=utf-8',
    'Content-Length': Buffer.byteLength(text),
  })
  response.end(text)
}

function resolveStaticPath(pathname) {
  const decoded = decodeURIComponent(pathname.split('?')[0])
  const normalized = normalize(decoded).replace(/^(\.\.[/\\])+/, '')
  const candidate = resolve(distRoot, normalized.replace(/^[/\\]/, ''))
  if (candidate !== distRoot && !candidate.startsWith(distRoot + sep)) {
    return null
  }
  if (existsSync(candidate) && statSync(candidate).isFile()) return candidate
  return join(distRoot, 'index.html')
}

function serveStatic(request, response) {
  const filePath = resolveStaticPath(new URL(request.url || '/', 'http://localhost').pathname)
  if (!filePath || !existsSync(filePath)) {
    sendText(response, 404, 'Not found')
    return
  }
  const extension = extname(filePath)
  const headers = {
    'Content-Type': mimeTypes[extension] || 'application/octet-stream',
    'Cache-Control': filePath.includes(`${sep}assets${sep}`) ? 'public, max-age=31536000, immutable' : 'no-cache',
  }
  response.writeHead(200, headers)
  createReadStream(filePath).pipe(response)
}

function proxyRequest(clientRequest, clientResponse) {
  const target = new URL(clientRequest.url || '/', apiTarget)
  const isEventStream = target.pathname.endsWith('/runtime/stream')
  let proxyResponseStarted = false
  const proxy = httpRequest(
    {
      protocol: target.protocol,
      hostname: target.hostname,
      port: target.port,
      path: `${target.pathname}${target.search}`,
      method: clientRequest.method,
      headers: {
        ...clientRequest.headers,
        host: apiTarget.host,
        ...(isEventStream ? { accept: 'text/event-stream', connection: 'keep-alive' } : {}),
      },
      timeout: isEventStream ? 0 : Number(process.env.CLAWTLC_PROXY_TIMEOUT_MS || 120000),
    },
    (proxyResponse) => {
      proxyResponseStarted = true
      if (clientResponse.destroyed || clientResponse.writableEnded) {
        proxyResponse.resume()
        return
      }
      if (isEventStream) {
        proxyResponse.socket?.setKeepAlive(true, 15000)
      }
      clientResponse.writeHead(proxyResponse.statusCode || 502, proxyResponse.headers)
      if (isEventStream) clientResponse.flushHeaders()
      proxyResponse.pipe(clientResponse)
    },
  )
  clientRequest.on('aborted', () => {
    proxy.destroy()
  })
  clientResponse.on('close', () => {
    if (!clientResponse.writableEnded) {
      proxy.destroy()
    }
  })
  proxy.on('timeout', () => {
    if (isEventStream) return
    proxy.destroy(new Error('API proxy timeout'))
  })
  proxy.on('error', (error) => {
    if (proxyResponseStarted || clientResponse.headersSent) {
      if (!clientResponse.destroyed && !clientResponse.writableEnded) {
        clientResponse.end()
      }
      return
    }
    sendText(clientResponse, 502, `API proxy error: ${error.message}`)
  })
  clientRequest.pipe(proxy)
}

if (!existsSync(join(distRoot, 'index.html'))) {
  console.error(`frontend dist not found: ${distRoot}`)
  process.exit(1)
}

createServer((request, response) => {
  const pathname = new URL(request.url || '/', 'http://localhost').pathname
  if (isProxyPath(pathname)) {
    proxyRequest(request, response)
    return
  }
  serveStatic(request, response)
}).listen(port, host, () => {
  console.log(`clawtlc frontend listening on http://${host}:${port}`)
  console.log(`proxy target ${apiTarget.href}`)
})

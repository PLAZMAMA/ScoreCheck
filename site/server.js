// The hosted site on Cloudflare (wrangler.jsonc). Its files are static. This answers what is not a file:
// homr's models, passed on from its release, since GitHub does not let a page fetch them and they are too large for static files here.
const MODELS = 'https://github.com/liebharc/homr/releases/download/onnx_checkpoints/';

export default {
  async fetch(request) {
    const { pathname, origin } = new URL(request.url);
    if (pathname === '/') return Response.redirect(origin + '/site/', 302);
    const model = /^\/models\/([\w-]+\.zip)$/.exec(pathname);
    if (!model || request.method !== 'GET') return new Response('Not found', { status: 404 });
    const response = await fetch(MODELS + model[1]).catch(() => null);
    if (!response?.ok) return new Response("Couldn't get the model", { status: 502 });
    return new Response(response.body, { headers: { 'Content-Type': 'application/zip', 'Cache-Control': 'public, max-age=31536000, immutable' } });
  },
};

import type { NextRequest } from "next/server";

/**
 * Proxy to the local crop-condition model service (ml/scripts/serve.py).
 * Keeps the model URL server-side and normalises errors for the UI.
 */
const ML_API_URL = process.env.ML_API_URL ?? "http://127.0.0.1:8000";

export async function POST(request: NextRequest) {
  let body: { image?: string };
  try {
    body = await request.json();
  } catch {
    return Response.json({ error: "Invalid request body." }, { status: 400 });
  }
  if (!body.image || !body.image.startsWith("data:image")) {
    return Response.json({ error: "A leaf image is required." }, { status: 400 });
  }
  try {
    const resp = await fetch(`${ML_API_URL}/predict`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ image: body.image }),
    });
    const data = await resp.json();
    if (!resp.ok) {
      return Response.json({ error: data.detail ?? "Model error" }, { status: resp.status });
    }
    return Response.json({ prediction: data });
  } catch {
    return Response.json(
      { error: `Vision model service is not reachable at ${ML_API_URL}. Start it with: cd ml && python scripts/serve.py` },
      { status: 503 },
    );
  }
}

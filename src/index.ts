/**
 * Cloudflare edge for the AecusCare OCR FastAPI service.
 *
 * The Worker is a thin, stateless router. The real service (Tesseract, OpenCV,
 * PyMuPDF, RapidOCR, optional Groq) runs inside a Cloudflare Container, which
 * is controlled by the `OcrContainer` Durable Object below.
 *
 * Security model (unchanged from the local service):
 *   - The FastAPI app enforces `X-API-Key` (= INTERNAL_API_KEY) on every
 *     /api/v1/documents/* route. The Worker never inspects or logs it.
 *   - Secrets are Worker secrets (`wrangler secret put`), never `vars`, never
 *     committed, and are only handed to the container as process env at start.
 */
import { DurableObject } from "cloudflare:workers";

/** Port the FastAPI app listens on inside the container (see Dockerfile). */
const CONTAINER_PORT = 8080;
/** Existing health route of the OCR API; used for readiness. */
const READINESS_PATH = "/api/v1/health";
/** Container sleeps (and stops billing) after this much idle time. */
const IDLE_TIMEOUT_MS = 10 * 60 * 1000;
/** Upper bound on a cold start (image boot + DB schema bootstrap + models). */
const READY_DEADLINE_MS = 150_000;
/** One shared instance is enough for testing; raise/shard for production load. */
const INSTANCE_NAME = "ocr-primary";

/** Secrets: required ones must exist or the container refuses to start. */
const REQUIRED_SECRETS = ["INTERNAL_API_KEY", "DATABASE_URL"] as const;
const OPTIONAL_SECRETS = ["GROQ_API_KEY"] as const;

/**
 * Non-secret configuration forwarded from `vars` in wrangler.jsonc to the
 * container. Anything not listed keeps the app's own default (app/core/config.py).
 */
const PASSTHROUGH_VARS = [
  "APP_ENV",
  "MAX_FILE_SIZE_MB",
  "ALLOWED_FILE_HOSTS",
  "ALLOWED_URL_PATH_PREFIXES",
  "ENABLE_LOCAL_LLM",
  "LOCAL_LLM_PROVIDER",
  "LLM_ELIGIBLE_DOCUMENT_TYPES",
  "GROQ_MODEL",
  "GROQ_MODEL_FALLBACKS",
  "ENABLE_LLM_RAG",
  "ENABLE_LLM_FIELD_REPAIR",
  "LOG_LEAN",
  "LOG_VERBOSE",
  "LOG_FIELD_VALUES",
  "RETENTION_DAYS",
] as const;

type SecretKey = (typeof REQUIRED_SECRETS)[number] | (typeof OPTIONAL_SECRETS)[number];
type VarKey = (typeof PASSTHROUGH_VARS)[number];

interface Env extends Partial<Record<SecretKey | VarKey, string>> {
  OCR_CONTAINER: DurableObjectNamespace<OcrContainer>;
}

export class OcrContainer extends DurableObject<Env> {
  private starting: Promise<void> | undefined;

  constructor(ctx: DurableObjectState, env: Env) {
    super(ctx, env);
    const container = ctx.container!;
    if (container.running) {
      void ctx.blockConcurrencyWhile(() => container.setInactivityTimeout(IDLE_TIMEOUT_MS));
    }
  }

  async fetch(request: Request): Promise<Response> {
    try {
      // Concurrent requests share one startup + readiness check.
      this.starting ??= this.startAndWaitUntilReady().finally(() => {
        this.starting = undefined;
      });
      await this.starting;
    } catch (error) {
      return startupFailure(error);
    }

    const url = new URL(request.url);
    url.protocol = "http:";
    url.host = "container";
    const forwarded = new Request(url, request);
    forwarded.headers.delete("host");
    return this.ctx.container!.getTcpPort(CONTAINER_PORT).fetch(forwarded);
  }

  private async startAndWaitUntilReady(): Promise<void> {
    const container = this.ctx.container!;

    if (!container.running) {
      const missing = REQUIRED_SECRETS.filter((key) => !this.env[key]);
      if (missing.length > 0) {
        // Fail closed: never start with the app's built-in development key/DB.
        throw new ConfigError(`Missing required secrets: ${missing.join(", ")}`);
      }
      container.start({
        image: container.images.base,
        instance: "standard-2", // 1 vCPU / 6 GiB: OCR + OpenCV + ONNX models
        enableInternet: true, // Neon (Postgres), Cloudinary (file_url), Groq (optional)
        env: buildContainerEnv(this.env),
      });
    }
    await container.setInactivityTimeout(IDLE_TIMEOUT_MS);

    const port = container.getTcpPort(CONTAINER_PORT);
    const deadline = Date.now() + READY_DEADLINE_MS;
    let lastError: unknown;
    while (Date.now() < deadline) {
      try {
        const response = await port.fetch(`http://container${READINESS_PATH}`, {
          signal: AbortSignal.timeout(2_000),
        });
        await response.body?.cancel();
        if (response.ok) return;
        lastError = new Error(`Readiness check returned ${response.status}`);
      } catch (error) {
        lastError = error;
      }
      await scheduler.wait(500);
    }
    throw new Error("OCR container did not become ready in time", { cause: lastError });
  }
}

class ConfigError extends Error {}

function buildContainerEnv(env: Env): Record<string, string> {
  const out: Record<string, string> = { PORT: String(CONTAINER_PORT) };
  for (const key of [...PASSTHROUGH_VARS, ...REQUIRED_SECRETS, ...OPTIONAL_SECRETS]) {
    const value = env[key];
    if (typeof value === "string" && value !== "") out[key] = value;
  }
  return out;
}

function startupFailure(error: unknown): Response {
  // Never echo error details (they can contain connection strings); log class only.
  const isConfig = error instanceof ConfigError;
  console.error(
    JSON.stringify({ event: "container_start_failed", kind: isConfig ? "config" : "timeout_or_crash" }),
  );
  return Response.json(
    {
      error: isConfig ? "service_misconfigured" : "service_starting",
      message: isConfig
        ? "The OCR service is missing required configuration."
        : "The OCR service is starting or temporarily unavailable. Retry shortly.",
    },
    { status: isConfig ? 500 : 503, headers: isConfig ? {} : { "Retry-After": "15" } },
  );
}

export default {
  async fetch(request: Request, env: Env): Promise<Response> {
    const { pathname } = new URL(request.url);

    // Cheap liveness probe that does NOT wake (or bill) the container.
    if (pathname === "/edge/health") {
      return Response.json({ status: "ok", layer: "edge" });
    }

    return env.OCR_CONTAINER.getByName(INSTANCE_NAME).fetch(request);
  },
} satisfies ExportedHandler<Env>;

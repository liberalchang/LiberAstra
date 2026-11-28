import { randomUUID } from "node:crypto";
import {
  createComfyError,
  classifyFetchFailure,
  formatExecutionError,
  isComfyPlusError,
  redactSensitive,
} from "./errors.js";
import {
  assertUrlAllowedByPrivateNetworkPolicy,
  MAX_FETCH_REDIRECTS,
} from "./network-policy.js";
import type { ComfyPrompt, InputImage } from "../types.js";

export type ComfyClientOptions = {
  baseUrl: string;
  timeoutMs: number;
  pollIntervalMs: number;
  maxUploadBytes: number;
  /** 单次响应体上限；默认与 maxUploadBytes 相同 */
  maxResponseBytes?: number;
  /**
   * 是否允许访问私网/回环主机。
   * 策略对初始 URL 与每一次 redirect 后的 Location/最终 URL 均强制执行。
   */
  allowPrivateNetwork?: boolean;
  /** 单次 history 轮询短超时，默认 20s */
  pollRequestTimeoutMs?: number;
  fetchImpl?: typeof fetch;
  /** 可注入时钟，便于 600s 超时单测 */
  now?: () => number;
  sleep?: (ms: number) => Promise<void>;
  /** 宿主取消信号 */
  signal?: AbortSignal;
};

export type UploadResult = {
  filename: string;
  index: number;
};

const PNG_SIG = Buffer.from([0x89, 0x50, 0x4e, 0x47]);
const JPEG_SIG = Buffer.from([0xff, 0xd8, 0xff]);
const GIF_SIG = Buffer.from("GIF");
const RIFF_SIG = Buffer.from("RIFF");
const WEBP_SIG = Buffer.from("WEBP");
const REDIRECT_STATUSES = new Set([301, 302, 303, 307, 308]);

/** 仅认魔数；禁止纯文本冒充 MIME 通过 */
function detectImageExt(buffer: Buffer, _mimeType: string, _fileName?: string): string {
  if (buffer.length >= 4 && buffer.subarray(0, 4).equals(PNG_SIG)) return "png";
  if (buffer.length >= 3 && buffer.subarray(0, 3).equals(JPEG_SIG)) return "jpg";
  if (
    buffer.length >= 12 &&
    buffer.subarray(0, 4).equals(RIFF_SIG) &&
    buffer.subarray(8, 12).equals(WEBP_SIG)
  ) {
    return "webp";
  }
  if (buffer.length >= 3 && buffer.subarray(0, 3).equals(GIF_SIG)) return "gif";
  throw createComfyError("UPLOAD_FAILED", "不支持的图片格式（魔数校验失败）", {
    index: 0,
  });
}

function safeBaseName(name: string | undefined): string {
  const base = (name ?? "image").replace(/[^a-zA-Z0-9._-]+/g, "_").slice(0, 64);
  return base || "image";
}

export class ComfyClient {
  private readonly baseUrl: string;
  private readonly timeoutMs: number;
  private readonly pollIntervalMs: number;
  private readonly maxUploadBytes: number;
  private readonly maxResponseBytes: number;
  private readonly allowPrivateNetwork: boolean;
  private readonly pollRequestTimeoutMs: number;
  private readonly fetchImpl: typeof fetch;
  private readonly now: () => number;
  private readonly sleep: (ms: number) => Promise<void>;
  private readonly signal?: AbortSignal;

  constructor(opts: ComfyClientOptions) {
    this.baseUrl = opts.baseUrl.replace(/\/$/, "");
    this.timeoutMs = opts.timeoutMs;
    this.pollIntervalMs = opts.pollIntervalMs;
    this.maxUploadBytes = opts.maxUploadBytes;
    this.maxResponseBytes = opts.maxResponseBytes ?? opts.maxUploadBytes;
    this.allowPrivateNetwork = opts.allowPrivateNetwork ?? true;
    this.pollRequestTimeoutMs = opts.pollRequestTimeoutMs ?? 20_000;
    this.fetchImpl = opts.fetchImpl ?? fetch;
    this.now = opts.now ?? Date.now;
    this.sleep = opts.sleep ?? ((ms) => sleep(ms, opts.signal));
    this.signal = opts.signal;
    // 构造时即校验 baseUrl，避免策略仅停留在配置字段
    assertUrlAllowedByPrivateNetworkPolicy(this.baseUrl, this.allowPrivateNetwork);
  }

  private combineSignal(timeoutMs: number): AbortSignal {
    const timeout = AbortSignal.timeout(timeoutMs);
    if (!this.signal) return timeout;
    if (typeof AbortSignal.any === "function") {
      return AbortSignal.any([this.signal, timeout]);
    }
    return this.signal.aborted ? this.signal : timeout;
  }

  private throwIfAborted(promptId?: string): never {
    throw createComfyError("EXECUTION_TIMEOUT", "请求已被取消（aborted）", {
      ...(promptId ? { promptId } : {}),
    });
  }

  private assertNotAborted(promptId?: string): void {
    if (!this.signal?.aborted) return;
    this.throwIfAborted(promptId);
  }

  private isHostAborted(): boolean {
    // 仅认宿主 AbortSignal；勿把 AbortSignal.timeout 的 AbortError 当作用户取消
    return Boolean(this.signal?.aborted);
  }

  private async sleepOrAbort(ms: number, promptId: string): Promise<void> {
    try {
      await this.sleep(ms);
    } catch (err) {
      if (this.isHostAborted()) {
        await this.tryCleanup(promptId);
        this.throwIfAborted(promptId);
      }
      throw err;
    }
    this.assertNotAborted(promptId);
  }

  /**
   * 带私网策略的 fetch：redirect:manual，对每一跳 Location 与最终 URL 强制校验。
   * 默认 fetch 自动跟随 redirect 会绕过主机策略，故此处显式接管。
   */
  private async guardedFetch(url: string, init?: RequestInit): Promise<Response> {
    let current = url;
    let redirectCount = 0;
    // 跨跳不复用 body；仅首跳带原始 method/body
    let method = (init?.method ?? "GET").toUpperCase();
    let body = init?.body;
    const headers = init?.headers;
    const signal = init?.signal;

    while (true) {
      assertUrlAllowedByPrivateNetworkPolicy(current, this.allowPrivateNetwork);
      const res = await this.fetchImpl(current, {
        ...init,
        method,
        headers,
        body,
        signal,
        redirect: "manual",
      });

      if (!REDIRECT_STATUSES.has(res.status)) {
        // 最终响应 URL（部分实现填 res.url）再校验一次，防止实现层静默改写
        const finalUrl = typeof res.url === "string" && res.url ? res.url : current;
        assertUrlAllowedByPrivateNetworkPolicy(finalUrl, this.allowPrivateNetwork);
        return res;
      }

      redirectCount += 1;
      if (redirectCount > MAX_FETCH_REDIRECTS) {
        throw createComfyError(
          "VALIDATION_FAILED",
          `redirect 次数超过上限 ${MAX_FETCH_REDIRECTS}`,
        );
      }
      const location = res.headers.get("location");
      if (!location) {
        throw createComfyError(
          "VALIDATION_FAILED",
          `redirect 响应缺少 Location（HTTP ${res.status}）`,
        );
      }
      const nextUrl = new URL(location, current).toString();
      // 对下一跳主机强制执行同一私网策略（不得因自动跟随而绕过）
      assertUrlAllowedByPrivateNetworkPolicy(nextUrl, this.allowPrivateNetwork);

      // 303 以及非 GET/HEAD 的 301/302：后续改为 GET 且丢弃 body（与常见客户端一致）
      if (
        res.status === 303 ||
        ((res.status === 301 || res.status === 302) && method !== "GET" && method !== "HEAD")
      ) {
        method = "GET";
        body = undefined;
      }
      current = nextUrl;
    }
  }

  /** 读取响应体并强制上限，防止过大响应耗尽 gateway 内存 */
  private async readBodyLimited(res: Response): Promise<Buffer> {
    const declared = res.headers.get("content-length");
    if (declared != null && declared !== "") {
      const n = Number(declared);
      if (Number.isFinite(n) && n > this.maxResponseBytes) {
        throw createComfyError(
          "EXECUTION_FAILED",
          `响应 Content-Length ${n} 超过上限 ${this.maxResponseBytes} bytes`,
          { maxResponseBytes: this.maxResponseBytes, contentLength: n },
        );
      }
    }

    if (!res.body || typeof res.body.getReader !== "function") {
      const ab = await res.arrayBuffer();
      if (ab.byteLength > this.maxResponseBytes) {
        throw createComfyError(
          "EXECUTION_FAILED",
          `响应体 ${ab.byteLength} bytes 超过上限 ${this.maxResponseBytes} bytes`,
          { maxResponseBytes: this.maxResponseBytes, size: ab.byteLength },
        );
      }
      return Buffer.from(ab);
    }

    const reader = res.body.getReader();
    const chunks: Uint8Array[] = [];
    let total = 0;
    while (true) {
      const { done, value } = await reader.read();
      if (done) break;
      if (!value || value.byteLength === 0) continue;
      total += value.byteLength;
      if (total > this.maxResponseBytes) {
        try {
          await reader.cancel();
        } catch {
          /* ignore */
        }
        throw createComfyError(
          "EXECUTION_FAILED",
          `响应体超过上限 ${this.maxResponseBytes} bytes`,
          { maxResponseBytes: this.maxResponseBytes, size: total },
        );
      }
      chunks.push(value);
    }
    return Buffer.concat(chunks.map((c) => Buffer.from(c)));
  }

  private async readTextLimited(res: Response): Promise<string> {
    const buf = await this.readBodyLimited(res);
    return buf.toString("utf8");
  }

  private async readJsonLimited<T>(res: Response): Promise<T> {
    const text = await this.readTextLimited(res);
    try {
      return JSON.parse(text) as T;
    } catch {
      throw createComfyError("EXECUTION_FAILED", "响应 JSON 解析失败");
    }
  }

  /** 本地全量预检：任一张失败则不发网络请求 */
  preflightImages(images: InputImage[]): void {
    if (images.length === 0) return;
    images.forEach((img, i) => {
      const index = i + 1;
      if (!img.buffer || img.buffer.length === 0) {
        throw createComfyError("UPLOAD_FAILED", `第 ${index} 张图片为空文件`, { index });
      }
      if (img.buffer.length > this.maxUploadBytes) {
        throw createComfyError(
          "UPLOAD_FAILED",
          `第 ${index} 张图片超过大小上限 ${this.maxUploadBytes} bytes`,
          { index },
        );
      }
      try {
        detectImageExt(img.buffer, img.mimeType, img.fileName);
      } catch (err) {
        throw createComfyError(
          "UPLOAD_FAILED",
          `第 ${index} 张图片格式无效: ${err instanceof Error ? err.message : String(err)}`,
          { index },
        );
      }
    });
  }

  /**
   * 顺序上传；第 k 张失败则中止整次请求（事务性）。
   */
  async uploadImages(images: InputImage[], reqId = randomUUID().slice(0, 8)): Promise<UploadResult[]> {
    this.preflightImages(images);
    const out: UploadResult[] = [];
    for (let i = 0; i < images.length; i += 1) {
      const index = i + 1;
      const img = images[i];
      const ext = detectImageExt(img.buffer, img.mimeType, img.fileName);
      const filename = `ocp_${reqId}_img${String(index).padStart(2, "0")}_${safeBaseName(img.fileName)}.${ext}`;
      try {
        const form = new FormData();
        form.set(
          "image",
          new Blob([img.buffer], { type: img.mimeType || `image/${ext}` }),
          filename,
        );
        form.set("type", "input");
        form.set("overwrite", "true");
        const res = await this.guardedFetch(`${this.baseUrl}/upload/image`, {
          method: "POST",
          body: form,
          signal: this.combineSignal(Math.min(this.timeoutMs, 120_000)),
        });
        if (!res.ok) {
          const body = redactSensitive(await this.readTextLimited(res).catch(() => ""));
          throw createComfyError(
            "UPLOAD_FAILED",
            `第 ${index} 张上传失败: HTTP ${res.status} ${body}`,
            { index },
          );
        }
        const payload = await this.readJsonLimited<{ name?: string; filename?: string }>(res);
        const uploaded = payload.name || payload.filename;
        if (!uploaded) {
          throw createComfyError("UPLOAD_FAILED", `第 ${index} 张上传响应缺少 filename`, {
            index,
          });
        }
        out.push({ filename: uploaded, index });
      } catch (err) {
        if (isComfyPlusError(err)) throw err;
        throw classifyFetchFailure(err, `第 ${index} 张上传`, {
          index,
          preferUpload: true,
        });
      }
    }
    return out;
  }

  async submitPrompt(prompt: ComfyPrompt): Promise<string> {
    try {
      const res = await this.guardedFetch(`${this.baseUrl}/prompt`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ prompt }),
        signal: this.combineSignal(Math.min(this.timeoutMs, 60_000)),
      });
      if (!res.ok) {
        const body = redactSensitive(await this.readTextLimited(res).catch(() => ""));
        throw createComfyError("EXECUTION_FAILED", `提交工作流失败: HTTP ${res.status} ${body}`);
      }
      const payload = await this.readJsonLimited<{ prompt_id?: string; error?: unknown }>(res);
      if (!payload.prompt_id) {
        throw createComfyError(
          "EXECUTION_FAILED",
          `提交响应缺少 prompt_id: ${formatExecutionError(payload.error ?? payload)}`,
        );
      }
      return payload.prompt_id;
    } catch (err) {
      if (isComfyPlusError(err)) throw err;
      throw classifyFetchFailure(err, "提交工作流");
    }
  }

  async waitForHistory(promptId: string): Promise<Record<string, unknown>> {
    const deadline = this.now() + this.timeoutMs;
    while (this.now() < deadline) {
      this.assertNotAborted(promptId);
      const remaining = deadline - this.now();
      if (remaining <= 0) break;
      try {
        const res = await this.guardedFetch(`${this.baseUrl}/history/${promptId}`, {
          method: "GET",
          signal: this.combineSignal(Math.min(this.pollRequestTimeoutMs, remaining)),
        });
        if (!res.ok) {
          this.assertNotAborted(promptId);
          await this.sleepOrAbort(Math.min(this.pollIntervalMs, remaining), promptId);
          continue;
        }
        const history = await this.readJsonLimited<Record<string, unknown>>(res);
        const entry = (history[promptId] ?? history) as Record<string, unknown>;
        const status = entry.status as { status_str?: string; completed?: boolean; messages?: unknown } | undefined;
        if (status?.status_str === "error") {
          const messages = Array.isArray(status.messages) ? status.messages : [];
          const errMsg = messages.find(
            (m) => Array.isArray(m) && m[0] === "execution_error",
          ) as unknown[] | undefined;
          const detail = errMsg?.[1];
          throw createComfyError(
            "EXECUTION_FAILED",
            `工作流执行失败: ${formatExecutionError(detail)}`,
          );
        }
        if (status?.completed === true || (entry.outputs && Object.keys(entry.outputs as object).length)) {
          return entry;
        }
      } catch (err) {
        if (isComfyPlusError(err)) throw err;
        // 宿主 AbortSignal：立即停止，勿空转至 600s
        if (this.isHostAborted()) {
          await this.tryCleanup(promptId);
          this.throwIfAborted(promptId);
        }
        // 瞬时网络/读超时（含 poll AbortSignal.timeout）：继续直到总 deadline
      }
      this.assertNotAborted(promptId);
      const remainingAfter = deadline - this.now();
      if (remainingAfter <= 0) break;
      await this.sleepOrAbort(Math.min(this.pollIntervalMs, remainingAfter), promptId);
    }
    if (this.signal?.aborted) {
      await this.tryCleanup(promptId);
      this.throwIfAborted(promptId);
    }
    await this.tryCleanup(promptId);
    throw createComfyError(
      "EXECUTION_TIMEOUT",
      `Comfy 工作流未在 ${Math.ceil(this.timeoutMs / 1000)}s 内完成`,
      { promptId, timeoutMs: this.timeoutMs },
    );
  }

  async downloadOutput(
    file: { filename?: string; name?: string; subfolder?: string; type?: string },
  ): Promise<{ buffer: Buffer; mimeType: string; fileName: string }> {
    const fileName = file.filename || file.name;
    if (!fileName) throw createComfyError("EXECUTION_FAILED", "输出缺少 filename");
    const query = new URLSearchParams({
      filename: fileName,
      subfolder: file.subfolder ?? "",
      type: file.type ?? "output",
    });
    try {
      const res = await this.guardedFetch(`${this.baseUrl}/view?${query}`, {
        method: "GET",
        signal: this.combineSignal(Math.min(this.timeoutMs, 120_000)),
      });
      if (!res.ok) {
        throw createComfyError("EXECUTION_FAILED", `下载输出失败: HTTP ${res.status}`);
      }
      const mimeType = res.headers.get("content-type") || "application/octet-stream";
      const buffer = await this.readBodyLimited(res);
      return { buffer, mimeType, fileName };
    } catch (err) {
      if (isComfyPlusError(err)) throw err;
      throw classifyFetchFailure(err, "下载输出");
    }
  }

  extractImages(
    historyEntry: Record<string, unknown>,
    outputNodeId?: string,
    outputKey = "images",
  ): Array<{ filename?: string; name?: string; subfolder?: string; type?: string; nodeId: string }> {
    const outputs = historyEntry.outputs as Record<string, Record<string, unknown>> | undefined;
    if (!outputs) return [];
    const nodeIds = outputNodeId ? [outputNodeId] : Object.keys(outputs);
    const files: Array<{ filename?: string; name?: string; subfolder?: string; type?: string; nodeId: string }> = [];
    for (const nodeId of nodeIds) {
      const bucket = outputs[nodeId]?.[outputKey];
      if (!Array.isArray(bucket)) continue;
      for (const file of bucket) {
        if (file && typeof file === "object") {
          files.push({ ...(file as object), nodeId } as never);
        }
      }
    }
    return files;
  }

  private async tryCleanup(promptId: string): Promise<void> {
    try {
      await this.guardedFetch(`${this.baseUrl}/queue`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ delete: [promptId] }),
        signal: AbortSignal.timeout(5_000),
      });
    } catch {
      /* 尽力清理 */
    }
    // 仅当 promptId 仍在 queue_running 时 interrupt，避免误伤共享服务器其他任务
    try {
      const qRes = await this.guardedFetch(`${this.baseUrl}/queue`, {
        method: "GET",
        signal: AbortSignal.timeout(5_000),
      });
      if (!qRes.ok) return;
      const queue = await this.readJsonLimited<{
        queue_running?: Array<[unknown, string, ...unknown[]]>;
      }>(qRes);
      const running = Array.isArray(queue.queue_running) ? queue.queue_running : [];
      const mine = running.some((item) => Array.isArray(item) && item[1] === promptId);
      if (!mine) return;
      await this.guardedFetch(`${this.baseUrl}/interrupt`, {
        method: "POST",
        signal: AbortSignal.timeout(5_000),
      });
    } catch {
      /* 尽力清理 */
    }
  }
}

function sleep(ms: number, signal?: AbortSignal): Promise<void> {
  return new Promise((resolve, reject) => {
    if (signal?.aborted) {
      reject(Object.assign(new Error("aborted"), { name: "AbortError" }));
      return;
    }
    const timer = setTimeout(() => {
      signal?.removeEventListener("abort", onAbort);
      resolve();
    }, ms);
    const onAbort = () => {
      clearTimeout(timer);
      signal?.removeEventListener("abort", onAbort);
      reject(Object.assign(new Error("aborted"), { name: "AbortError" }));
    };
    signal?.addEventListener("abort", onAbort, { once: true });
  });
}
